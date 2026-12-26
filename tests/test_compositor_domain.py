"""WP3: real raster domains — the domain-policy metadata seam (WP3-1).

WP3-1 only declares which raster domain every node kind owns or produces; no processor behaviour changes here.
WP3-2..WP3-7 build on these declarations to remove implicit stretching to the source canvas.
"""

from __future__ import annotations

import numpy as np
import pytest

import fractalchemy.compositor as compositor
from fractalchemy.compositor import nodes as node_module
from fractalchemy.compositor.graph import CompositorGraph
from fractalchemy.compositor.nodes import (DOMAIN_POLICIES, NODE_KINDS, DomainPolicy, EvalContext, default_params,
                                           domain_policy, image_value, process_node)

# The pinned family sets (plans/compositor-tests.md, WP3-1).
GENERATOR_KINDS = frozenset({
    "input", "color", "gradient", "checker", "grid", "noise", "voronoi", "wave", "bricks", "shape", "read_image",
    "constant_mask", "noise_mask", "time", "rectangle_mask", "ellipse_mask", "value",
})
EXPLICIT_KINDS = frozenset({"crop", "resize", "reformat", "rotate90", "tile", "border_extend"})
COMBINE_KINDS = frozenset({
    "copy_alpha", "copy_rgb", "set_alpha", "displace", "stmap", "defocus", "channel_boolean", "combine_rgba",
    "combine_rgb", "combine_hsva", "combine_pass", "mix", "merge", "alpha_over", "alpha_under", "porter_duff",
    "key_mix", "z_combine", "depth_merge", "dissolve", "difference", "light_wrap", "drop_shadow", "stroke",
    "texture_overlay", "premultiplied_merge", "mask_combine", "chroma_key", "difference_key", "despill",
    "edge_extend", "holdout", "mask_mix", "switch", "math", "scalar_mix", "compare", "switch_data",
})
FIT_AUX_KINDS = frozenset({
    "mix", "merge", "alpha_over", "alpha_under", "porter_duff", "key_mix", "z_combine", "depth_merge", "dissolve",
    "difference", "light_wrap", "drop_shadow", "stroke", "texture_overlay", "premultiplied_merge", "mask_combine",
    "chroma_key", "difference_key", "despill", "mask_mix", "holdout", "edge_extend", "displace", "stmap", "defocus",
    "channel_boolean", "combine_rgba", "combine_rgb", "combine_hsva", "combine_pass", "copy_alpha", "copy_rgb",
    "set_alpha",
})
NO_FIT_AUX_COMBINE = frozenset({"math", "scalar_mix", "compare", "switch", "switch_data"})
PINNED_DOMAIN_INPUTS = {
    "mix": "bg", "merge": "b", "alpha_over": "bg", "alpha_under": "bg", "porter_duff": "bg", "key_mix": "bg",
    "light_wrap": "bg", "premultiplied_merge": "bg", "dissolve": "b", "difference": "b",
    "z_combine": "image_a", "depth_merge": "image_a", "mask_combine": "a", "copy_alpha": "input",
    "copy_rgb": "input", "set_alpha": "input", "displace": "input", "stmap": "input", "defocus": "input",
    "channel_boolean": "input", "chroma_key": "input", "difference_key": "input", "despill": "input",
    "edge_extend": "input", "holdout": "input", "mask_mix": "input", "drop_shadow": "input", "stroke": "input",
    "texture_overlay": "input", "math": "input", "scalar_mix": "input", "compare": "input", "combine_rgba": "r",
    "combine_rgb": "r", "combine_pass": "r", "combine_hsva": "h", "switch": "input1", "switch_data": "input1",
}
# The frozen pre-WP3 serialisation of a fresh graph (v2 fields/keys only).
FROZEN_DEFAULT_GRAPH = {
    "version": 2,
    "counter": 2,
    "nodes": [
        {"id": "input-1", "kind": "input", "x": 40.0, "y": 140.0, "params": {}, "title": ""},
        {"id": "viewer-2", "kind": "viewer", "x": 480.0, "y": 100.0, "params": {}, "title": ""},
    ],
    "links": [{"source": "input-1", "target": "viewer-2", "source_socket": "output", "target_socket": "input"}],
}


def eval_processor(kind: str, inputs: dict, params: dict | None = None, context: EvalContext | None = None):
    """Run one processor with arbitrary typed sockets and return its outputs as plain arrays."""
    if context is None:
        reference = next(value.array for value in inputs.values() if value is not None)
        context = EvalContext(reference.shape[1], reference.shape[0])
    outputs = process_node(kind, inputs, params or {}, context)
    return {key: value.array for key, value in outputs.items()}


# --- WP3-1: domain-policy metadata --------------------------------------------------------------------------------
def test_domain_policy_dataclass_defaults_and_unknown_kind():
    default = DomainPolicy("inherit")
    assert default.policy == "inherit"
    assert default.domain_input is None
    assert default.fit_aux_inputs is False

    declared = DomainPolicy("combine", "bg")
    assert declared.policy == "combine"
    assert declared.domain_input == "bg"
    assert declared.fit_aux_inputs is False

    fitted = DomainPolicy("combine", "bg", True)
    assert (fitted.policy, fitted.domain_input, fitted.fit_aux_inputs) == ("combine", "bg", True)

    with pytest.raises(KeyError):
        domain_policy("no-such-kind")
    with pytest.raises(KeyError):
        DOMAIN_POLICIES["no-such-kind"]


def test_every_node_kind_has_valid_domain_policy(monkeypatch):
    assert set(DOMAIN_POLICIES) == set(NODE_KINDS)
    assert node_module.DOMAIN_POLICY_KINDS == frozenset({"inherit", "generator", "explicit", "combine", "data"})
    assert compositor.DOMAIN_POLICIES is DOMAIN_POLICIES
    assert compositor.DomainPolicy is DomainPolicy
    assert compositor.domain_policy is domain_policy
    assert compositor.domain_coverage_problems is node_module.domain_coverage_problems

    for kind in NODE_KINDS:
        declaration = domain_policy(kind)
        assert isinstance(declaration, DomainPolicy)
        assert declaration.policy in node_module.DOMAIN_POLICY_KINDS
        assert isinstance(declaration.fit_aux_inputs, bool)
        if declaration.policy == "combine":
            assert declaration.domain_input in {socket.key for socket in NODE_KINDS[kind].inputs}
        else:
            assert declaration.domain_input is None

    assert node_module.domain_coverage_problems(NODE_KINDS) == []
    # A kind added to the definitions without a declaration is reported, never silently inherited.
    synthetic = {**NODE_KINDS, "future_kind": NODE_KINDS["viewer"]}
    assert node_module.domain_coverage_problems(synthetic) == ["future_kind: unclassified"]

    # Negative coverage: unknown policies and bad combine domain sockets are reported too.
    monkeypatch.setitem(DOMAIN_POLICIES, "blur", DomainPolicy("mystery"))
    monkeypatch.setitem(DOMAIN_POLICIES, "mix", DomainPolicy("combine", "no_such_socket"))
    problems = node_module.domain_coverage_problems(["blur", "mix"])
    assert len(problems) == 2
    assert any("blur" in problem and "mystery" in problem for problem in problems)
    assert any("mix" in problem and "no_such_socket" in problem for problem in problems)


def test_domain_policy_pinned_families():
    families = {policy: {kind for kind, declaration in DOMAIN_POLICIES.items() if declaration.policy == policy}
                for policy in node_module.DOMAIN_POLICY_KINDS}
    assert families["generator"] == GENERATOR_KINDS
    assert families["explicit"] == EXPLICIT_KINDS
    assert families["data"] == {"viewer"}
    assert families["combine"] == COMBINE_KINDS
    assert families["inherit"] == set(NODE_KINDS) - GENERATOR_KINDS - EXPLICIT_KINDS - COMBINE_KINDS - {"viewer"}

    # Every combine names an existing input socket, and the pinned table is exact (no socket-key typos).
    assert PINNED_DOMAIN_INPUTS == {kind: declaration.domain_input
                                    for kind, declaration in DOMAIN_POLICIES.items()
                                    if declaration.policy == "combine"}
    for kind, socket in PINNED_DOMAIN_INPUTS.items():
        assert socket in {spec.key for spec in NODE_KINDS[kind].inputs}

    # fit_aux_inputs matches the pinned predicate: True for the listed spatial combine kinds, False for the
    # scalar-only utilities and the index switches.
    assert {kind for kind in COMBINE_KINDS if DOMAIN_POLICIES[kind].fit_aux_inputs} == FIT_AUX_KINDS
    assert {kind for kind in COMBINE_KINDS if not DOMAIN_POLICIES[kind].fit_aux_inputs} == NO_FIT_AUX_COMBINE
    for kind in ("math", "map_range", "scalar_clamp", "scalar_mix", "compare"):
        assert DOMAIN_POLICIES[kind].fit_aux_inputs is False
    for kind in ("switch", "switch_data"):
        assert DOMAIN_POLICIES[kind].fit_aux_inputs is False

    # Representative inherit kinds stay on their primary input's domain.
    for kind in ("exposure", "blur", "mask_blur", "transform", "luma_key", "separate_rgba", "map_range",
                 "scalar_clamp"):
        assert DOMAIN_POLICIES[kind].policy == "inherit"


def test_domain_policy_serialisation_unchanged():
    graph = CompositorGraph.default()
    assert graph.to_dict() == FROZEN_DEFAULT_GRAPH
    assert CompositorGraph.from_dict(graph.to_dict()).to_dict() == FROZEN_DEFAULT_GRAPH
    # Node specs and defaults of the pinned kinds are untouched by the metadata.
    assert default_params("crop") == {"x": 0, "y": 0, "width": 1, "height": 1, "feather": 0}
    assert default_params("resize") == {"width": 1920, "height": 1080, "filter": "Bilinear"}
    assert default_params("mix") == {"blend": "Over", "factor": 1}
    assert [spec.key for spec in NODE_KINDS["crop"].inputs] == ["input"]
    assert [spec.key for spec in NODE_KINDS["resize"].inputs] == ["input"]
    assert [spec.key for spec in NODE_KINDS["mix"].inputs] == ["fg", "bg", "mask"]


def test_processors_still_run_without_metadata():
    height, width = 8, 12
    context = EvalContext(width, height)
    image = np.zeros((height, width, 4), dtype=np.float32)
    image[..., :3] = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :, None]
    image[..., 3] = 1.0

    exposure = eval_processor("exposure", {"input": image_value(image)}, {}, context)
    np.testing.assert_array_equal(exposure["output"], image)            # default gain 1.0 is a no-op

    cropped = eval_processor("crop", {"input": image_value(image)}, {}, context)
    np.testing.assert_array_equal(cropped["output"], image)             # full-frame crop is identity

    generated = eval_processor("color", {}, {}, context)
    assert generated["output"].shape == (height, width, 4)
    assert generated["output"].dtype == np.float32
    assert np.isfinite(generated["output"]).all()
    np.testing.assert_array_equal(generated["output"], np.tile(generated["output"][0, 0], (height, width, 1)))
    assert generated["output"][..., 3].min() == pytest.approx(1.0)      # default alpha

    background = np.zeros((height, width, 4), dtype=np.float32)
    background[..., 3] = 1.0
    mixed = eval_processor("mix", {"fg": image_value(image), "bg": image_value(background)}, {}, context)
    np.testing.assert_array_equal(mixed["output"], image)               # source-over with an opaque foreground
