"""Evaluating the graph and converting between the pipeline's linear values and display values.

`evaluate` runs the graph on one `(H, W, 4)` linear straight-alpha float32 image and returns the
primary viewer's input (or `None` when it is unwired); `evaluate_all` returns every viewer's image.
Evaluation is *pull* based: a viewer asks its upstream sockets for values, each node runs at most once
per evaluation frame, and every port is memoised by ``(node_id, socket_key)``.  `linear_to_srgb` and
`to_display_uint16` are the display / save edge; `recipe` produces the plain-text grading note that is
embedded in every saved composite.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .graph import CompositorGraph
from .nodes import EvalContext, NODE_KINDS, SocketType, Value, image_value, process_node, to_image


def linear_to_srgb(values: np.ndarray) -> np.ndarray:
    """The sRGB transfer function on linear 0..1 values (float32 in, float32 out)."""
    v = np.asarray(values, dtype=np.float32)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.power(np.clip(v, 0.0, None), 1.0 / 2.4) - 0.055).astype(np.float32)


def to_display_uint16(image: np.ndarray) -> np.ndarray:
    """A linear straight-alpha float32 image as display-referred uint16 RGBA (what `save_image` takes)."""
    out = np.empty(image.shape, dtype=np.uint16)
    rgb = np.clip(linear_to_srgb(image[..., :3]), 0.0, 1.0)
    out[..., :3] = np.round(rgb * 65535.0).astype(np.uint16)
    out[..., 3] = np.round(np.clip(image[..., 3], 0.0, 1.0) * 65535.0).astype(np.uint16)
    return out


def to_display_rgba8(image: np.ndarray) -> np.ndarray:
    """A linear straight-alpha float32 image as 8-bit sRGB RGBA for the viewer."""
    return (to_display_uint16(image).astype(np.uint32) // 257).astype(np.uint8)


class GraphEvaluator:
    """One evaluation frame: memoises every node's outputs and resolves sockets on demand."""

    def __init__(self, graph: CompositorGraph, image: np.ndarray, source_path: str = "", frame: int = 0):
        """
        Args:
            graph: The graph to evaluate.
            image: The Input node's `(H, W, 4)` float32 image; also fixes the working resolution.
            source_path: Recorded in the context (relative Read Image paths resolve against it).
            frame: Recorded in the context for time-driven nodes.
        """
        self.graph = graph
        self.source = np.asarray(image, dtype=np.float32)
        height, width = (self.source.shape[0], self.source.shape[1]) if self.source.ndim >= 2 else (1, 1)
        self.context = EvalContext(width, height, source_path, frame)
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
        return to_image(value, self.context)

    # --- internals -----------------------------------------------------------------------------------------
    def _compute(self, node) -> dict[str, Value]:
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
        return process_node(node.kind, inputs, node.params, self.context)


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


__all__ = ["evaluate", "evaluate_all", "GraphEvaluator", "linear_to_srgb", "to_display_uint16",
           "to_display_rgba8", "recipe", "SocketType"]
