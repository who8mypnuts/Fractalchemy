"""Evaluating the graph and converting between the pipeline's linear values and display values.

`evaluate` runs the graph topologically on one `(H, W, 4)` linear straight-alpha float32 image and
returns the viewer's input (or `None` when the Output node is unwired).  `linear_to_srgb` and
`to_display_uint16` are the display / save edge; `recipe` produces the plain-text grading note that
is embedded in every saved composite.
"""

from __future__ import annotations

import numpy as np

from .graph import CompositorGraph
from .nodes import NODE_KINDS, process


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


def evaluate(graph: CompositorGraph, image: np.ndarray) -> np.ndarray | None:
    """Run the graph on `image` and return the viewer's input, or None when it has none."""
    viewer = graph.viewer_node()
    if viewer is None or graph.source_of(viewer.id) is None:
        return None
    results: dict[str, np.ndarray] = {}
    for node_id in graph.topological_order():
        node = graph.nodes.get(node_id)
        if node is None:
            continue
        if node.kind == "input":
            results[node_id] = image
            continue
        source = graph.source_of(node_id)
        if source is None or source not in results:
            continue
        if node.kind == "viewer":
            results[node_id] = results[source]
        else:
            results[node_id] = process(node.kind, results[source], node.params)
    return results.get(viewer.id)


def recipe(graph: CompositorGraph, source_path: str = "") -> str:
    """A plain-text description of the graph's grading, embedded in saved composites."""
    lines = ["Fractalchemy compositor recipe"]
    if source_path:
        lines.append(f"source: {source_path}")
    linear = [node for node_id in graph.topological_order()
              if (node := graph.nodes.get(node_id)) is not None and node.kind not in ("input", "viewer")]
    if not linear:
        lines.append("grading: none (the input passed through)")
        return "\n".join(lines) + "\n"
    lines.append("grading (in order):")
    for node in linear:
        kind = NODE_KINDS.get(node.kind)
        if kind is None:
            continue
        values = ", ".join(f"{spec.name}={node.params.get(spec.name, spec.default):g}" for spec in kind.params)
        lines.append(f"- {kind.title}: {values}")
    return "\n".join(lines) + "\n"


__all__ = ["evaluate", "linear_to_srgb", "to_display_uint16", "to_display_rgba8", "recipe"]
