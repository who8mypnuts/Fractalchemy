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

from dataclasses import dataclass
from typing import Any

import numpy as np

from .cache import EVALUATION_VERSION, fingerprint_node
from .colour import linear_to_srgb, to_display_rgba8, to_display_uint16
from .diagnostics import EvaluationCancelled, EvaluationDiagnostic, EvaluationError
from .graph import CompositorGraph, GraphNode
from .nodes import (EvalContext, NODE_KINDS, SocketType, Value, image_value, is_spliceable, process_node,
                    required_inputs)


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


def _evaluation_input_keys(node) -> tuple[str, ...]:
    """The input sockets evaluation actively pulls for `node` (selected switch branch, muted bypass)."""
    if (getattr(node, "muted", False) and node.kind not in ("input", "viewer")
            and not is_spliceable(node.kind)):
        return ()
    if node.kind in ("switch", "switch_data"):
        return required_inputs(node.kind, node.params)
    return tuple(spec.key for spec in node.inputs)


class GraphEvaluator:
    """One evaluation frame: memoises every node's outputs and resolves sockets on demand.

    By default evaluation is **strict**: a fatal processor / shape failure raises
    :class:`EvaluationError` carrying the structured diagnostic.  ``isolate=True`` catches each failing
    node, records its diagnostic once and substitutes typed safe defaults at the context domain so
    unaffected branches and viewers still render.  ``diagnostics`` is an optional list (or callable
    sink) that receives every emitted record; the evaluator also exposes them on ``self.diagnostics``.
    """

    def __init__(self, graph: CompositorGraph, image: np.ndarray, source_path: str = "", frame: int = 0,
                 *, isolate: bool = False, diagnostics=None, cancel=None, cache=None, source_token=None):
        """
        Args:
            graph: The graph to evaluate.
            image: The Input node's `(H, W, 4)` float32 image; also fixes the working resolution.
            source_path: Recorded in the context (relative Read Image paths resolve against it).
            frame: Recorded in the context for time-driven nodes.
            isolate: Catch fatal node failures as diagnostics and substitute shape-correct defaults.
            diagnostics: Optional list-like sink or callable receiving each ``EvaluationDiagnostic``.
            cancel: Optional zero-argument callable returning truthy when evaluation should abort.
            cache: Optional bounded node cache (see :class:`cache.NodeCache`); ``None`` disables it.
            source_token: Identity token of the source image included in cache fingerprints.
        """
        self.graph = graph
        self.source = np.asarray(image, dtype=np.float32)
        height, width = (self.source.shape[0], self.source.shape[1]) if self.source.ndim >= 2 else (1, 1)
        self.isolate = bool(isolate)
        self.failed_nodes: set[str] = set()
        self.frame = int(frame)
        self.cancel = cancel
        self.cache = cache
        self.source_token = source_token
        self._sink = diagnostics if callable(diagnostics) else None
        self._muted_warnings = bool(isolate) or diagnostics is not None
        if diagnostics is not None and not callable(diagnostics):
            self.diagnostics = diagnostics
        else:
            self.diagnostics = []
        self.context = EvalContext(width, height, source_path, self.frame)
        self.context.on_diagnostic = self._emit
        self.context.cancel = cancel
        self._outputs: dict[str, dict[str, Value]] = {}
        self._fingerprints: dict[str, str] = {}
        self._tainted: set[str] = set()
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
        self._check_cancel()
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
    def _check_cancel(self) -> None:
        """Raise :class:`EvaluationCancelled` when the cancellation callable reports cancellation."""
        self.context.check_cancel()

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
        """Typed transparent / zero defaults for a failed or muted node's declared outputs."""
        height, width = self.context.height, self.context.width
        defaults: dict[str, Value] = {}
        for spec in node.outputs:
            if spec.type is SocketType.IMAGE:
                array = np.zeros((height, width, 4), dtype=np.float32)
            elif spec.type in (SocketType.VECTOR, SocketType.COLOR):
                array = np.zeros((4,), dtype=np.float32)
            else:
                array = np.zeros((height, width), dtype=np.float32)
            defaults[spec.key] = Value(spec.type, array)
        return defaults

    def _muted_warning(self, node, message: str) -> None:
        """Emit the per-node muted warning when this evaluation reports diagnostics."""
        if not self._muted_warnings:
            return
        self._emit(EvaluationDiagnostic(
            severity="warning",
            node_id=node.id,
            kind="muted",
            title=node.title,
            message=message,
            fatal=False,
        ))

    def _pull_inputs(self, node) -> dict[str, Value]:
        """Pull the node's active connected inputs in declaration order, checking cancellation before each."""
        active = set(_evaluation_input_keys(node))
        inputs: dict[str, Value] = {}
        for spec in node.inputs:
            if spec.key not in active:
                continue
            link = self.graph.incoming(node.id, spec.key)
            if link is None:
                continue
            self._check_cancel()
            value = self.output(link.source, link.source_socket)
            if value is not None:
                inputs[spec.key] = value
        return inputs

    def _cache_key(self, node) -> tuple[str | None, bool]:
        """Compute and record `node`'s fingerprint; return it with whether any upstream input was tainted."""
        active = set(_evaluation_input_keys(node))
        input_fingerprints: dict[str, str] = {}
        tainted = False
        for spec in node.inputs:
            if spec.key not in active:
                continue
            link = self.graph.incoming(node.id, spec.key)
            if link is None:
                continue
            source_fingerprint = self._fingerprints.get(link.source)
            if source_fingerprint is None:
                self.output(link.source, link.source_socket)
                source_fingerprint = self._fingerprints.get(link.source)
            if source_fingerprint is not None:
                input_fingerprints[spec.key] = source_fingerprint
            if link.source in self._tainted:
                tainted = True
        shape = (self.context.height, self.context.width)
        key = fingerprint_node(node, input_fingerprints, source_token=self.source_token,
                               source_shape=shape, frame=self.frame, domain=shape,
                               version=EVALUATION_VERSION)
        self._fingerprints[node.id] = key
        return (None if tainted else key), tainted

    def _discard_unmuted_cache_entry(self, node) -> None:
        """Remove an unmuted cached result so muting then unmuting recomputes instead of reusing it."""
        if self.cache is None:
            return
        input_fingerprints: dict[str, str] = {}
        for spec in node.inputs:
            link = self.graph.incoming(node.id, spec.key)
            if link is None:
                continue
            fingerprint = self._fingerprints.get(link.source)
            if fingerprint is not None:
                input_fingerprints[spec.key] = fingerprint
        unmuted = GraphNode(node.id, node.kind, node.x, node.y, dict(node.params), node.title_override, False)
        shape = (self.context.height, self.context.width)
        key = fingerprint_node(unmuted, input_fingerprints, source_token=self.source_token,
                               source_shape=shape, frame=self.frame, domain=shape,
                               version=EVALUATION_VERSION)
        self.cache.discard(key)

    def _compute(self, node) -> dict[str, Value]:
        """Resolve a node's inputs, honour mute/bypass rules, consult the cache and run its processor."""
        if node.kind == "viewer":
            self._pull_inputs(node)
            return {}
        cache_key: str | None = None
        tainted_input = False
        if self.cache is not None:
            cache_key, tainted_input = self._cache_key(node)
        muted = bool(getattr(node, "muted", False)) and node.kind not in ("input", "viewer")
        if muted:
            if is_spliceable(node.kind):
                input_key = node.inputs[0].key
                link = self.graph.incoming(node.id, input_key)
                inputs = self._pull_inputs(node) if link is not None else {}
                if input_key in inputs:
                    if tainted_input or (link is not None and link.source in self._tainted):
                        self._tainted.add(node.id)
                    self._discard_unmuted_cache_entry(node)
                    return {node.outputs[0].key: inputs[input_key]}
                diagnostic = EvaluationDiagnostic(
                    severity="error",
                    node_id=node.id,
                    kind="missing_input",
                    title=node.title,
                    message=f"node '{node.kind}': required input '{input_key}' is missing (disconnected)",
                    fatal=False,
                )
                if self.isolate:
                    self._muted_warning(
                        node,
                        f"{node.title} is muted, but its input is missing (disconnected); "
                        "returning typed safe defaults instead of bypassing",
                    )
                    return self._safe_defaults(node)
                self._emit(diagnostic)
                raise EvaluationError(diagnostic)
            self._muted_warning(
                node,
                f"{node.title} is muted; inline bypass is unsupported for '{node.kind}', "
                "so typed safe defaults are returned for its outputs",
            )
            return self._safe_defaults(node)
        if cache_key is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached
        if node.kind == "input":
            outputs = {spec.key: image_value(self.source) for spec in node.outputs}
            if cache_key is not None:
                self.cache.put(cache_key, outputs)
            return outputs
        inputs = self._pull_inputs(node)
        if not self.isolate and node.kind not in ("input", "viewer", "switch", "switch_data"):
            linked = [spec.key for spec in node.inputs if spec.key in inputs]
            missing = [key for key in required_inputs(node.kind, node.params) if key not in linked]
            if missing:
                diagnostic = EvaluationDiagnostic(
                    severity="error",
                    node_id=node.id,
                    kind="missing_input",
                    title=node.title,
                    message=f"node '{node.kind}': required input '{missing[0]}' is missing (disconnected)",
                    fatal=False,
                )
                self._emit(diagnostic)
                raise EvaluationError(diagnostic)
        previous = (self.context.node_id, self.context.node_title)
        self.context.node_id, self.context.node_title = node.id, node.title
        diagnostics_before = len(self.diagnostics)
        failed = False
        try:
            if node.kind in ("switch", "switch_data"):
                missing = [key for key in required_inputs(node.kind, node.params) if key not in inputs]
                if missing:
                    raise EvaluationError(EvaluationDiagnostic(
                        severity="error",
                        node_id=node.id,
                        kind="missing_input",
                        title=node.title,
                        message=(f"node '{node.kind}': selected input '{missing[0]}' is missing; "
                                 "no other branch is used"),
                        fatal=False,
                    ))
            outputs = process_node(node.kind, inputs, node.params, self.context)
        except EvaluationCancelled:
            raise
        except EvaluationError as error:
            self._emit(error.diagnostic)
            if self.isolate:
                self.failed_nodes.add(node.id)
                failed = True
                outputs = self._safe_defaults(node)
            else:
                raise
        except Exception as error:  # noqa: BLE001 - converted into the structured diagnostic model
            diagnostic = self._failure_diagnostic(node, error)
            self._emit(diagnostic)
            if self.isolate:
                self.failed_nodes.add(node.id)
                failed = True
                outputs = self._safe_defaults(node)
            else:
                raise EvaluationError(diagnostic) from error
        finally:
            self.context.node_id, self.context.node_title = previous
        if failed or tainted_input:
            self._tainted.add(node.id)
        if (cache_key is not None and not failed and not tainted_input
                and len(self.diagnostics) == diagnostics_before):
            self.cache.put(cache_key, outputs)
        return outputs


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


@dataclass
class EvaluationResult:
    """The outcome of one isolated, snapshot evaluation job.

    Attributes:
        images: Viewer images keyed by viewer node id (``None`` for an unwired viewer).
        diagnostics: Structured diagnostics emitted during the job, in emission order.
        failed_nodes: Ids of nodes that failed and fell back to typed defaults.
        graph: The graph snapshot the job evaluated.
        source_token: The caller-supplied source identity token, echoed unchanged.
        frame: The evaluation frame number, echoed from the job request.
        completed: ``True`` when the job ran to completion (finished, even with isolated failures).
        cancelled: ``True`` when cancellation aborted the job before completion.
    """
    images: dict[str, np.ndarray | None]
    diagnostics: list[EvaluationDiagnostic]
    failed_nodes: frozenset[str]
    graph: CompositorGraph
    source_token: object
    frame: int
    completed: bool
    cancelled: bool


def _cancelled_result(graph: CompositorGraph, source_token: object, frame: int) -> EvaluationResult:
    """The uniform cancelled-job result: no images, diagnostics or failed nodes."""
    return EvaluationResult(
        images={},
        diagnostics=[],
        failed_nodes=frozenset(),
        graph=graph,
        source_token=source_token,
        frame=frame,
        completed=False,
        cancelled=True,
    )


def evaluate_job(graph: CompositorGraph, image: np.ndarray, *, source_path: str = "", frame: int = 0,
                 cache=None, cancel=None, diagnostics=None, source_token=None) -> EvaluationResult:
    """Evaluate a snapshot of `graph` on a snapshot of `image` as one isolated job.

    The graph is deep-copied via its dict round-trip and the input image is copied at job start, so
    later caller edits cannot affect the running job.  Every reachable node is evaluated once in
    topological order; per-node failures become diagnostics and typed safe defaults while unaffected
    branches still render.  Cancellation is polled at job start, before each node computation and
    before pulling each required input link; :class:`EvaluationCancelled` from the callable or a
    processor returns a uniform cancelled result without recording a diagnostic.

    Args:
        graph: The graph to snapshot and evaluate.
        image: The `(H, W, 4)` linear straight-alpha source image.
        source_path: Directory used to resolve relative Read Image parameters.
        frame: Evaluation frame passed to time-driven nodes.
        cache: Optional bounded node cache shared across jobs; ``None`` uses per-job memoisation only.
        cancel: Optional zero-argument callable returning truthy when the job should abort.
        diagnostics: Optional sink (list-like or callable) receiving every emitted diagnostic.
        source_token: Identity token for the source image, included in cache fingerprints and echoed.

    Returns:
        An :class:`EvaluationResult` with fresh image copies detached from cache and input arrays.
    """
    snapshot = CompositorGraph.from_dict(graph.to_dict())
    source = np.array(image, dtype=np.float32, copy=True)
    frame_number = int(frame)

    try:
        if cancel is not None and cancel():
            raise EvaluationCancelled()
    except EvaluationCancelled:
        return _cancelled_result(snapshot, source_token, frame_number)

    viewers = snapshot.viewer_nodes()
    if not viewers:
        return EvaluationResult(
            images={},
            diagnostics=[],
            failed_nodes=frozenset(),
            graph=snapshot,
            source_token=source_token,
            frame=frame_number,
            completed=True,
            cancelled=False,
        )

    forward = None
    if diagnostics is not None:
        if callable(diagnostics):
            forward = diagnostics
        else:
            forward = diagnostics.append
    evaluator = GraphEvaluator(snapshot, source, source_path, frame_number, isolate=True,
                               diagnostics=forward, cancel=cancel, cache=cache, source_token=source_token)
    try:
        active: set[str] = set()
        stack = [viewer.id for viewer in viewers]
        while stack:
            node_id = stack.pop()
            if node_id in active or node_id not in snapshot.nodes:
                continue
            active.add(node_id)
            node = snapshot.nodes[node_id]
            for key in _evaluation_input_keys(node):
                link = snapshot.incoming(node_id, key)
                if link is not None:
                    stack.append(link.source)
        for node_id in snapshot.topological_order():
            if node_id in active:
                evaluator.node_outputs(node_id)
        images: dict[str, np.ndarray | None] = {}
        for viewer in viewers:
            rendered = evaluator.viewer_image(viewer.id)
            images[viewer.id] = None if rendered is None else rendered.copy()
    except EvaluationCancelled:
        return _cancelled_result(snapshot, source_token, frame_number)
    return EvaluationResult(
        images=images,
        diagnostics=list(evaluator.diagnostics),
        failed_nodes=frozenset(evaluator.failed_nodes),
        graph=snapshot,
        source_token=source_token,
        frame=frame_number,
        completed=True,
        cancelled=False,
    )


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


__all__ = ["EVALUATION_VERSION", "EvaluationCancelled", "EvaluationResult", "evaluate_job",
           "evaluate", "evaluate_all", "GraphEvaluator", "EvaluationDiagnostic", "EvaluationError",
           "linear_to_srgb", "to_display_uint16", "to_display_rgba8", "recipe", "SocketType"]
