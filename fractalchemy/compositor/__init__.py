"""The compositor's Qt-free core: images, nodes, the graph, evaluation, the document and persistence.

The Qt window lives in `fractalchemy.ui.compositor`; nothing here imports Qt.  The one data type that
travels through the pipeline is a linear, straight-alpha `(H, W, 4)` float32 image (`images.py`), and
conversions happen only at the edges: loading (`images.load_image`), display and saving (`evaluate`).
"""

from .document import CompositorDocument
from .evaluate import evaluate, linear_to_srgb, recipe, to_display_rgba8, to_display_uint16
from .graph import CompositorGraph, GraphNode, Link
from .images import ImageLoadError, LoadedImage, load_image
from .nodes import NODE_KINDS, NodeKind, ParamSpec, default_params

__all__ = [
    "CompositorDocument",
    "CompositorGraph",
    "GraphNode",
    "Link",
    "ImageLoadError",
    "LoadedImage",
    "load_image",
    "NODE_KINDS",
    "NodeKind",
    "ParamSpec",
    "default_params",
    "evaluate",
    "linear_to_srgb",
    "recipe",
    "to_display_rgba8",
    "to_display_uint16",
]
