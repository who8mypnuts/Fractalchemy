"""WP3: real raster domains — the domain-policy metadata seam (WP3-1) and domain-aware conversions (WP3-2).

WP3-1 only declares which raster domain every node kind owns or produces; no processor behaviour changes
there.  WP3-2 pins the conversion contract: spatial values keep their own shape unless an explicit
``fit=True`` resamples them, ``resolve_domain`` implements the precedence matrix, and ``process_node``
records missing-primary diagnostics, validates output shapes and never coerces outputs back to the
context.  WP3-3..WP3-7 build on these seams to remove implicit stretching to the source canvas.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy import ndimage

import fractalchemy.compositor as compositor
from fractalchemy.compositor import nodes as node_module
from fractalchemy.compositor.graph import CompositorGraph
from fractalchemy.compositor.nodes import (DOMAIN_POLICIES, NODE_KINDS, DomainPolicy, EvalContext, _fit_shape,
                                           _resized, colour_value, default_params, domain_policy, image_value,
                                           mask_value, process_node, resolve_domain, scalar_value, to_image,
                                           to_mask, to_scalar, to_vector, vector_value)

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


# --- WP3-2: domain-aware conversions ------------------------------------------------------------------------------
def test_to_image_keeps_its_own_shape_without_fit():
    """An existing image is passed through unchanged; only `fit=True` resamples to an explicit domain."""
    image = np.zeros((5, 9, 4), dtype=np.float32)
    image[..., :3] = np.linspace(0.0, 1.0, 9, dtype=np.float32)[None, :, None]
    image[..., 3] = np.linspace(0.25, 0.75, 5, dtype=np.float32)[:, None]
    context = EvalContext(20, 12)                                       # W=20, H=12 — deliberately unrelated

    kept = to_image(image_value(image), context)
    assert kept.shape == (5, 9, 4) and kept.dtype == np.float32
    np.testing.assert_array_equal(kept, image)                          # no resize, no crop
    np.testing.assert_array_equal(to_image(image_value(image), context, domain=(5, 9)), image)

    fitted = to_image(image_value(image), context, domain=(10, 18), fit=True)
    assert fitted.shape == (10, 18, 4) and fitted.dtype == np.float32
    reference = np.stack([_fit_shape(image[..., channel], 10, 18) for channel in range(4)], axis=-1)
    np.testing.assert_allclose(fitted, reference, rtol=1e-4, atol=1e-5)


def test_colour_mask_scalar_vector_broadcast_to_domain():
    """Constants broadcast to the requested domain (never falling back to the context); fields stay exact."""
    context = EvalContext(20, 12)

    colour = to_image(colour_value(np.array([0.25, 0.5, 0.75, 0.5], dtype=np.float32)), context, domain=(4, 6))
    assert colour.shape == (4, 6, 4)
    expected = np.tile(np.array([0.25, 0.5, 0.75, 0.5], dtype=np.float32), (4, 6, 1))
    np.testing.assert_allclose(colour, expected, rtol=0, atol=1e-6)     # every pixel is the constant

    matte = np.arange(21, dtype=np.float32).reshape(3, 7)
    exact = to_mask(mask_value(matte), context, domain=(3, 7))
    assert exact.ndim == 2 and exact.shape == (3, 7)                    # a mask never gains a channel axis
    np.testing.assert_array_equal(exact, matte)

    scalar = to_scalar(scalar_value(np.float32(0.25)), context, domain=(4, 6))
    assert scalar.shape == (4, 6)
    np.testing.assert_allclose(scalar, 0.25, rtol=0, atol=1e-6)

    fitted = to_scalar(mask_value(matte), context, domain=(2, 5), fit=True)
    assert fitted.shape == (2, 5)
    np.testing.assert_allclose(fitted, _fit_shape(matte, 2, 5), rtol=1e-4, atol=1e-5)

    vector = to_vector(vector_value(np.ones((4, 6, 2), dtype=np.float32)), context, 2, domain=(4, 6))
    assert vector.shape == (4, 6, 2)
    np.testing.assert_allclose(vector, 1.0, rtol=0, atol=1e-6)

    repeated = to_vector(scalar_value(np.float32(0.5)), context, 2, domain=(4, 6))
    assert repeated.shape == (4, 6, 2)
    np.testing.assert_allclose(repeated, 0.5, rtol=0, atol=1e-6)


def test_to_mask_from_image_uses_alpha_at_resolved_domain():
    """`to_mask` of an image is its alpha plane at the value's own shape — not stretched to the context."""
    image = np.zeros((5, 9, 4), dtype=np.float32)
    image[..., 3] = np.linspace(0.0, 1.0, 45, dtype=np.float32).reshape(5, 9)
    alpha = image[..., 3].copy()
    context = EvalContext(20, 12)

    own = to_mask(image_value(image), context)
    assert own.ndim == 2 and own.shape == (5, 9)
    np.testing.assert_array_equal(own, alpha)

    fitted = to_mask(image_value(image), context, domain=(8, 10), fit=True)
    assert fitted.shape == (8, 10)
    np.testing.assert_allclose(fitted, _fit_shape(alpha, 8, 10), rtol=0, atol=1e-5)


def test_resolve_domain_precedence_matrix():
    """The pinned precedence: inherit → primary shape; generator → context; explicit → supplied; combine → socket."""
    context = EvalContext(12, 10)                                       # W=12, H=10 → context domain (10, 12)
    assert (context.height, context.width) == (10, 12)
    plane = np.zeros((5, 7), dtype=np.float32)

    # inherit: the primary input's own shape wins ...
    inherit = DomainPolicy("inherit")
    assert resolve_domain(inherit, {"input": mask_value(plane)}, context) == (5, 7)
    # ... and with no primary input the context is used.
    assert resolve_domain(inherit, {}, context) == (10, 12)
    assert resolve_domain(inherit, {"input": None}, context) == (10, 12)

    # generator / data: always the context, even with an unrelated input present.
    assert resolve_domain("color", {"input": mask_value(np.zeros((2, 2)))}, context) == (10, 12)
    assert resolve_domain(DomainPolicy("generator"), {"x": mask_value(np.zeros((2, 2)))}, context) == (10, 12)
    assert resolve_domain(DomainPolicy("data"), {}, context) == (10, 12)

    # explicit: the supplied domain wins (the context is the documented fallback without one).
    assert resolve_domain("crop", {}, context, supplied=(3, 4)) == (3, 4)
    assert resolve_domain(DomainPolicy("explicit"), {}, context, supplied=(3, 4)) == (3, 4)
    assert resolve_domain(DomainPolicy("explicit"), {}, context) == (10, 12)

    # combine: the declared domain socket's shape wins over any other socket ...
    mix = domain_policy("mix")                                          # domain_input == "bg"
    assert resolve_domain(mix, {"fg": mask_value(np.zeros((2, 2))), "bg": mask_value(plane)}, context) == (5, 7)
    quiet = EvalContext(12, 10)
    resolve_domain(mix, {"bg": mask_value(plane)}, quiet)
    assert not quiet.diagnostics

    # ... and a missing declared socket falls back to the context with a diagnostic on the context.
    sink = EvalContext(12, 10)
    assert resolve_domain(mix, {"fg": mask_value(plane)}, sink) == (10, 12)
    assert len(sink.diagnostics or []) == 1
    assert "bg" in sink.diagnostics[0]
    assert resolve_domain("mix", {"fg": mask_value(plane), "bg": None}, sink) == (10, 12)
    assert len(sink.diagnostics or []) == 2


def test_missing_primary_returns_default_at_context_domain():
    """A node with no primary input still runs: transparent zeros at the context + one naming diagnostic."""
    context = EvalContext(8, 6)                                         # W=8, H=6 → the context image is (6, 8, 4)
    outputs = process_node("exposure", {}, {}, context)
    image = outputs["output"].array
    assert image.shape == (6, 8, 4) and image.dtype == np.float32
    np.testing.assert_array_equal(image, np.zeros((6, 8, 4), dtype=np.float32))
    assert context.diagnostics is not None and len(context.diagnostics) == 1
    assert "exposure" in context.diagnostics[0]


def test_process_node_does_not_coerce_output_to_context(monkeypatch):
    """process_node keeps whatever shape a processor returns; it never stretches back to the context."""
    monkeypatch.setitem(node_module._PROCESSORS, "test_shape",
                        lambda inputs, params, context: {"output": image_value(np.ones((3, 5, 4), np.float32))})
    outputs = process_node("test_shape", {"input": image_value(np.ones((8, 8, 4), np.float32))}, {},
                           EvalContext(8, 8))
    assert outputs["output"].array.shape == (3, 5, 4)

    # The conversion boundary: crop resolves at the input's own shape and crops a (4, 4) window.
    source = np.zeros((8, 8, 4), dtype=np.float32)
    source[..., 3] = 1.0
    cropped = eval_processor("crop", {"input": image_value(source)},
                             {"x": 0.5, "y": 0.5, "width": 0.5, "height": 0.5})
    assert cropped["output"].shape == (4, 4, 4)


def test_process_node_validates_bad_output_shape_and_channels(monkeypatch):
    """IMAGE outputs must be non-empty (H, W, 4) and MASK outputs 2-D; bad results raise, never coerce."""
    for bad in (np.ones((3, 5, 3), np.float32), np.zeros((0, 5, 4), np.float32)):
        monkeypatch.setitem(node_module._PROCESSORS, "exposure",
                            lambda inputs, params, context, bad=bad: {"output": image_value(bad)})
        with pytest.raises(ValueError) as error:
            process_node("exposure", {"input": image_value(np.ones((8, 8, 4), np.float32))}, {}, EvalContext(8, 8))
        assert "exposure" in str(error.value)
        assert "4" in str(error.value) and "shape" in str(error.value)

    monkeypatch.setitem(node_module._PROCESSORS, "test_mask",
                        lambda inputs, params, context: {"output": mask_value(np.ones((5,), np.float32))})
    with pytest.raises(ValueError, match="mask"):
        process_node("test_mask", {}, {}, EvalContext(8, 8))


def test_legacy_fit_shape_helper_still_bilinear_zoom_crop_pad():
    """`_fit_shape` / `_resized` keep the frozen bilinear-zoom + top-left-crop/pad contract."""
    plane = np.array([[1.0, 2.0], [3.0, 4.0]], dtype=np.float32)
    reference = ndimage.zoom(plane, (1.5, 1.5), order=1, mode="nearest")
    fitted = _fit_shape(plane, 3, 3)
    np.testing.assert_allclose(fitted, reference, rtol=0, atol=1e-5)
    assert fitted.ndim == 2 and fitted.shape == (3, 3) and fitted.dtype == np.float32
    np.testing.assert_array_equal(_resized(plane, 3, 3), fitted)        # the exported alias
    np.testing.assert_array_equal(_fit_shape(plane, 2, 2), plane)       # already the right shape

    ramp = np.arange(16, dtype=np.float32).reshape(4, 4)
    smaller = _fit_shape(ramp, 2, 2)
    np.testing.assert_array_equal(smaller, ndimage.zoom(ramp, (0.5, 0.5), order=1, mode="nearest"))
    assert smaller.shape == (2, 2)
