"""The compositor's Qt-free core: images, nodes, the graph, evaluation, the document and persistence.

The Qt window lives in `fractalchemy.ui.compositor`; nothing here imports Qt.  The one data type that
travels through the pipeline is a linear, straight-alpha `(H, W, 4)` float32 image (`images.py`), and
conversions happen only at the edges: loading (`images.load_image`), display and saving (`evaluate`).
Nodes additionally exchange typed values (masks, scalar fields, depth, vectors, colours) which
`nodes.to_image` / `to_mask` / `to_scalar` convert at the edge of an image processor; since WP3-2 a
spatial value keeps its own shape unless the caller asks for an explicit `fit=True` resample.
"""

from .alpha import (ALPHA_EPSILON, premultiply, run_gaussian, run_premultiplied, safe_alpha, sample_plane,
                    sample_premultiplied, shift_plane, shift_premultiplied, unpremultiply)
from .colour import (apply_display_transform, decode_colour_param, display_transform_ids,
                     display_transform_label, linear_to_srgb, srgb_to_linear, to_display_rgba8,
                     to_display_uint16)
from .cache import EVALUATION_VERSION, CacheStats, NodeCache, fingerprint_node
from .clipboard import (MIME_TYPE, TEXT_PREFIX, parse_selection_payload, selection_payload, serialize_payload,
                        validate_payload)
from .diagnostics import EvaluationCancelled, EvaluationDiagnostic, EvaluationError
from .document import CompositorDocument
from .effects import (EffectFragment, apply_effect_to_graph, builtin_effects, ensure_effect_extension,
                      extract_effect, load_effect_file, save_effect_file)
from .evaluate import (EvaluationResult, GraphEvaluator, evaluate, evaluate_all, evaluate_job, recipe)
from .graph import CompositorGraph, GraphNode, Link, parse_graph_strict, sockets_compatible
from .images import ImageLoadError, LoadedImage, load_image
from .io import GRAPH_FORMAT, GRAPH_FORMAT_VERSION, export_graph, import_graph, read_embedded_graph
from .nodes import (ADDABLE_KINDS, ALPHA_CATEGORIES, ALPHA_CLASSIFICATIONS, BLEND_MODES, DOMAIN_POLICIES,
                    DOMAIN_POLICY_KINDS, MAX_IMAGE_DIMENSION, DomainPolicy, EvalContext, NODE_KINDS, NodeKind,
                    ParamSpec, SocketSpec,
                    SocketType, Value, alpha_category, alpha_coverage_problems, colour_value, default_params,
                    domain_coverage_problems, domain_policy, is_spliceable, process, process_node, required_inputs,
                    resolve_domain, to_colour)

__all__ = [
    "CompositorDocument",
    "EffectFragment",
    "extract_effect",
    "apply_effect_to_graph",
    "builtin_effects",
    "load_effect_file",
    "save_effect_file",
    "ensure_effect_extension",
    "CompositorGraph",
    "GraphNode",
    "Link",
    "parse_graph_strict",
    "sockets_compatible",
    "MIME_TYPE",
    "TEXT_PREFIX",
    "selection_payload",
    "serialize_payload",
    "parse_selection_payload",
    "validate_payload",
    "ImageLoadError",
    "LoadedImage",
    "load_image",
    "GRAPH_FORMAT",
    "GRAPH_FORMAT_VERSION",
    "export_graph",
    "import_graph",
    "read_embedded_graph",
    "ALPHA_EPSILON",
    "premultiply",
    "unpremultiply",
    "safe_alpha",
    "run_premultiplied",
    "run_gaussian",
    "sample_plane",
    "sample_premultiplied",
    "shift_plane",
    "shift_premultiplied",
    "ADDABLE_KINDS",
    "ALPHA_CATEGORIES",
    "ALPHA_CLASSIFICATIONS",
    "alpha_category",
    "alpha_coverage_problems",
    "DOMAIN_POLICIES",
    "DOMAIN_POLICY_KINDS",
    "MAX_IMAGE_DIMENSION",
    "DomainPolicy",
    "domain_policy",
    "domain_coverage_problems",
    "BLEND_MODES",
    "EvalContext",
    "NODE_KINDS",
    "NodeKind",
    "ParamSpec",
    "SocketSpec",
    "SocketType",
    "Value",
    "colour_value",
    "to_colour",
    "default_params",
    "process",
    "process_node",
    "required_inputs",
    "is_spliceable",
    "resolve_domain",
    "EVALUATION_VERSION",
    "CacheStats",
    "NodeCache",
    "fingerprint_node",
    "evaluate",
    "evaluate_all",
    "evaluate_job",
    "EvaluationResult",
    "EvaluationCancelled",
    "GraphEvaluator",
    "EvaluationDiagnostic",
    "EvaluationError",
    "linear_to_srgb",
    "srgb_to_linear",
    "decode_colour_param",
    "display_transform_ids",
    "display_transform_label",
    "apply_display_transform",
    "recipe",
    "to_display_rgba8",
    "to_display_uint16",
]
