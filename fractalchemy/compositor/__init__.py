"""The compositor's Qt-free core: images, nodes, the graph, evaluation, the document and persistence.

The Qt window lives in `fractalchemy.ui.compositor`; nothing here imports Qt.  The one data type that
travels through the pipeline is a linear, straight-alpha `(H, W, 4)` float32 image (`images.py`), and
conversions happen only at the edges: loading (`images.load_image`), display and saving (`evaluate`).
Nodes additionally exchange typed values (masks, scalar fields, depth, vectors, colours) which
`nodes.to_image` / `to_mask` / `to_scalar` widen at the edge of an image processor.
"""

from .document import CompositorDocument
from .evaluate import (GraphEvaluator, evaluate, evaluate_all, linear_to_srgb, recipe, to_display_rgba8,
                       to_display_uint16)
from .graph import CompositorGraph, GraphNode, Link, sockets_compatible
from .images import ImageLoadError, LoadedImage, load_image
from .nodes import (ADDABLE_KINDS, BLEND_MODES, EvalContext, NODE_KINDS, NodeKind, ParamSpec, SocketSpec,
                    SocketType, Value, default_params, process, process_node)

__all__ = [
    "CompositorDocument",
    "CompositorGraph",
    "GraphNode",
    "Link",
    "sockets_compatible",
    "ImageLoadError",
    "LoadedImage",
    "load_image",
    "ADDABLE_KINDS",
    "BLEND_MODES",
    "EvalContext",
    "NODE_KINDS",
    "NodeKind",
    "ParamSpec",
    "SocketSpec",
    "SocketType",
    "Value",
    "default_params",
    "process",
    "process_node",
    "evaluate",
    "evaluate_all",
    "GraphEvaluator",
    "linear_to_srgb",
    "recipe",
    "to_display_rgba8",
    "to_display_uint16",
]
