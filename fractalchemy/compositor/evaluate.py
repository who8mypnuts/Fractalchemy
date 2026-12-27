"""Evaluating the graph and converting between the pipeline's linear values and display values.

`evaluate` runs the graph on one `(H, W, 4)` linear straight-alpha float32 image and returns the
primary viewer's input (or `None` when it is unwired); `evaluate_all` returns every viewer's image.
Each viewer keeps its input's actual output dimensions (explicit Resize / Crop / Reformat / Rotate90 /
Tile / BorderExtend results are never stretched back to the source), and different viewers may have
different dimensions.  Evaluation is *pull* based: a viewer asks its upstream sockets for values, each
node runs at most once per evaluation frame, and every port is memoised by ``(node_id, socket_key)``.
`linear_to_srgb` and `to_display_uint16` are the display / save edge; `recipe` produces the plain-text
grading note that is embedded in every saved composite.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .colour import linear_to_srgb, to_display_rgba8, to_display_uint16
from .diagnostics import EvaluationDiagnostic, EvaluationError
from .graph import CompositorGraph
from .nodes import EvalContext, NODE_KINDS, SocketType, Value, image_value, process_node


def _rgba_plane(plane: np.ndarray) -> np.ndarray:
    """A 2-D scalar field as opaque grey RGBA, keeping its own spatial shape."""
    plane = np.ascontiguousarray(plane, dtype=np.float32)
    if plane.ndim != 2:
        plane = np.atleast_2d(plane)
    return np.ascontiguousarray(np.stack([plane, plane, plane, np.ones_like(plane)], axis=-1))


def _viewer_rgba(value: Value) -> np.ndarray:
    """Convert a socket value to an `(H, W, 4)` image at the socket's own dimensions.

    Unlike the node-input coercion, this never fits the value to the source context: an explicit
    Resize / Crop / Reformat / Rotate90 / Tile / BorderExtend output keeps its actual rasters.
    """
    array = np.asarray(value.array, dtype=np.float32)
    if value.type is SocketType.IMAGE:
        if array.ndim == 3 and array.shape[2] == 4:
            return np.ascontiguousarray(array)
        if array.ndim == 3 and array.shape[2] > 4:
            return np.ascontiguousarray(array[..., :4])
        if array.ndim == 3 and array.shape[2] == 3:
            alpha = np.ones(array.shape[:2], dtype=np.float32)
            return np.ascontiguousarray(np.concatenate([array, alpha[..., None]], axis=-1))
        if array.ndim == 3 and array.shape[2] == 1:
            return _rgba_plane(array[..., 0])
        return _rgba_plane(array if array.ndim <= 2 else array[..., 0])
    if value.type is SocketType.COLOR:
        rgba = array.reshape(4) if array.size == 4 else np.pad(array.ravel()[:3], (0, 1), constant_values=1.0)
        return np.ascontiguousarray(np.broadcast_to(rgba, (1, 1, 4)).copy())
    if value.type is SocketType.VECTOR and array.ndim == 3:
        return _rgba_plane(np.sqrt(np.sum(array[..., :3] ** 2, axis=-1)).astype(np.float32))
    if array.ndim == 3:
        array = array[..., 0]
    if array.ndim == 0:
        array = np.full((1, 1), float(array.item()), dtype=np.float32)
    return _rgba_plane(array)


class GraphEvaluator:
    """One evaluation frame: memoises every node's outputs and resolves sockets on demand.

    By default evaluation is **strict**: a fatal processor / shape failure raises
    :class:`EvaluationError` carrying the structured diagnostic.  ``isolate=True`` catches each failing
    node, records its diagnostic once and substitutes typed safe defaults at the context domain so
    unaffected branches and viewers still render.  ``diagnostics`` is an optional list (or callable
    sink) that receives every emitted record; the evaluator also exposes them on ``self.diagnostics``.
    """

    def __init__(self, graph: CompositorGraph, image: np.ndarray, source_path: str = "", frame: int = 0,
                 *, isolate: bool = False, diagnostics=None):
        """
        Args:
            graph: The graph to evaluate.
            image: The Input node's `(H, W, 4)` float32 image; also fixes the working resolution.
            source_path: Recorded in the context (relative Read Image paths resolve against it).
            frame: Recorded in the context for time-driven nodes.
            isolate: Catch fatal node failures as diagnostics and substitute shape-correct defaults.
            diagnostics: Optional list-like sink or callable receiving each ``EvaluationDiagnostic``.
        """
        self.graph = graph
        self.source = np.asarray(image, dtype=np.float32)
        height, width = (self.source.shape[0], self.source.shape[1]) if self.source.ndim >= 2 else (1, 1)
        self.isolate = bool(isolate)
        self.failed_nodes: set[str] = set()
        self._sink = diagnostics if callable(diagnostics) else None
        if diagnostics is not None and not callable(diagnostics):
            self.diagnostics = diagnostics
        else:
            self.diagnostics = []
        self.context = EvalContext(width, height, source_path, frame)
        self.context.on_diagnostic = self._emit
        self._outputs: dict[str, dict[str, Value]] = {}
        self._active: set[str] = set()

    # --- public --------------------------------------------------------------------------------------------
    def output(self, node_id: str, socket: str) -> Value | None:
        """The typed value on `node_id`'s `socket` output, or None when it cannot be produced."""
        return self.node_outputs(node_id).get(socket)

    def node_outputs(self, node_id: str) -> dict[str, Value]:
        """Every output of `node_id`, computed at most once per evaluation."""
        if node_id in self._outputs:
            return self._outputs[node_id]
        node = self.graph.nodes.get(node_id)
        if node is None:
            return {}
        if node_id in self._active:                     # defensive: a cycle marked invalid should never get here
            return {}
        self._active.add(node_id)
        try:
            outputs = self._compute(node)
        finally:
            self._active.discard(node_id)
        self._outputs[node_id] = outputs
        return outputs

    def viewer_image(self, viewer_id: str) -> np.ndarray | None:
        """The display image `viewer_id` shows, or None when it has no input."""
        node = self.graph.nodes.get(viewer_id)
        if node is None or not node.inputs:
            return None
        link = self.graph.incoming(viewer_id, node.inputs[0].key)
        if link is None:
            return None
        value = self.output(link.source, link.source_socket)
        if value is None:
            return None
        return _viewer_rgba(value)

    # --- internals -----------------------------------------------------------------------------------------
    def _emit(self, diagnostic: EvaluationDiagnostic) -> None:
        """Record one structured diagnostic in this frame and forward it to an optional callable sink."""
        self.diagnostics.append(diagnostic)
        if self._sink is not None:
            self._sink(diagnostic)

    @staticmethod
    def _failure_diagnostic(node, error: Exception) -> EvaluationDiagnostic:
        """Wrap a node failure into the shared diagnostic model, preserving its exception detail."""
        text = str(error)
        lowered = text.lower()
        shape_terms = ("shape", "channel", "width", "height", "dimension", "tile", "border", "array", "positive",
                       "exceeds", "outputs")
        kind = "shape" if isinstance(error, ValueError) and any(term in lowered for term in shape_terms) else "processor"
        message = f"{node.title} failed: {text}" if text else f"{node.title} failed"
        detail = f"{type(error).__name__}: {text}" if text else type(error).__name__
        return EvaluationDiagnostic(
            severity="error",
            node_id=node.id,
            kind=kind,
            title=node.title,
            message=message,
            detail=detail,
            fatal=True,
        )

    def _safe_defaults(self, node) -> dict[str, Value]:
        """Typed transparent / zero defaults at the context domain for a failed node's outputs."""
        height, width = self.context.height, self.context.width
        defaults: dict[str, Value] = {}
        for spec in node.outputs:
            if spec.type is SocketType.IMAGE:
                array = np.zeros((height, width, 4), dtype=np.float32)
            elif spec.type is SocketType.VECTOR:
                array = np.zeros((height, width, 3), dtype=np.float32)
            elif spec.type is SocketType.COLOR:
                array = np.zeros((4,), dtype=np.float32)
            else:
                array = np.zeros((height, width), dtype=np.float32)
            defaults[spec.key] = Value(spec.type, array)
        return defaults

    def _compute(self, node) -> dict[str, Value]:
        """Resolve a node's inputs and run its processor, wrapping or isolating failures."""
        if node.kind == "input":
            return {spec.key: image_value(self.source) for spec in node.outputs}
        if node.kind == "viewer":
            return {}
        inputs: dict[str, Value] = {}
        for spec in node.inputs:
            link = self.graph.incoming(node.id, spec.key)
            if link is None:
                continue
            value = self.output(link.source, link.source_socket)
            if value is not None:
                inputs[spec.key] = value
        previous = (self.context.node_id, self.context.node_title)
        self.context.node_id, self.context.node_title = node.id, node.title
        try:
            return process_node(node.kind, inputs, node.params, self.context)
        except EvaluationError as error:
            self._emit(error.diagnostic)
            if self.isolate:
                self.failed_nodes.add(node.id)
                return self._safe_defaults(node)
            raise
        except Exception as error:  # noqa: BLE001 - converted into the structured diagnostic model
            diagnostic = self._failure_diagnostic(node, error)
            self._emit(diagnostic)
            if self.isolate:
                self.failed_nodes.add(node.id)
                return self._safe_defaults(node)
            raise EvaluationError(diagnostic) from error
        finally:
            self.context.node_id, self.context.node_title = previous


def evaluate(graph: CompositorGraph, image: np.ndarray, source_path: str = "", frame: int = 0) -> np.ndarray | None:
    """Run the graph on `image` and return the primary viewer's image, or None when it has none."""
    viewer = graph.viewer_node()
    if viewer is None:
        return None
    return GraphEvaluator(graph, image, source_path, frame).viewer_image(viewer.id)


def evaluate_all(graph: CompositorGraph, image: np.ndarray, source_path: str = "",
                 frame: int = 0) -> dict[str, np.ndarray | None]:
    """Run the graph once and return every viewer's image, keyed by viewer node id."""
    evaluator = GraphEvaluator(graph, image, source_path, frame)
    return {viewer.id: evaluator.viewer_image(viewer.id) for viewer in graph.viewer_nodes()}


def _format_value(spec, value: Any) -> str:
    """One parameter rendered for the recipe text (floats stay compact, bools read as On / Off)."""
    if spec.kind == "bool":
        return "On" if value else "Off"
    if spec.kind in ("enum", "color", "text", "file"):
        return str(value)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if spec.kind == "int":
        return f"{int(round(number))}"
    return f"{number:g}"


def recipe(graph: CompositorGraph, source_path: str = "") -> str:
    """A plain-text description of the graph's grading, embedded in saved composites."""
    lines = ["Fractalchemy compositor recipe"]
    if source_path:
        lines.append(f"source: {source_path}")
    linear = [node for node_id in graph.topological_order()
              if (node := graph.nodes.get(node_id)) is not None and node.kind not in ("input", "viewer")]
    viewers = graph.viewer_nodes()
    if len(viewers) > 1:
        lines.append(f"viewers: {len(viewers)}")
    if not linear:
        lines.append("grading: none (the input passed through)")
        return "\n".join(lines) + "\n"
    lines.append("grading (in order):")
    for node in linear:
        kind = NODE_KINDS.get(node.kind)
        if kind is None:
            continue
        values = ", ".join(f"{spec.name}={_format_value(spec, node.params.get(spec.name, spec.default))}"
                           for spec in kind.params)
        lines.append(f"- {kind.title}: {values}" if values else f"- {kind.title}")
    return "\n".join(lines) + "\n"


__all__ = ["evaluate", "evaluate_all", "GraphEvaluator", "EvaluationDiagnostic", "EvaluationError",
           "linear_to_srgb", "to_display_uint16", "to_display_rgba8", "recipe", "SocketType"]
