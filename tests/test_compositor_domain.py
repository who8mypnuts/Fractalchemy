"""WP3: real raster domains — the domain-policy metadata seam (WP3-1) and domain-aware conversions (WP3-2).

WP3-1 only declares which raster domain every node kind owns or produces; no processor behaviour changes
there.  WP3-2 pins the conversion contract: spatial values keep their own shape unless an explicit
``fit=True`` resamples them, ``resolve_domain`` implements the precedence matrix, and ``process_node``
records missing-primary diagnostics, validates output shapes and never coerces outputs back to the
context.  WP3-3..WP3-7 build on these seams to remove implicit stretching to the source canvas.
"""

from __future__ import annotations

import dataclasses
import importlib
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from scipy import ndimage

import fractalchemy.compositor as compositor
from fractalchemy.compositor import images as compositor_images
from fractalchemy.compositor import nodes as node_module
from fractalchemy.compositor.alpha import premultiply, unpremultiply
from fractalchemy.compositor.diagnostics import EvaluationDiagnostic, EvaluationError
from fractalchemy.compositor.evaluate import GraphEvaluator, evaluate, evaluate_all, recipe
from fractalchemy.compositor.graph import CompositorGraph
from fractalchemy.compositor.nodes import (DOMAIN_POLICIES, MAX_IMAGE_DIMENSION, NODE_KINDS, DomainPolicy,
                                           EvalContext, SocketType, _fit_shape, _resized, colour_value,
                                           default_params, depth_value, domain_policy, image_value, mask_value,
                                           process_node, resolve_domain, scalar_value, to_image, to_mask, to_scalar,
                                           to_vector, vector_value)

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
# The frozen default-graph serialisation (WP6-1 schema v3 exact shape).
FROZEN_DEFAULT_GRAPH = {
    "version": 3,
    "counter": 2,
    "title": "",
    "nodes": [
        {"id": "input-1", "kind": "input", "x": 40.0, "y": 140.0, "params": {}, "title": "", "muted": False},
        {"id": "viewer-2", "kind": "viewer", "x": 480.0, "y": 100.0, "params": {}, "title": "", "muted": False},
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


# --- WP3-3: explicit geometry and dimension validation -----------------------------------------------------------
def _unique_source(height: int, width: int) -> np.ndarray:
    """A small `(H, W, 4)` image where every pixel is distinct."""
    y, x = np.mgrid[0:height, 0:width]
    image = np.empty((height, width, 4), dtype=np.float32)
    image[..., 0] = (y * width + x) / float(height * width)
    image[..., 1] = x / float(max(1, width))
    image[..., 2] = y / float(max(1, height))
    image[..., 3] = 0.25 + 0.75 * ((y * width + x) / float(height * width))
    return image


def _fringe_source(height: int = 8, width: int = 8) -> np.ndarray:
    """Opaque red left half with transparent hidden green right half."""
    image = np.zeros((height, width, 4), dtype=np.float32)
    split = width // 2
    image[:, :split, 0] = 1.0
    image[:, :split, 3] = 1.0
    image[:, split:, 1] = 1.0
    return image


def _alpha_safe_resize_reference(image: np.ndarray, width: int, height: int, order: int) -> np.ndarray:
    """Independent premultiplied scipy reference for endpoint-mapped resize."""
    premultiplied = premultiply(image)
    source_y = np.linspace(0.0, image.shape[0] - 1.0, height, dtype=np.float32)
    source_x = np.linspace(0.0, image.shape[1] - 1.0, width, dtype=np.float32)
    grid_x, grid_y = np.meshgrid(source_x, source_y)
    channels = [ndimage.map_coordinates(premultiplied[..., channel], [grid_y, grid_x], order=order,
                                        mode="constant", cval=0.0) for channel in range(4)]
    return unpremultiply(np.stack(channels, axis=-1).astype(np.float32))


def test_crop_dimensions_odd_sizes_and_clamped_bounds():
    source = _unique_source(9, 11)
    height, width = source.shape[:2]
    assert MAX_IMAGE_DIMENSION == 8192 and node_module.MAX_IMAGE_DIMENSION == 8192

    cases = [
        ((0.25, 0.25, 0.5, 0.5), (2, 2, 8, 7)),
        ((0.9, 0.9, 0.9, 0.9), (9, 7, 11, 9)),
        ((-0.5, -0.5, -0.2, -0.2), (0, 0, 1, 1)),
        ((0.5, 0.5, 0.0, 0.0), (5, 4, 6, 5)),
    ]
    for (x, y, crop_w, crop_h), expected_bounds in cases:
        params = {"x": x, "y": y, "width": crop_w, "height": crop_h}
        x0 = min(width - 1, max(0, int(round(x * (width - 1)))))
        y0 = min(height - 1, max(0, int(round(y * (height - 1)))))
        x1 = min(width, max(x0 + 1, int(round((x + crop_w) * width))))
        y1 = min(height, max(y0 + 1, int(round((y + crop_h) * height))))
        assert (x0, y0, x1, y1) == expected_bounds
        out = eval_processor("crop", {"input": image_value(source)}, params)["output"]
        expected = source[y0:y1, x0:x1]
        assert out.shape == expected.shape and out.dtype == np.float32
        np.testing.assert_array_equal(out, expected)

    feather = eval_processor("crop", {"input": image_value(source)},
                             {"x": 0.25, "y": 0.25, "width": 0.5, "height": 0.5, "feather": 20})["output"]
    assert feather.shape == (5, 6, 4) and feather.dtype == np.float32
    assert np.isfinite(feather).all() and not np.isnan(feather).any()
    center = feather[feather.shape[0] // 2, feather.shape[1] // 2, 3]
    assert center == pytest.approx(source[2 + 2, 2 + 3, 3], abs=1e-5)
    assert feather[0, :, 3].max() < center and feather[:, 0, 3].max() < center


@pytest.mark.parametrize("width, height, filter_name",
                         [(4, 3, "Nearest"), (13, 9, "Bilinear"), (7, 5, "Bicubic")])
def test_resize_exact_dimensions_all_filters_and_alpha_safe(width, height, filter_name):
    order = {"Nearest": 0, "Bilinear": 1, "Bicubic": 3}[filter_name]
    fringe = _fringe_source(5, 7)
    before = fringe.copy()
    out = eval_processor("resize", {"input": image_value(fringe)},
                         {"width": width, "height": height, "filter": filter_name})["output"]
    assert out.shape == (height, width, 4) and out.dtype == np.float32
    np.testing.assert_array_equal(fringe, before)                        # source is never mutated
    transparent = out[..., 3] <= 1e-8
    np.testing.assert_array_equal(out[..., :3][transparent], 0.0)        # transparent RGB stays exactly 0
    visible = out[..., 3] > 1e-4
    assert out[..., 1][visible].max() <= 1e-4                            # hidden green never bleeds
    if filter_name == "Nearest":
        opaque_red = out[..., :3][out[..., 3] > 0.5]
        np.testing.assert_allclose(opaque_red, np.broadcast_to([1.0, 0.0, 0.0], opaque_red.shape),
                                   rtol=0, atol=1e-6)

    y, x = np.mgrid[0:5, 0:7]
    opaque = np.empty((5, 7, 4), dtype=np.float32)
    opaque[..., 0] = x / 6.0
    opaque[..., 1] = y / 4.0
    opaque[..., 2] = (x + y) / 12.0
    opaque[..., 3] = 1.0
    resized = eval_processor("resize", {"input": image_value(opaque)},
                             {"width": width, "height": height, "filter": filter_name})["output"]
    reference = _alpha_safe_resize_reference(opaque, width, height, order)
    np.testing.assert_allclose(resized, reference, rtol=1e-4, atol=1e-5)


def test_reformat_stretch_fit_fill_canvas_and_letterbox():
    yy, xx = np.mgrid[0:4, 0:8]
    checker = np.ones((4, 8, 4), dtype=np.float32)
    light = ((yy + xx) % 2) == 0
    checker[..., 0] = np.where(light, 1.0, 0.1)
    checker[..., 1] = np.where(light, 0.2, 0.8)
    checker[..., 2] = np.where(light, 0.0, 0.5)

    stretch = eval_processor("reformat", {"input": image_value(checker)},
                             {"width": 10, "height": 10, "fit": "Stretch"})["output"]
    assert stretch.shape == (10, 10, 4) and stretch.dtype == np.float32
    assert (stretch[..., 3] > 0).all()
    np.testing.assert_allclose(stretch, _alpha_safe_resize_reference(checker, 10, 10, 1),
                               rtol=1e-4, atol=1e-5)

    fitted = eval_processor("reformat", {"input": image_value(checker)},
                            {"width": 10, "height": 10, "fit": "Fit"})["output"]
    assert fitted.shape == (10, 10, 4) and fitted.dtype == np.float32
    scaled_fit = _alpha_safe_resize_reference(checker, 10, 5, 1)
    np.testing.assert_array_equal(fitted[:2], 0.0)                       # top letterbox transparent
    np.testing.assert_array_equal(fitted[7:], 0.0)                       # bottom letterbox transparent
    np.testing.assert_allclose(fitted[2:7], scaled_fit, rtol=1e-4, atol=1e-5)
    assert (fitted[2:7, :, 3] > 0).all()                                 # content spans the full width

    filled = eval_processor("reformat", {"input": image_value(checker)},
                            {"width": 10, "height": 10, "fit": "Fill"})["output"]
    assert filled.shape == (10, 10, 4) and filled.dtype == np.float32
    assert (filled[..., 3] > 0).all()                                    # opaque source fills the canvas
    scaled_fill = _alpha_safe_resize_reference(checker, 20, 10, 1)
    np.testing.assert_allclose(filled, scaled_fill[:, 5:15], rtol=1e-4, atol=1e-5)

    fringe = _fringe_source(4, 8)
    for fit_mode in ("Stretch", "Fit", "Fill"):
        out = eval_processor("reformat", {"input": image_value(fringe)},
                             {"width": 10, "height": 10, "fit": fit_mode})["output"]
        assert out.shape == (10, 10, 4) and np.isfinite(out).all()
        visible = out[..., 3] > 1e-4
        if visible.any():
            assert out[..., 1][visible].max() <= 1e-4                    # no hidden-green fringe
        np.testing.assert_array_equal(out[..., :3][out[..., 3] <= 1e-8], 0.0)


def test_rotate90_all_turns_swap_dimensions_losslessly():
    source = _unique_source(3, 5)
    for turn, quarter_turns in (("0°", 0), ("90°", 1), ("180°", 2), ("270°", 3)):
        out = eval_processor("rotate90", {"input": image_value(source)}, {"turns": turn})["output"]
        expected = np.rot90(source, quarter_turns)
        assert out.shape == expected.shape
        assert out.shape == ((5, 3, 4) if quarter_turns % 2 else (3, 5, 4))
        assert out.dtype == np.float32 and out.flags["C_CONTIGUOUS"]
        np.testing.assert_array_equal(out, expected)


def test_tile_and_mirror_dims_and_exact_replication():
    source = _unique_source(3, 4)
    source[1, 2] = (0.0, 1.0, 0.0, 0.0)                                  # hidden green under alpha 0
    plain = eval_processor("tile", {"input": image_value(source)},
                           {"x": 2, "y": 3, "mirror": False})["output"]
    expected_plain = np.tile(source, (3, 2, 1))
    assert plain.shape == (9, 8, 4) and plain.dtype == np.float32
    np.testing.assert_array_equal(plain, expected_plain)

    mirrored = eval_processor("tile", {"input": image_value(source)},
                              {"x": 2, "y": 2, "mirror": True})["output"]
    base = np.concatenate([
        np.concatenate([source, np.flip(source, axis=1)], axis=1),
        np.flip(np.concatenate([source, np.flip(source, axis=1)], axis=1), axis=0),
    ], axis=0)
    assert base.shape == (6, 8, 4)
    expected_mirrored = np.tile(base, (2, 2, 1))
    assert mirrored.shape == (12, 16, 4) and mirrored.dtype == np.float32
    np.testing.assert_array_equal(mirrored, expected_mirrored)
    assert ((mirrored[..., 3] == 0.0) & (mirrored[..., 1] == 1.0)).any()  # hidden RGB replicates losslessly

    x_spec = next(spec for spec in NODE_KINDS["tile"].params if spec.name == "x")
    y_spec = next(spec for spec in NODE_KINDS["tile"].params if spec.name == "y")
    assert x_spec.clamp(0) == 1 and y_spec.clamp(0) == 1
    assert default_params("tile") == {"x": 2, "y": 2, "mirror": False}


def test_border_extend_modes_and_dimensions():
    source = _unique_source(2, 3)
    params = {"left": 2, "right": 3, "top": 1, "bottom": 2}
    padding = ((1, 2), (2, 3), (0, 0))
    for mode, pad_mode in (("Edge", "edge"), ("Wrap", "wrap"), ("Transparent", "constant")):
        out = eval_processor("border_extend", {"input": image_value(source)}, {**params, "mode": mode})["output"]
        assert out.shape == (5, 8, 4) and out.dtype == np.float32
        if pad_mode == "constant":
            expected = np.pad(source, padding, mode=pad_mode, constant_values=0.0)
        else:
            expected = np.pad(source, padding, mode=pad_mode)
        np.testing.assert_array_equal(out, expected)
        if mode == "Transparent":
            np.testing.assert_array_equal(out[1:3, 2:5], source)        # interior equal to source
            border = np.ones((5, 8), dtype=bool)
            border[1:3, 2:5] = False
            np.testing.assert_array_equal(out[border], 0.0)              # border alpha 0 RGB 0

    fringe = np.zeros((2, 3, 4), dtype=np.float32)
    fringe[:, 0] = (1.0, 0.0, 0.0, 1.0)
    fringe[:, 1] = (0.0, 1.0, 0.0, 0.0)                                  # hidden green
    fringe[:, 2] = (0.0, 0.0, 1.0, 1.0)
    for mode in ("Edge", "Wrap", "Transparent"):
        out = eval_processor("border_extend", {"input": image_value(fringe)}, {**params, "mode": mode})["output"]
        visible = out[..., 3] > 1e-4
        assert visible.any() and out[..., 1][visible].max() <= 1e-4      # hidden green never becomes opaque


@pytest.mark.parametrize("kind, params, vector", [
    ("corner_pin", {"x0": 0.1, "y0": 0.05, "x1": 0.95, "y1": 0.0, "x2": 1.0, "y2": 0.9,
                    "x3": 0.0, "y3": 1.0}, None),
    ("mirror", {"axis": "Horizontal"}, None),
    ("offset_wrap", {"x": 1, "y": 0, "wrap": False}, None),
    ("shear", {"x": 0.2, "y": 0.1}, None),
    ("transform", {"translate_x": 0.5, "rotate": 15.0, "scale": 1.3, "filter": "Bilinear"}, None),
    ("polar", {}, None),
    ("kaleidoscope", {"segments": 6, "angle": 12.0}, None),
    ("twirl", {"amount": 2.0, "radius": 0.5}, None),
    ("ripple", {"amplitude": 20.0, "wavelength": 80.0}, None),
    ("displace", {"amount": 1.0}, "right"),
    ("stmap", {}, "identity"),
    ("lens_distortion", {"k1": 0.2, "k2": 0.05}, None),
], ids=["corner-pin", "mirror", "offset", "shear", "transform", "polar", "kaleidoscope", "twirl", "ripple",
        "displace", "stmap", "lens"])
def test_preserve_dimension_geometry_contracts(kind, params, vector):
    source = _fringe_source(8, 8)
    if vector == "right":
        field = np.zeros((8, 8, 2), dtype=np.float32)
        field[..., 0] = 1.0
        inputs = {"input": image_value(source), "vector": vector_value(field)}
    elif vector == "identity":
        y, x = np.mgrid[0:8, 0:8]
        field = np.zeros((8, 8, 2), dtype=np.float32)
        field[..., 0] = x / 7.0
        field[..., 1] = y / 7.0
        inputs = {"input": image_value(source), "vector": vector_value(field)}
    else:
        inputs = {"input": image_value(source)}
    out = eval_processor(kind, inputs, params, EvalContext(8, 8))["output"]
    assert out.shape == source.shape and out.dtype == np.float32
    assert np.isfinite(out).all()
    visible = out[..., 3] > 1e-4
    if visible.any():
        assert out[..., 1][visible].max() <= 1e-3


def test_preserve_dimension_geometry_contracts_identity():
    rng = np.random.default_rng(11)
    opaque = rng.random((8, 8, 4), dtype=np.float32)
    opaque[..., 3] = 1.0
    y, x = np.mgrid[0:8, 0:8]
    uv = np.zeros((8, 8, 2), dtype=np.float32)
    uv[..., 0] = x / 7.0
    uv[..., 1] = y / 7.0
    zero = np.zeros((8, 8, 2), dtype=np.float32)
    identity_cases = [
        ("corner_pin", {}, None),
        ("offset_wrap", {"x": 0, "y": 0, "wrap": True}, None),
        ("offset_wrap", {"x": 0, "y": 0, "wrap": False}, None),
        ("shear", {"x": 0.0, "y": 0.0}, None),
        ("transform", {"translate_x": 0.0, "translate_y": 0.0, "rotate": 0.0, "scale": 1.0,
                       "center_x": 0.5, "center_y": 0.5, "filter": "Bilinear"}, None),
        ("twirl", {"amount": 0.0, "radius": 0.5}, None),
        ("ripple", {"amplitude": 0.0, "wavelength": 100.0, "phase": 0.0}, None),
        ("displace", {"amount": 0.0}, zero),
        ("stmap", {}, uv),
        ("lens_distortion", {"k1": 0.0, "k2": 0.0}, None),
    ]
    for kind, params, vector in identity_cases:
        inputs = {"input": image_value(opaque)}
        if vector is not None:
            inputs["vector"] = vector_value(vector)
        out = eval_processor(kind, inputs, params, EvalContext(8, 8))["output"]
        assert out.shape == opaque.shape and out.dtype == np.float32
        np.testing.assert_allclose(out, opaque, rtol=0, atol=1e-6, err_msg=kind)

    flipped = eval_processor("mirror", {"input": image_value(opaque)}, {"axis": "Horizontal"})["output"]
    np.testing.assert_array_equal(flipped, np.flip(opaque, axis=1))
    rolled = eval_processor("offset_wrap", {"input": image_value(opaque)}, {"x": 1, "y": 0, "wrap": True})["output"]
    np.testing.assert_array_equal(rolled, np.roll(opaque, 1, axis=1))
    pixelated = eval_processor("pixelate", {"input": image_value(opaque)}, {"size": 4})["output"]
    assert pixelated.shape == opaque.shape and pixelated.dtype == np.float32


@pytest.mark.parametrize("kind, params, needle", [
    ("resize", {"width": 0, "height": 4}, "width"),
    ("resize", {"width": 4, "height": -1}, "height"),
    ("resize", {"width": MAX_IMAGE_DIMENSION + 1, "height": 4}, "width"),
    ("reformat", {"width": 100000, "height": 10}, "width"),
    ("reformat", {"width": 10, "height": 0}, "height"),
    ("border_extend", {"left": -1, "right": 2, "top": 0, "bottom": 0, "mode": "Edge"}, "border"),
    ("border_extend", {"left": MAX_IMAGE_DIMENSION, "right": 0, "top": 0, "bottom": 0, "mode": "Edge"},
     "border"),
    ("tile", {"x": 0, "y": 2, "mirror": False}, "tile"),
    ("tile", {"x": 2, "y": 0, "mirror": False}, "tile"),
])
def test_explicit_geometry_rejects_invalid_dimensions_before_allocating(kind, params, needle):
    source = _unique_source(4, 4)
    with pytest.raises(ValueError) as error:
        eval_processor(kind, {"input": image_value(source)}, params)
    assert needle in str(error.value).lower()


def test_explicit_geometry_graph_pipeline_through_evaluate():
    source = _unique_source(8, 12)
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    crop = graph.add_node("crop", 100, 100, {"x": 0.25, "y": 0.25, "width": 0.5, "height": 0.5})
    resize = graph.add_node("resize", 220, 100, {"width": 10, "height": 5, "filter": "Bilinear"})
    rotate = graph.add_node("rotate90", 340, 100, {"turns": "90°"})
    viewer = graph.viewer_node()
    graph.connect(input_node.id, crop.id, "output", "input")
    graph.connect(crop.id, resize.id, "output", "input")
    graph.connect(resize.id, rotate.id, "output", "input")
    graph.connect(rotate.id, viewer.id, "output", "input")

    images = evaluate_all(graph, source)
    assert set(images) == {viewer.id}
    output = images[viewer.id]
    assert output is not None and output.shape == (10, 5, 4) and output.dtype == np.float32

    expected_crop = eval_processor("crop", {"input": image_value(source)},
                                   {"x": 0.25, "y": 0.25, "width": 0.5, "height": 0.5})["output"]
    expected_resize = eval_processor("resize", {"input": image_value(expected_crop)},
                                     {"width": 10, "height": 5, "filter": "Bilinear"})["output"]
    expected_rotate = eval_processor("rotate90", {"input": image_value(expected_resize)},
                                     {"turns": "90°"})["output"]
    np.testing.assert_allclose(output, expected_rotate, rtol=1e-4, atol=1e-5)

    evaluator = GraphEvaluator(graph, source)
    for node, expected_shape in ((crop, (4, 6, 4)), (resize, (5, 10, 4)), (rotate, (10, 5, 4))):
        assert evaluator.node_outputs(node.id)["output"].array.shape == expected_shape


# --- WP3-4: generators and source / constant nodes use only the reference domain --------------------------------
def test_every_generator_uses_context_dimensions():
    height, width = 7, 11
    context = EvalContext(width, height)
    source = _unique_source(height, width)

    for kind in sorted(GENERATOR_KINDS):
        unrelated = {"input": mask_value(np.ones((2, 3), dtype=np.float32))}
        assert resolve_domain(kind, unrelated, context) == (height, width)

        if kind == "input":
            graph = CompositorGraph.default()
            input_node = graph.input_node()
            viewer = graph.viewer_node()
            evaluator = GraphEvaluator(graph, source)
            assert evaluator.node_outputs(input_node.id)["output"].array.shape == (height, width, 4)
            assert evaluator.viewer_image(viewer.id).shape == (height, width, 4)
            continue

        outputs = process_node(kind, {}, default_params(kind), context)
        assert outputs, kind
        for socket, value in outputs.items():
            assert value.array.dtype == np.float32, (kind, socket)
            if value.type is SocketType.IMAGE:
                assert value.array.shape == (height, width, 4), (kind, socket)
            elif value.type in (SocketType.MASK, SocketType.SCALAR):
                assert value.array.shape == (height, width), (kind, socket)
            else:
                pytest.fail(f"{kind}.{socket} has unexpected type {value.type}")

    # The shape-only pin also covers the secondary outputs called out by the contract.
    assert process_node("shape", {}, default_params("shape"), context)["matte"].array.shape == (height, width)
    for kind in ("noise", "voronoi", "wave"):
        assert process_node(kind, {}, default_params(kind), context)["value"].array.shape == (height, width)


def test_generators_ignore_resized_upstream_graph_domain():
    source = _unique_source(6, 8)
    context = EvalContext(8, 6)
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    viewer_a = graph.viewer_node()
    resize = graph.add_node("resize", 180, 0, {"width": 16, "height": 12, "filter": "Bilinear"})
    graph.connect(input_node.id, resize.id, "output", "input")
    graph.connect(resize.id, viewer_a.id, "output", "input")

    params_by_kind = {
        "color": {"color": "#336699", "alpha": 0.75},
        "gradient": {"type": "Linear", "angle": 35.0},
        "checker": {"size": 3},
        "noise": {"type": "Fractal", "scale": 17.0, "detail": 2.0, "seed": 9},
        "shape": {"shape": "Ellipse", "width": 0.5, "height": 0.7},
        "time": {"frame": 4},
        "value": {"value": 0.375},
    }
    cases = {}
    for index, kind in enumerate(params_by_kind):
        node = graph.add_node(kind, 220, 100 + 70 * index, params_by_kind[kind])
        viewer = graph.add_node("viewer", 440, 100 + 70 * index)
        graph.connect(node.id, viewer.id)
        cases[kind] = (node, viewer)

    images = evaluate_all(graph, source)
    assert images[viewer_a.id].shape == (12, 16, 4)

    evaluator = GraphEvaluator(graph, source)
    for kind, (node, viewer) in cases.items():
        standalone = process_node(kind, {}, node.params, context)["output"]
        evaluator_output = evaluator.node_outputs(node.id)["output"]
        assert evaluator_output.type is standalone.type
        assert evaluator_output.array.dtype == np.float32
        expected_direct = (6, 8) if standalone.type is SocketType.SCALAR else (6, 8, 4)
        assert evaluator_output.array.shape == expected_direct, kind
        np.testing.assert_array_equal(evaluator_output.array, standalone.array)

        viewer_image = images[viewer.id]
        assert viewer_image is not None and viewer_image.shape == (6, 8, 4), kind
        np.testing.assert_array_equal(viewer_image, to_image(standalone, context))


def test_generator_pattern_values_use_context_grid_not_resized():
    source = _unique_source(5, 9)
    context = EvalContext(9, 5)                                         # W=9, H=5
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    viewer = graph.viewer_node()
    resize = graph.add_node("resize", 120, 0, {"width": 20, "height": 20, "filter": "Bilinear"})
    graph.connect(input_node.id, resize.id, "output", "input")
    graph.connect(resize.id, viewer.id, "output", "input")

    patterns = {
        "gradient": {"type": "Linear", "angle": 0.0, "color1": "#000000", "color2": "#ffffff"},
        "checker": {"size": 2, "color1": "#202020", "color2": "#d0d0d0"},
        "grid": {"size": 4, "thickness": 1, "color1": "#101010", "color2": "#e0e0e0"},
    }
    cases = {}
    for index, (kind, overrides) in enumerate(patterns.items()):
        node = graph.add_node(kind, 220, 100 + 80 * index, overrides)
        pattern_viewer = graph.add_node("viewer", 440, 100 + 80 * index)
        graph.connect(node.id, pattern_viewer.id)
        cases[kind] = (node, pattern_viewer)

    images = evaluate_all(graph, source)
    assert images[viewer.id].shape == (20, 20, 4)

    standalone = {}
    for kind, (node, pattern_viewer) in cases.items():
        expected = process_node(kind, {}, node.params, context)["output"].array
        standalone[kind] = expected
        assert expected.shape == (5, 9, 4) and expected.dtype == np.float32
        assert images[pattern_viewer.id].shape == (5, 9, 4)
        np.testing.assert_array_equal(images[pattern_viewer.id], expected)

    # Linear angle 0 runs along the context x grid: rows identical, nine columns spanning 0..1.
    gradient = standalone["gradient"]
    np.testing.assert_array_equal(gradient[0], gradient[-1])
    np.testing.assert_allclose(gradient[2, :, 0], np.linspace(0.0, 1.0, 9, dtype=np.float32),
                               rtol=0, atol=1e-6)

    # Checker cell size 2 is counted in context pixels, not in a 20-pixel downstream raster.
    checker = standalone["checker"]
    py, px = np.mgrid[0:5, 0:9]
    parity = ((px // 2) + (py // 2)) % 2
    tone_a, tone_b = checker[0, 0, :3], checker[0, 2, :3]
    np.testing.assert_array_equal(checker[..., :3], np.where(parity[..., None] == 0, tone_a, tone_b))

    # Grid lines fall on context coordinates (0, 4, 8 in x; 0, 4 in y).
    grid = standalone["grid"]
    lines = ((px % 4) < 1) | ((py % 4) < 1)
    np.testing.assert_array_equal(grid[..., :3],
                                  np.where(lines[..., None], grid[0, 0, :3], grid[1, 1, :3]))


def test_read_image_resamples_to_context_domain_and_caches(tmp_path, monkeypatch):
    # 3x5 PNG: opaque red left side, transparent hidden green right side (8-bit straight RGBA).
    pixels8 = np.zeros((3, 5, 4), dtype=np.uint8)
    pixels8[:, :2] = (255, 0, 0, 255)
    pixels8[:, 2:] = (0, 255, 0, 0)
    path = tmp_path / "fringe.png"
    Image.fromarray(pixels8, "RGBA").save(path)

    base_loaded = compositor_images.load_image(path)
    calls = []

    def counting_load(requested):
        calls.append(requested)
        return base_loaded

    monkeypatch.setattr(compositor_images, "load_image", counting_load)

    context = EvalContext(10, 6)
    output = eval_processor("read_image", {}, {"path": str(path)}, context)["output"]
    assert output.shape == (6, 10, 4) and output.dtype == np.float32
    expected = _alpha_safe_resize_reference(base_loaded.pixels, 10, 6, 1)
    np.testing.assert_allclose(output, expected, rtol=1e-4, atol=1e-5)
    assert float(output[..., 1].max()) <= 1e-5                # hidden green never bleeds into visible pixels

    assert len(calls) == 1
    cache = context.image_cache()
    assert set(cache) == {str(path.resolve())}
    np.testing.assert_array_equal(cache[str(path.resolve())], base_loaded.pixels)

    # The same context hits the cached raw source and returns the same result.
    again = eval_processor("read_image", {}, {"path": str(path)}, context)["output"]
    assert len(calls) == 1
    np.testing.assert_array_equal(again, output)

    # A different context sharing the cache resamples the raw source again, never a stale 6x10 raster.
    context_small = EvalContext(8, 4)
    context_small.images = cache
    smaller = eval_processor("read_image", {}, {"path": str(path)}, context_small)["output"]
    assert len(calls) == 1
    assert smaller.shape == (4, 8, 4) and smaller.dtype == np.float32
    np.testing.assert_allclose(smaller, _alpha_safe_resize_reference(base_loaded.pixels, 8, 4, 1),
                               rtol=1e-4, atol=1e-5)

    restored = eval_processor("read_image", {}, {"path": str(path)}, context)["output"]
    assert len(calls) == 1
    np.testing.assert_array_equal(restored, output)


def test_masks_and_scalar_constants_context_shapes():
    context = EvalContext(11, 7)
    for kind in ("constant_mask", "noise_mask", "rectangle_mask", "ellipse_mask", "time", "value"):
        output = eval_processor(kind, {}, default_params(kind), context)["output"]
        assert output.shape == (7, 11), kind
        assert output.ndim == 2 and output.dtype == np.float32
        assert np.isfinite(output).all(), kind

    assert np.all(eval_processor("time", {}, {"frame": 5}, context)["output"] == 5.0)
    assert np.all(eval_processor("value", {}, {"value": 0.25}, context)["output"] == pytest.approx(0.25))
    assert np.all(eval_processor("constant_mask", {}, {"value": 0.4}, context)["output"] == pytest.approx(0.4))

    # Shape generators follow the reference dimensions, not a 20x20 upstream resize elsewhere in the graph.
    for kind in ("rectangle_mask", "ellipse_mask"):
        params = {"width": 0.6, "height": 0.6, "center_x": 0.5, "center_y": 0.5, "feather": 0}
        narrow = eval_processor(kind, {}, params, EvalContext(11, 7))["output"]
        large = eval_processor(kind, {}, params, EvalContext(20, 20))["output"]
        assert narrow.shape == (7, 11) and large.shape == (20, 20)
        assert narrow[0, 0] == pytest.approx(0.0) and narrow[3, 5] == pytest.approx(1.0)
        assert large[0, 0] == pytest.approx(0.0) and large[10, 10] == pytest.approx(1.0)

        graph = CompositorGraph.default()
        input_node = graph.input_node()
        viewer = graph.viewer_node()
        resize = graph.add_node("resize", 120, 0, {"width": 20, "height": 20, "filter": "Bilinear"})
        mask = graph.add_node(kind, 220, 140, params)
        mask_viewer = graph.add_node("viewer", 420, 140)
        graph.connect(input_node.id, resize.id, "output", "input")
        graph.connect(resize.id, viewer.id, "output", "input")
        graph.connect(mask.id, mask_viewer.id)
        images = evaluate_all(graph, _unique_source(7, 11))
        assert images[viewer.id].shape == (20, 20, 4)
        assert images[mask_viewer.id].shape == (7, 11, 4)
        evaluator = GraphEvaluator(graph, _unique_source(7, 11))
        np.testing.assert_array_equal(evaluator.node_outputs(mask.id)["output"].array, narrow)


def test_noise_determinism_unaffected_by_reference_resolution():
    params = {"type": "Fractal", "scale": 12.0, "detail": 2.0, "seed": 7, "contrast": 1.0}
    context = EvalContext(8, 8)
    first = eval_processor("noise", {}, params, context)
    second = eval_processor("noise", {}, params, context)
    assert first["output"].shape == (8, 8, 4) and first["value"].shape == (8, 8)
    np.testing.assert_array_equal(first["output"], second["output"])
    np.testing.assert_array_equal(first["value"], second["value"])
    assert np.isfinite(first["output"]).all() and np.isfinite(first["value"]).all()

    other_seed = eval_processor("noise", {}, {**params, "seed": 8}, context)
    assert not np.array_equal(other_seed["output"], first["output"])
    assert not np.array_equal(other_seed["value"], first["value"])

    large_context = EvalContext(16, 16)
    large = eval_processor("noise", {}, params, large_context)
    large_again = eval_processor("noise", {}, params, large_context)
    assert large["output"].shape == (16, 16, 4) and large["value"].shape == (16, 16)
    assert np.isfinite(large["output"]).all() and np.isfinite(large["value"]).all()
    np.testing.assert_array_equal(large["output"], large_again["output"])
    np.testing.assert_array_equal(large["value"], large_again["value"])

    mask_params = {"scale": 12.0, "detail": 2.0, "seed": 7}
    mask_a = eval_processor("noise_mask", {}, mask_params, context)["output"]
    mask_b = eval_processor("noise_mask", {}, mask_params, context)["output"]
    assert mask_a.shape == (8, 8) and mask_a.dtype == np.float32
    np.testing.assert_array_equal(mask_a, mask_b)


# --- WP3-5: combine policies and auxiliary-input resampling ------------------------------------------------------
def _solid_rgba(rgb, alpha, shape):
    image = np.empty((shape[0], shape[1], 4), dtype=np.float32)
    image[..., :3] = rgb
    image[..., 3] = alpha
    return image


def _solid_plane(value, shape):
    return np.full((shape[0], shape[1]), value, dtype=np.float32)


def _combine_value(socket_type, shape, index):
    """A deterministic typed value for one combine test socket."""
    height, width = shape
    if socket_type is SocketType.IMAGE:
        colours = ((0.8, 0.2, 0.1), (0.1, 0.7, 0.3), (0.2, 0.3, 0.9), (0.7, 0.6, 0.2))
        rgb = colours[index % len(colours)]
        return image_value(_solid_rgba(rgb, 0.5 + 0.1 * (index % 4), shape))
    if socket_type is SocketType.MASK:
        return mask_value(_solid_plane(0.2 + 0.1 * (index % 5), shape))
    if socket_type is SocketType.SCALAR:
        return scalar_value(_solid_plane(0.15 + 0.1 * (index % 5), shape))
    if socket_type is SocketType.DEPTH:
        return depth_value(_solid_plane(1.0 + index, shape))
    if socket_type is SocketType.VECTOR:
        vector = np.empty((height, width, 2), dtype=np.float32)
        vector[..., 0] = 0.25
        vector[..., 1] = 0.5
        return vector_value(vector)
    if socket_type is SocketType.COLOR:
        return colour_value(np.array([0.4, 0.5, 0.6, 1.0], dtype=np.float32))
    raise AssertionError(f"unexpected combine socket type {socket_type}")


def _combine_inputs(kind: str, domain_shape=(5, 7), aux_shape=(3, 4)):
    spec = NODE_KINDS[kind]
    declared = domain_policy(kind).domain_input
    inputs = {}
    for index, socket in enumerate(spec.inputs):
        shape = domain_shape if socket.key == declared else aux_shape
        if kind in ("switch", "switch_data"):
            shape = domain_shape if socket.key == "input1" else aux_shape
        inputs[socket.key] = _combine_value(socket.type, shape, index)
    return inputs


def test_every_combine_kind_outputs_declared_domain_shape():
    """Every combine kind keeps its declared domain shape P even with auxiliaries at A and context C."""
    domain_shape = (5, 7)
    context_shape = (9, 11)
    for kind in sorted(COMBINE_KINDS):
        context = EvalContext(context_shape[1], context_shape[0])   # EvalContext(width, height)
        inputs = _combine_inputs(kind, domain_shape=domain_shape, aux_shape=(3, 4))
        outputs = process_node(kind, inputs, default_params(kind), context)
        assert outputs, kind

        declaration = domain_policy(kind)
        for socket, value in outputs.items():
            array = value.array
            assert array.dtype == np.float32, (kind, socket)
            if value.type is SocketType.IMAGE:
                assert array.shape == (domain_shape[0], domain_shape[1], 4), (kind, socket, array.shape)
            elif value.type in (SocketType.MASK, SocketType.SCALAR, SocketType.DEPTH):
                assert array.shape == domain_shape, (kind, socket, array.shape)
            else:
                raise AssertionError(f"{kind}.{socket} has unexpected output type {value.type}")

        if declaration.fit_aux_inputs:
            assert not context.diagnostics, (kind, context.diagnostics)
        elif kind in ("math", "scalar_mix", "compare"):
            # Mismatched spatial auxiliaries are rejected with a diagnostic, never silently resampled.
            assert context.diagnostics, kind
            assert any("scalar utilities" in message for message in context.diagnostics)
        else:  # switch / switch_data select only the clamped branch (input1 here) and pull no aux
            assert not context.diagnostics, kind


def test_combine_socket_wins_for_key_families():
    p_shape, a_shape = (5, 7), (3, 4)
    context = EvalContext(11, 9)

    red = _solid_rgba((1.0, 0.0, 0.0), 0.5, a_shape)
    blue = _solid_rgba((0.0, 0.0, 1.0), 1.0, p_shape)
    expected_fg = _alpha_safe_resize_reference(red, p_shape[1], p_shape[0], 1)
    expected_mix = eval_processor("mix", {"fg": image_value(expected_fg), "bg": image_value(blue)},
                                  {"factor": 1.0}, context)["output"]
    mixed = eval_processor("mix", {"fg": image_value(red), "bg": image_value(blue)},
                           {"factor": 1.0}, context)["output"]
    assert mixed.shape == (5, 7, 4) and mixed.dtype == np.float32
    np.testing.assert_allclose(mixed, expected_mix, rtol=1e-5, atol=1e-5)
    np.testing.assert_allclose(mixed[..., 2], 0.5, rtol=0, atol=1e-5)      # blue bg shows through at 0.5
    np.testing.assert_allclose(mixed[..., 0], 0.5, rtol=0, atol=1e-5)      # red coverage at fg alpha 0.5

    # Swapping shapes makes the declared background socket win: output follows the smaller bg.
    red_p = _solid_rgba((1.0, 0.0, 0.0), 0.0, p_shape)     # transparent fg leaves the bg visible
    blue_a = _solid_rgba((0.0, 0.0, 1.0), 1.0, a_shape)
    swapped = eval_processor("mix", {"fg": image_value(red_p), "bg": image_value(blue_a)},
                             {"factor": 1.0}, context)["output"]
    assert swapped.shape == (3, 4, 4)
    np.testing.assert_allclose(swapped, blue_a, rtol=1e-5, atol=1e-5)

    # The same socket-wins rule drives alpha_over and Porter-Duff.
    for kind, params in (("alpha_over", {"factor": 1.0}), ("porter_duff", {"mode": "Over"})):
        output = eval_processor(kind, {"fg": image_value(red), "bg": image_value(blue)}, params, context)["output"]
        assert output.shape == (5, 7, 4)
        np.testing.assert_allclose(output, expected_mix, rtol=1e-5, atol=1e-5)
        swapped_kind = eval_processor(kind, {"fg": image_value(red_p), "bg": image_value(blue_a)},
                                      params, context)["output"]
        assert swapped_kind.shape == (3, 4, 4)

    # texture_overlay: input (background equivalent) owns the domain; texture is resampled alpha-safely.
    texture = _solid_rgba((0.2, 0.3, 0.4), 0.8, a_shape)
    base = _solid_rgba((0.5, 0.4, 0.3), 1.0, p_shape)
    reference_texture = _alpha_safe_resize_reference(texture, p_shape[1], p_shape[0], 1)
    expected_overlay = eval_processor("texture_overlay",
                                      {"input": image_value(base), "texture": image_value(reference_texture)},
                                      {"mode": "Overlay", "factor": 1.0}, context)["output"]
    overlay = eval_processor("texture_overlay", {"input": image_value(base), "texture": image_value(texture)},
                             {"mode": "Overlay", "factor": 1.0}, context)["output"]
    assert overlay.shape == (5, 7, 4)
    np.testing.assert_allclose(overlay, expected_overlay, rtol=1e-5, atol=1e-5)

    # drop_shadow / stroke: input owns the domain; mask at A is aligned to P.
    mask_a = np.linspace(0.1, 0.9, a_shape[0] * a_shape[1], dtype=np.float32).reshape(a_shape)
    mask_p = _fit_shape(mask_a, p_shape[0], p_shape[1])
    for kind, params in (("drop_shadow", {"offset_x": 1.0, "offset_y": 1.0, "blur": 2.0, "opacity": 0.6}),
                         ("stroke", {"width": 1, "color": "#ff0000"})):
        output = eval_processor(kind, {"input": image_value(base), "mask": mask_value(mask_a)}, params, context)["output"]
        expected = eval_processor(kind, {"input": image_value(base), "mask": mask_value(mask_p)}, params, context)["output"]
        assert output.shape == (5, 7, 4)
        np.testing.assert_allclose(output, expected, rtol=1e-5, atol=1e-5)

    # mask_combine: a owns the domain; b is fitted bilinearly and stays 2-D.
    mask_a_dom = np.linspace(0.0, 1.0, p_shape[0] * p_shape[1], dtype=np.float32).reshape(p_shape)
    mask_b_aux = np.linspace(1.0, 0.0, a_shape[0] * a_shape[1], dtype=np.float32).reshape(a_shape)
    combined = eval_processor("mask_combine", {"a": mask_value(mask_a_dom), "b": mask_value(mask_b_aux)},
                              {"operation": "Union"}, context)["output"]
    assert combined.ndim == 2 and combined.shape == p_shape
    np.testing.assert_allclose(combined, np.maximum(mask_a_dom, _fit_shape(mask_b_aux, *p_shape)),
                               rtol=0, atol=1e-5)

    # combine_rgba: r owns the domain; g/b/a are fitted or broadcast to P.
    r_domain = np.linspace(0.0, 1.0, p_shape[0] * p_shape[1], dtype=np.float32).reshape(p_shape)
    g_aux = _solid_plane(0.25, a_shape)
    b_aux = _solid_plane(0.5, a_shape)
    a_aux = _solid_plane(0.75, a_shape)
    packed = eval_processor("combine_rgba", {"r": scalar_value(r_domain), "g": scalar_value(g_aux),
                                             "b": scalar_value(b_aux), "a": scalar_value(a_aux)}, {}, context)["output"]
    assert packed.shape == (5, 7, 4)
    np.testing.assert_allclose(packed[..., 0], r_domain, rtol=1e-5, atol=1e-5)
    np.testing.assert_allclose(packed[..., 1], 0.25, rtol=1e-5, atol=1e-5)
    np.testing.assert_allclose(packed[..., 2], 0.5, rtol=1e-5, atol=1e-5)
    np.testing.assert_allclose(packed[..., 3], 0.75, rtol=1e-5, atol=1e-5)

    g_ramp = np.linspace(0.0, 1.0, a_shape[0] * a_shape[1], dtype=np.float32).reshape(a_shape)
    packed_ramp = eval_processor("combine_rgb", {"r": scalar_value(r_domain), "g": scalar_value(g_ramp),
                                                 "b": scalar_value(0.5)}, {}, context)["output"]
    np.testing.assert_allclose(packed_ramp[..., 1], _fit_shape(g_ramp, *p_shape), rtol=0, atol=1e-5)


def test_combine_aux_resample_value_and_hidden_rgb_safety():
    for kind in ("mix", "alpha_over", "porter_duff"):
        assert domain_policy(kind).fit_aux_inputs is True

    fringe = _fringe_source(4, 6)                       # A = (4, 6)
    bg = _solid_rgba((0.0, 0.0, 1.0), 1.0, (8, 12))       # P = (8, 12)
    context = EvalContext(11, 9)
    reference_fg = _alpha_safe_resize_reference(fringe, 12, 8, 1)
    mask = np.linspace(0.2, 1.0, 12, dtype=np.float32).reshape(3, 4)
    reference_mask = _fit_shape(mask, 8, 12)

    cases = (
        ("mix", {"blend": "Over", "factor": 1.0}, {"fg": image_value(fringe), "bg": image_value(bg)}),
        ("alpha_over", {"factor": 1.0}, {"fg": image_value(fringe), "bg": image_value(bg)}),
        ("porter_duff", {"mode": "Over"}, {"fg": image_value(fringe), "bg": image_value(bg)}),
        ("mix", {"blend": "Over", "factor": 1.0},
         {"fg": image_value(fringe), "bg": image_value(bg), "mask": mask_value(mask)}),
    )
    for kind, params, inputs in cases:
        output = eval_processor(kind, inputs, params, context)["output"]
        expected_inputs = {"fg": image_value(reference_fg), "bg": image_value(bg)}
        if "mask" in inputs:
            expected_inputs["mask"] = mask_value(reference_mask)
        expected = eval_processor(kind, expected_inputs, params, context)["output"]
        assert output.shape == (8, 12, 4) and output.dtype == np.float32
        assert np.isfinite(output).all()
        np.testing.assert_allclose(output, expected, rtol=1e-4, atol=1e-4)
        np.testing.assert_allclose(output[..., 3], 1.0, rtol=0, atol=1e-5)   # opaque bg throughout
        assert float(output[..., 1].max()) <= 1e-4                          # hidden green never bleeds
        transparent = output[..., 3] <= 1e-8
        if transparent.any():
            np.testing.assert_array_equal(output[..., :3][transparent], 0.0)

    # fit_aux_inputs=False: a mismatched aux never alters the primary shape and is never resampled.
    selected = _solid_rgba((0.1, 0.2, 0.3), 1.0, (2, 3))
    other = _solid_rgba((0.9, 0.8, 0.7), 0.5, (5, 7))
    switched = eval_processor("switch", {"input1": image_value(selected), "input2": image_value(other)},
                              {"index": 2}, context)["output"]
    assert switched.shape == (5, 7, 4) and switched is not None
    np.testing.assert_array_equal(switched, other)
    assert not context.diagnostics

    value_p = np.ones((5, 7), dtype=np.float32)
    value_a = np.full((3, 4), 100.0, dtype=np.float32)
    math_context = EvalContext(11, 9)
    added = eval_processor("math", {"input": scalar_value(value_p), "b": scalar_value(value_a)},
                           {"operation": "Add", "value": 2.0}, math_context)["output"]
    assert added.shape == (5, 7)
    np.testing.assert_allclose(added, 3.0, rtol=0, atol=1e-6)               # b ignored; default 2 used
    assert math_context.diagnostics and "scalar utilities" in math_context.diagnostics[0]

    constant_context = EvalContext(11, 9)
    constant_math = eval_processor("math", {"input": scalar_value(value_p),
                                            "b": scalar_value(np.float32(2.0))},
                                   {"operation": "Add", "value": 1.0}, constant_context)["output"]
    assert constant_math.shape == (5, 7)
    np.testing.assert_allclose(constant_math, 3.0, rtol=0, atol=1e-6)
    assert not constant_context.diagnostics

    compare_context = EvalContext(11, 9)
    compared = eval_processor("compare", {"input": scalar_value(np.ones((5, 7), np.float32)),
                                          "b": scalar_value(np.full((3, 4), 99.0, np.float32))},
                              {"operator": "Greater"}, compare_context)["output"]
    assert compared.shape == (5, 7) and (compared == 1.0).all()             # b ignored -> compared to 0
    assert compare_context.diagnostics

    mix_context = EvalContext(11, 9)
    mixed_scalar = eval_processor("scalar_mix", {"input": scalar_value(np.zeros((5, 7), np.float32)),
                                                 "b": scalar_value(np.ones((3, 4), np.float32))},
                                  {"factor": 1.0}, mix_context)["output"]
    assert mixed_scalar.shape == (5, 7)
    np.testing.assert_allclose(mixed_scalar, 0.0, rtol=0, atol=1e-6)       # mismatched b rejected
    assert mix_context.diagnostics

    data_p = np.arange(35, dtype=np.float32).reshape(5, 7)
    data_a = np.arange(12, dtype=np.float32).reshape(3, 4) + 100.0
    selected_data = eval_processor("switch_data", {"input1": scalar_value(data_p), "input2": scalar_value(data_a)},
                                   {"index": 1}, context)["output"]
    assert selected_data.shape == (5, 7)
    np.testing.assert_array_equal(selected_data, data_p)


def test_combine_missing_domain_socket_falls_back_to_context_with_diagnostic():
    context = EvalContext(11, 9)                                         # context (9, 11)
    fg = _fringe_source(5, 7)
    outputs = eval_processor("mix", {"fg": image_value(fg)}, {"factor": 1.0}, context)
    assert outputs["output"].shape == (9, 11, 4)
    assert context.diagnostics and "bg" in context.diagnostics[0]
    assert "mix" in context.diagnostics[0]

    # combine_rgba missing its declared `r` domain socket also falls back to the context.
    channel_context = EvalContext(11, 9)
    packed = eval_processor("combine_rgba", {"g": scalar_value(np.ones((3, 4), np.float32))},
                            {}, channel_context)["output"]
    assert packed.shape == (9, 11, 4)
    assert channel_context.diagnostics and "r" in channel_context.diagnostics[0]

    # switch missing the selected socket never falls back to a wired branch.
    switch_context = EvalContext(11, 9)
    wired = _solid_rgba((1.0, 0.0, 0.0), 1.0, (2, 3))
    switched = eval_processor("switch", {"input1": image_value(wired)}, {"index": 2}, switch_context)["output"]
    assert switched.shape == (9, 11, 4)
    np.testing.assert_array_equal(switched, 0.0)
    assert switch_context.diagnostics and "input2" in switch_context.diagnostics[0]

    data_context = EvalContext(11, 9)
    switched_data = eval_processor("switch_data", {"input1": scalar_value(np.ones((2, 3), np.float32))},
                                   {"index": 3}, data_context)["output"]
    assert switched_data.shape == (9, 11)
    np.testing.assert_array_equal(switched_data, 0.0)
    assert data_context.diagnostics and "input3" in data_context.diagnostics[0]


def test_switch_output_follows_selected_socket_shape():
    context = EvalContext(11, 9)
    input1 = np.arange(2 * 3 * 4, dtype=np.float32).reshape(2, 3, 4) / 10.0
    input2 = np.arange(5 * 7 * 4, dtype=np.float32).reshape(5, 7, 4) / 100.0
    input4 = np.arange(4 * 6 * 4, dtype=np.float32).reshape(4, 6, 4) / 100.0
    inputs = {"input1": image_value(input1), "input2": image_value(input2), "input4": image_value(input4)}

    first = eval_processor("switch", inputs, {"index": 1}, context)["output"]
    assert first.shape == (2, 3, 4)
    np.testing.assert_array_equal(first, input1)
    second = eval_processor("switch", inputs, {"index": 2}, context)["output"]
    assert second.shape == (5, 7, 4)
    np.testing.assert_array_equal(second, input2)
    clamped_low = eval_processor("switch", inputs, {"index": 0}, context)["output"]
    assert clamped_low.shape == (2, 3, 4)
    np.testing.assert_array_equal(clamped_low, input1)
    clamped_high = eval_processor("switch", inputs, {"index": 99}, context)["output"]
    assert clamped_high.shape == (4, 6, 4)
    np.testing.assert_array_equal(clamped_high, input4)
    # The unwired input3 is never pulled or validated when input2 is selected.
    assert not context.diagnostics

    data1 = np.arange(2 * 3, dtype=np.float32).reshape(2, 3)
    data2 = np.arange(5 * 7, dtype=np.float32).reshape(5, 7)
    data4 = np.arange(4 * 6, dtype=np.float32).reshape(4, 6)
    data_inputs = {"input1": scalar_value(data1), "input2": scalar_value(data2), "input4": scalar_value(data4)}
    assert eval_processor("switch_data", data_inputs, {"index": 1}, context)["output"].shape == (2, 3)
    assert eval_processor("switch_data", data_inputs, {"index": 2}, context)["output"].shape == (5, 7)
    np.testing.assert_array_equal(eval_processor("switch_data", data_inputs, {"index": 0}, context)["output"],
                                  data1)
    np.testing.assert_array_equal(eval_processor("switch_data", data_inputs, {"index": 99}, context)["output"],
                                  data4)
    assert not context.diagnostics


def test_mask_combine_and_channel_combine_align_masks_2d():
    context = EvalContext(11, 9)
    p_shape, a_shape = (5, 7), (3, 4)
    mask_a = np.linspace(0.0, 1.0, p_shape[0] * p_shape[1], dtype=np.float32).reshape(p_shape)
    mask_b = np.linspace(0.2, 0.8, a_shape[0] * a_shape[1], dtype=np.float32).reshape(a_shape)
    fitted_b = _fit_shape(mask_b, *p_shape)

    for operation, expected in (
        ("Union", np.maximum(mask_a, fitted_b)),
        ("Intersect", np.minimum(mask_a, fitted_b)),
        ("Subtract", np.clip(mask_a - fitted_b, 0.0, 1.0)),
        ("Difference", np.abs(mask_a - fitted_b)),
    ):
        output = eval_processor("mask_combine", {"a": mask_value(mask_a), "b": mask_value(mask_b)},
                                {"operation": operation}, context)["output"]
        assert output.ndim == 2 and output.shape == p_shape and output.dtype == np.float32
        np.testing.assert_allclose(output, expected, rtol=0, atol=1e-5)

    r = np.linspace(0.0, 1.0, p_shape[0] * p_shape[1], dtype=np.float32).reshape(p_shape)
    g = np.linspace(1.0, 0.0, a_shape[0] * a_shape[1], dtype=np.float32).reshape(a_shape)
    b = _solid_plane(0.4, a_shape)
    a = _solid_plane(0.75, a_shape)
    packed = eval_processor("combine_rgba", {"r": scalar_value(r), "g": scalar_value(g),
                                             "b": scalar_value(b), "a": scalar_value(a)}, {}, context)["output"]
    assert packed.shape == (5, 7, 4)
    assert packed[..., 0].ndim == 2 and packed[..., 1].shape == p_shape
    np.testing.assert_allclose(packed[..., 0], r, rtol=0, atol=1e-5)
    np.testing.assert_allclose(packed[..., 1], _fit_shape(g, *p_shape), rtol=0, atol=1e-5)
    np.testing.assert_allclose(packed[..., 2], 0.4, rtol=0, atol=1e-5)
    np.testing.assert_allclose(packed[..., 3], 0.75, rtol=0, atol=1e-5)

    # separate_rgba -> combine_rgba round-trips exact channel data (safe alpha).
    source = _unique_source(4, 6)
    separated = eval_processor("separate_rgba", {"input": image_value(source)}, {}, context)
    rebuilt = eval_processor("combine_rgba", {key: scalar_value(separated[key]) for key in ("r", "g", "b", "a")},
                             {}, context)["output"]
    assert rebuilt.shape == source.shape
    np.testing.assert_allclose(rebuilt, source, rtol=1e-6, atol=1e-6)


def test_same_size_combine_values_unchanged_by_domain_refactor():
    context = EvalContext(6, 4)
    shape = (4, 6)
    source = _unique_source(*shape)

    # combine_rgba / combine_rgb keep the exact pointwise channel packing.
    r = np.linspace(0.0, 1.0, 24, dtype=np.float32).reshape(shape)
    g = np.linspace(0.2, 0.8, 24, dtype=np.float32).reshape(shape)
    b = np.full(shape, 0.3, dtype=np.float32)
    a = np.full(shape, 0.6, dtype=np.float32)
    packed = eval_processor("combine_rgba", {"r": scalar_value(r), "g": scalar_value(g),
                                             "b": scalar_value(b), "a": scalar_value(a)}, {}, context)["output"]
    np.testing.assert_allclose(packed, np.stack([r, g, b, a], axis=-1), rtol=1e-6, atol=1e-6)
    rgb = eval_processor("combine_rgb", {"r": scalar_value(r), "g": scalar_value(g), "b": scalar_value(b)},
                         {}, context)["output"]
    expected_rgb = np.stack([r, g, b, np.ones(shape, np.float32)], axis=-1)
    np.testing.assert_allclose(rgb, expected_rgb, rtol=1e-6, atol=1e-6)

    # mask_combine stays a 2-D maximum/minimum.
    other = np.linspace(1.0, 0.0, 24, dtype=np.float32).reshape(shape)
    union = eval_processor("mask_combine", {"a": mask_value(r), "b": mask_value(other)}, {}, context)["output"]
    np.testing.assert_allclose(union, np.maximum(r, other), rtol=0, atol=1e-6)
    assert union.ndim == 2

    # set_alpha / copy_alpha / copy_rgb remain pointwise.
    set_out = eval_processor("set_alpha", {"input": image_value(source), "mask": mask_value(a)}, {}, context)["output"]
    expected_set = source.copy()
    expected_set[..., 3] = a
    np.testing.assert_allclose(set_out, expected_set, rtol=1e-6, atol=1e-6)

    copied_alpha = eval_processor("copy_alpha", {"input": image_value(source), "source": image_value(a[..., None].repeat(4, axis=-1))}, {}, context)["output"]
    expected_alpha = source.copy()
    expected_alpha[..., 3] = a
    np.testing.assert_allclose(copied_alpha, expected_alpha, rtol=1e-6, atol=1e-6)

    donor = _solid_rgba((0.9, 0.1, 0.2), 0.4, shape)
    copied_rgb = eval_processor("copy_rgb", {"input": image_value(source), "source": image_value(donor)}, {}, context)["output"]
    expected_rgb_copy = source.copy()
    expected_rgb_copy[..., :3] = donor[..., :3]
    np.testing.assert_allclose(copied_rgb, expected_rgb_copy, rtol=1e-6, atol=1e-6)

    # difference uses the first input alpha and zeroes unsafe RGB.
    diff_b = _solid_rgba((0.2, 0.2, 0.2), 1.0, shape)
    diff = eval_processor("difference", {"a": image_value(source), "b": image_value(diff_b)}, {"gain": 1.5}, context)["output"]
    expected_diff = source.copy()
    expected_diff[..., :3] = np.abs(source[..., :3] - diff_b[..., :3]) * np.float32(1.5)
    np.testing.assert_allclose(diff, expected_diff, rtol=1e-5, atol=1e-6)

    # z_combine picks the nearer depth and emits the minimum depth plane.
    depth_a = np.full(shape, 1.0, dtype=np.float32)
    depth_b = np.full(shape, 2.0, dtype=np.float32)
    z_out = eval_processor("z_combine", {"image_a": image_value(source), "depth_a": depth_value(depth_a),
                                         "image_b": image_value(diff_b), "depth_b": depth_value(depth_b)},
                           {}, context)
    np.testing.assert_allclose(z_out["output"], source, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(z_out["depth"], depth_a, rtol=0, atol=1e-6)

    # dissolve interpolates in premultiplied space and safely unpremultiplies.
    dissolve_a = _solid_rgba((0.8, 0.2, 0.1), 0.5, shape)
    dissolve_b = _solid_rgba((0.1, 0.2, 0.8), 0.7, shape)
    factor = 0.25
    dissolved = eval_processor("dissolve", {"a": image_value(dissolve_a), "b": image_value(dissolve_b)},
                               {"factor": factor}, context)["output"]
    prem = premultiply(dissolve_a) * (1.0 - factor) + premultiply(dissolve_b) * factor
    np.testing.assert_allclose(dissolved, unpremultiply(prem), rtol=1e-5, atol=1e-6)

    # alpha_over same-size still follows the source-over reference (already covered by WP2, pinned here).
    fg = _solid_rgba((1.0, 0.0, 0.0), 0.5, shape)
    bg = _solid_rgba((0.0, 0.0, 1.0), 1.0, shape)
    over = eval_processor("alpha_over", {"fg": image_value(fg), "bg": image_value(bg)}, {"factor": 1.0}, context)["output"]
    expected_over = _solid_rgba((0.5, 0.0, 0.5), 1.0, shape)
    np.testing.assert_allclose(over, expected_over, rtol=1e-5, atol=1e-6)


# --- WP3-6: evaluator, viewers, facts and save honour actual output dimensions ---------------------------------
def _resize_graph(width: int, height: int, source_shape=(8, 12)):
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    viewer = graph.viewer_node()
    resize = graph.add_node("resize", 220, 100, {"width": width, "height": height, "filter": "Bilinear"})
    graph.connect(input_node.id, resize.id, "output", "input")
    graph.connect(resize.id, viewer.id, "output", "input")
    return graph, input_node, resize, viewer


def test_evaluate_and_evaluate_all_preserve_explicit_dimensions():
    source = _unique_source(8, 12)
    resize_graph, _input_node, resize, viewer = _resize_graph(16, 12)
    expected_resize = eval_processor("resize", {"input": image_value(source)},
                                     {"width": 16, "height": 12, "filter": "Bilinear"})["output"]

    resized = evaluate(resize_graph, source)
    assert resized is not None and resized.shape == (12, 16, 4) and resized.dtype == np.float32
    np.testing.assert_allclose(resized, expected_resize, rtol=1e-5, atol=1e-5)
    all_resized = evaluate_all(resize_graph, source)
    assert set(all_resized) == {viewer.id}
    assert all_resized[viewer.id].shape == (12, 16, 4)
    np.testing.assert_array_equal(all_resized[viewer.id], resized)
    evaluator = GraphEvaluator(resize_graph, source)
    assert evaluator.node_outputs(resize.id)["output"].array.shape == (12, 16, 4)
    assert evaluator.viewer_image(viewer.id).shape == (12, 16, 4)
    np.testing.assert_array_equal(evaluator.viewer_image(viewer.id), resized)

    crop_graph = CompositorGraph.default()
    input_node = crop_graph.input_node()
    crop_viewer = crop_graph.viewer_node()
    crop = crop_graph.add_node("crop", 220, 100, {"x": 0.5, "width": 0.5})
    crop_graph.connect(input_node.id, crop.id, "output", "input")
    crop_graph.connect(crop.id, crop_viewer.id, "output", "input")
    expected_crop = eval_processor("crop", {"input": image_value(source)}, {"x": 0.5, "width": 0.5})["output"]
    assert expected_crop.shape == (8, 6, 4)
    cropped = evaluate(crop_graph, source)
    assert cropped.shape == (8, 6, 4) and cropped.dtype == np.float32
    np.testing.assert_allclose(cropped, expected_crop, rtol=1e-5, atol=1e-5)
    all_cropped = evaluate_all(crop_graph, source)
    assert all_cropped[crop_viewer.id].shape == (8, 6, 4)
    np.testing.assert_array_equal(all_cropped[crop_viewer.id], cropped)
    crop_evaluator = GraphEvaluator(crop_graph, source)
    assert crop_evaluator.viewer_image(crop_viewer.id).shape == (8, 6, 4)

    # An unwired Output still returns None through every evaluation entry point.
    unwired = crop_graph.add_node("viewer", 520, 260)
    unwired_evaluator = GraphEvaluator(crop_graph, source)
    assert unwired_evaluator.viewer_image(unwired.id) is None
    assert evaluate_all(crop_graph, source)[unwired.id] is None


def test_multiple_viewers_may_have_different_dimensions():
    source = _unique_source(8, 12)
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    direct_viewer = graph.viewer_node()                      # wired straight to the input: (8, 12, 4)
    resize = graph.add_node("resize", 220, 100, {"width": 6, "height": 4, "filter": "Bilinear"})
    resized_viewer = graph.add_node("viewer", 520, 260)
    graph.connect(input_node.id, resize.id, "output", "input")
    graph.connect(resize.id, resized_viewer.id, "output", "input")

    images = evaluate_all(graph, source)
    assert set(images) == {direct_viewer.id, resized_viewer.id}
    assert images[direct_viewer.id].shape == (8, 12, 4)
    np.testing.assert_array_equal(images[direct_viewer.id], source)
    assert images[resized_viewer.id].shape == (4, 6, 4)
    expected_resize = eval_processor("resize", {"input": image_value(source)},
                                     {"width": 6, "height": 4, "filter": "Bilinear"})["output"]
    np.testing.assert_allclose(images[resized_viewer.id], expected_resize, rtol=1e-5, atol=1e-5)

    evaluator = GraphEvaluator(graph, source)
    assert evaluator.viewer_image(direct_viewer.id).shape == (8, 12, 4)
    assert evaluator.viewer_image(resized_viewer.id).shape == (4, 6, 4)
    np.testing.assert_array_equal(evaluator.viewer_image(direct_viewer.id), source)
    np.testing.assert_allclose(evaluator.viewer_image(resized_viewer.id), expected_resize, rtol=1e-5, atol=1e-5)

    # The recipe format stays unchanged: it counts viewers and never claims one source raster for all.
    text = recipe(graph, "/renders/source.png")
    assert text.startswith("Fractalchemy compositor recipe\n")
    assert "source: /renders/source.png" in text
    assert "viewers: 2" in text
    assert "Resize" in text and "width=6" in text and "height=4" in text
    assert "12 × 8" not in text and "12x8" not in text and "source dimension" not in text.lower()


def test_recipe_and_evaluate_all_keep_actual_shapes(monkeypatch):
    source = _unique_source(8, 12)
    graph, _input_node, _resize, viewer = _resize_graph(16, 6)
    images = evaluate_all(graph, source)
    assert images[viewer.id].shape == (6, 16, 4)

    # Recipe text contains node parameters only; it has no single source-dimension claim.
    text = recipe(graph)
    assert "source:" not in text
    assert "Resize" in text and "width=16" in text and "height=6" in text
    assert "8 × 12" not in text and "12 × 8" not in text

    # evaluate.py never coerces a viewer image back to the source context resolution.
    evaluate_source = Path(node_module.__file__).with_name("evaluate.py").read_text(encoding="utf-8")
    assert "to_image(value, self.context)" not in evaluate_source
    assert "to_image(" not in evaluate_source

    # A direct input -> viewer fetch must not call nodes.to_image with just (value, context).
    calls = []
    real_to_image = node_module.to_image

    def spy_to_image(*args, **kwargs):
        calls.append((args, kwargs))
        return real_to_image(*args, **kwargs)

    monkeypatch.setattr(node_module, "to_image", spy_to_image)
    direct_graph = CompositorGraph.default()
    direct_viewer = direct_graph.viewer_node()
    direct = GraphEvaluator(direct_graph, source).viewer_image(direct_viewer.id)
    assert direct.shape == (8, 12, 4)
    np.testing.assert_array_equal(direct, source)
    assert not calls


# --- WP3-7: structured diagnostics and the strict vs isolated shape-failure contract ---------------------------
ROOT = Path(__file__).resolve().parents[1]


def test_diagnostics_module_is_qt_free_single_model():
    code = ("import sys; import fractalchemy.compositor.diagnostics as d; "
            "assert 'PySide6' not in sys.modules; print(d.EvaluationDiagnostic.__name__)")
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "EvaluationDiagnostic"

    diagnostics_module = importlib.import_module("fractalchemy.compositor.diagnostics")
    evaluate_module = importlib.import_module("fractalchemy.compositor.evaluate")
    assert evaluate_module.EvaluationDiagnostic is diagnostics_module.EvaluationDiagnostic
    assert evaluate_module.EvaluationError is diagnostics_module.EvaluationError
    assert compositor.EvaluationDiagnostic is diagnostics_module.EvaluationDiagnostic
    assert compositor.EvaluationError is diagnostics_module.EvaluationError
    fields = [field.name for field in dataclasses.fields(diagnostics_module.EvaluationDiagnostic)]
    assert fields == ["severity", "node_id", "kind", "title", "message", "detail", "fatal"]
    assert diagnostics_module.EvaluationDiagnostic.__dataclass_params__.frozen
    diagnostic = EvaluationDiagnostic("warning", "", "domain", "Graph", "note")
    assert diagnostic.detail == "" and diagnostic.fatal is False
    with pytest.raises(Exception):
        diagnostic.message = "changed"

    # One definition: evaluate/nodes only import the shared model.
    for module in (evaluate_module, node_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "class EvaluationDiagnostic" not in source
        assert "class EvaluationError" not in source

    error = EvaluationError(EvaluationDiagnostic("error", "exposure-2", "processor", "Exposure", "failed", "boom",
                                                  True))
    assert error.diagnostic.node_id == "exposure-2"
    text = str(error)
    assert all(token in text for token in ("Exposure", "exposure-2", "failed", "boom"))


def test_strict_evaluate_raises_evaluation_error_for_processor_failure(monkeypatch):
    source = _unique_source(8, 12)
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    viewer = graph.viewer_node()
    exposure = graph.add_node("exposure", 220, 100, {"gain": 1.5})
    graph.connect(input_node.id, exposure.id, "output", "input")
    graph.connect(exposure.id, viewer.id, "output", "input")

    def boom(_inputs, _params, _context):
        raise RuntimeError("boom")

    monkeypatch.setitem(node_module._PROCESSORS, "exposure", boom)
    for call in (lambda: evaluate(graph, source), lambda: evaluate_all(graph, source)):
        with pytest.raises(EvaluationError) as caught:
            call()
        error = caught.value
        diagnostic = error.diagnostic
        assert isinstance(diagnostic, EvaluationDiagnostic)
        assert diagnostic.node_id == exposure.id
        assert diagnostic.kind in {"processor", "runtime"}
        assert diagnostic.severity == "error" and diagnostic.fatal is True
        assert diagnostic.title == "Exposure"
        assert "boom" in diagnostic.message or "boom" in diagnostic.detail
        assert "RuntimeError" in diagnostic.detail
        text = str(error)
        assert all(token in text for token in ("Exposure", exposure.id, "boom", "RuntimeError"))


def test_strict_evaluate_raises_for_invalid_resize_and_malformed_shape(monkeypatch):
    source = _unique_source(8, 12)
    graph, _input_node, resize, _viewer = _resize_graph(4, 4)
    resize.params["width"] = 0
    with pytest.raises(EvaluationError) as caught:
        evaluate(graph, source)
    diagnostic = caught.value.diagnostic
    assert diagnostic.node_id == resize.id and diagnostic.kind == "shape"
    assert diagnostic.severity == "error" and diagnostic.fatal is True
    assert "width" in diagnostic.detail.lower()
    assert "positive" in diagnostic.detail.lower()

    resize.params["width"] = MAX_IMAGE_DIMENSION + 1
    with pytest.raises(EvaluationError) as caught:
        evaluate_all(graph, source)
    over_limit = caught.value.diagnostic
    assert over_limit.node_id == resize.id and over_limit.kind == "shape"
    assert "width" in over_limit.detail.lower() and "exceeds" in over_limit.detail.lower()

    malformed = CompositorGraph.default()
    input_node = malformed.input_node()
    viewer = malformed.viewer_node()
    exposure = malformed.add_node("exposure", 220, 100)
    malformed.connect(input_node.id, exposure.id, "output", "input")
    malformed.connect(exposure.id, viewer.id, "output", "input")
    for bad in (np.ones((8, 12, 3), np.float32), np.zeros((0, 12, 4), np.float32)):
        monkeypatch.setitem(node_module._PROCESSORS, "exposure",
                            lambda _inputs, _params, _context, array=bad: {"output": image_value(array)})
        with pytest.raises(EvaluationError) as caught:
            evaluate(malformed, source)
        diagnostic = caught.value.diagnostic
        assert diagnostic.node_id == exposure.id
        assert diagnostic.kind == "shape" and diagnostic.severity == "error" and diagnostic.fatal is True
        assert "shape" in diagnostic.detail.lower()
        assert "channel" in diagnostic.detail.lower()


def test_isolated_evaluation_records_diagnostic_and_keeps_other_viewers(monkeypatch):
    source = _unique_source(8, 12)
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    viewer_a = graph.viewer_node()
    exposure = graph.add_node("exposure", 220, 100, {"gain": 1.5})
    invert = graph.add_node("invert", 220, 300)
    viewer_b = graph.add_node("viewer", 520, 300)
    graph.connect(input_node.id, exposure.id, "output", "input")
    graph.connect(exposure.id, viewer_a.id, "output", "input")
    graph.connect(input_node.id, invert.id, "output", "input")
    graph.connect(invert.id, viewer_b.id, "output", "input")

    def boom(_inputs, _params, _context):
        raise RuntimeError("kaboom")

    monkeypatch.setitem(node_module._PROCESSORS, "exposure", boom)
    sink: list[EvaluationDiagnostic] = []
    evaluator = GraphEvaluator(graph, source, isolate=True, diagnostics=sink)
    failed_viewer = evaluator.viewer_image(viewer_a.id)
    healthy_viewer = evaluator.viewer_image(viewer_b.id)

    assert failed_viewer is not None and failed_viewer.shape == source.shape
    assert failed_viewer.dtype == np.float32
    np.testing.assert_array_equal(failed_viewer, np.zeros_like(source))
    expected_invert = eval_processor("invert", {"input": image_value(source)},
                                     default_params("invert"))["output"]
    np.testing.assert_allclose(healthy_viewer, expected_invert, rtol=1e-5, atol=1e-6)
    assert evaluator.diagnostics is sink
    assert len(sink) == 1
    diagnostic = sink[0]
    assert isinstance(diagnostic, EvaluationDiagnostic)
    assert diagnostic.node_id == exposure.id and diagnostic.title == "Exposure"
    assert diagnostic.kind == "processor" and diagnostic.severity == "error" and diagnostic.fatal is True
    assert "kaboom" in diagnostic.message and "kaboom" in diagnostic.detail
    assert "RuntimeError" in diagnostic.detail
    assert all(item.node_id != invert.id for item in sink)
    assert evaluator.failed_nodes == {exposure.id}


def test_isolated_safe_default_preserves_domain_and_downstream_shape():
    source = _unique_source(8, 12)
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    viewer_a = graph.viewer_node()
    resize = graph.add_node("resize", 220, 100, {"width": 0, "height": 4, "filter": "Bilinear"})
    resize.params["width"] = 0                                     # bypass clamp like a malformed saved graph
    crop = graph.add_node("crop", 340, 100, {"x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0})
    filter_node = graph.add_node("exposure", 460, 100, {"gain": 2.0})
    graph.connect(input_node.id, resize.id, "output", "input")
    graph.connect(resize.id, crop.id, "output", "input")
    graph.connect(crop.id, filter_node.id, "output", "input")
    graph.connect(filter_node.id, viewer_a.id, "output", "input")
    viewer_b = graph.add_node("viewer", 520, 300)
    graph.connect(input_node.id, viewer_b.id, "output", "input")

    evaluator = GraphEvaluator(graph, source, isolate=True)
    failed = evaluator.viewer_image(viewer_a.id)
    healthy = evaluator.viewer_image(viewer_b.id)
    assert failed is not None and failed.shape == source.shape, "safe defaults must live on the context domain"
    np.testing.assert_array_equal(failed, np.zeros_like(source))
    assert healthy is not None
    np.testing.assert_array_equal(healthy, source)
    assert evaluator.failed_nodes == {resize.id}
    assert len(evaluator.diagnostics) == 1
    diagnostic = evaluator.diagnostics[0]
    assert diagnostic.node_id == resize.id and diagnostic.kind == "shape"
    assert "width" in diagnostic.detail.lower()


def test_clean_graph_has_no_diagnostics():
    source = _unique_source(8, 12)
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    viewer = graph.viewer_node()
    exposure = graph.add_node("exposure", 220, 100, {"gain": 1.2})
    graph.connect(input_node.id, exposure.id, "output", "input")
    graph.connect(exposure.id, viewer.id, "output", "input")

    sink: list[EvaluationDiagnostic] = []
    evaluator = GraphEvaluator(graph, source, isolate=True, diagnostics=sink)
    image = evaluator.viewer_image(viewer.id)
    assert image is not None and image.shape == source.shape
    assert evaluator.diagnostics == [] and sink == [] and evaluator.failed_nodes == set()

    strict = GraphEvaluator(graph, source)
    assert strict.viewer_image(viewer.id).shape == source.shape
    assert strict.diagnostics == [] and strict.failed_nodes == set()
    assert evaluate(graph, source).shape == source.shape
    assert evaluate_all(graph, source)[viewer.id].shape == source.shape


def test_validation_problems_stay_separate_from_records():
    source = _unique_source(8, 12)
    graph = CompositorGraph()
    input_node = graph.add_node("input", 40, 140)
    viewer = graph.add_node("viewer", 480, 100)
    exposure = graph.add_node("exposure", 220, 100)
    graph.connect(exposure.id, viewer.id, "output", "input")

    problems = graph.validate()
    assert isinstance(problems, list) and problems
    assert all(isinstance(problem, str) for problem in problems)

    evaluator = GraphEvaluator(graph, source, isolate=True)
    image = evaluator.viewer_image(viewer.id)
    assert image is not None and image.shape == source.shape
    assert all(isinstance(item, EvaluationDiagnostic) for item in evaluator.diagnostics)
    assert not any(item.message in problems for item in evaluator.diagnostics)
    assert not any(str(item) in problems for item in evaluator.diagnostics)
    assert evaluator.failed_nodes == set(), "a non-fatal missing-input warning is not a failed node"
    # A healthy graph still has its validation list untouched by evaluation records.
    clean = CompositorGraph.default()
    assert clean.validate() == []
    clean_eval = GraphEvaluator(clean, source, isolate=True)
    assert clean_eval.viewer_image(clean.viewer_node().id).shape == source.shape
    assert clean_eval.diagnostics == []
    assert input_node.id in graph.nodes and exposure.id in graph.nodes


def test_duplicate_failure_for_same_node_not_emitted_twice_in_one_evaluation(monkeypatch):
    source = _unique_source(8, 12)
    graph = CompositorGraph.default()
    input_node = graph.input_node()
    viewer_a = graph.viewer_node()
    exposure = graph.add_node("exposure", 220, 100)
    viewer_b = graph.add_node("viewer", 520, 300)
    graph.connect(input_node.id, exposure.id, "output", "input")
    graph.connect(exposure.id, viewer_a.id, "output", "input")
    graph.connect(exposure.id, viewer_b.id, "output", "input")

    calls = []

    def boom(_inputs, _params, _context):
        calls.append(True)
        raise RuntimeError("shared failure")

    monkeypatch.setitem(node_module._PROCESSORS, "exposure", boom)
    evaluator = GraphEvaluator(graph, source, isolate=True)
    first = evaluator.viewer_image(viewer_a.id)
    second = evaluator.viewer_image(viewer_b.id)
    assert first is not None and second is not None
    np.testing.assert_array_equal(first, np.zeros_like(source))
    np.testing.assert_array_equal(second, np.zeros_like(source))
    assert len(calls) == 1
    assert len(evaluator.diagnostics) == 1
    assert evaluator.diagnostics[0].node_id == exposure.id
    assert evaluator.failed_nodes == {exposure.id}


# --- WP4-3: diagnostics transport -----------------------------------------------------------------------------------
def test_evaluator_transports_diagnostics_for_read_image_invalid_size_and_runtime_exception(tmp_path, monkeypatch):
    # One isolated job carrying three failing branches — a missing Read Image (kind "read_image"),
    # an invalid resize dimension (kind "shape") and a monkeypatched processor exception (kind
    # "processor").  Every record is the one shared EvaluationDiagnostic type, every viewer still
    # gets a transparent default, and strict evaluation still raises for each fatal case.
    ref = tmp_path / "ref"
    ref.mkdir()
    source = ref / "source.png"
    pixels = np.zeros((4, 6, 4), np.float32)
    pixels[..., 3] = 1.0
    graph = CompositorGraph()
    graph.add_node("input", 0, 0)
    read = graph.add_node("read_image", 160, 0, {"path": "missing.png"})
    viewer_read = graph.add_node("viewer", 320, 0)
    resize = graph.add_node("resize", 160, 160)
    resize.params["width"] = 0                      # the UI clamps; a stored non-positive dimension must fail
    viewer_resize = graph.add_node("viewer", 320, 160)
    exposure = graph.add_node("exposure", 160, 320)
    viewer_exposure = graph.add_node("viewer", 320, 320)
    graph.connect(read.id, viewer_read.id)
    graph.connect(graph.input_node().id, resize.id)
    graph.connect(resize.id, viewer_resize.id)
    graph.connect(graph.input_node().id, exposure.id)
    graph.connect(exposure.id, viewer_exposure.id)

    def explode(_inputs, _params, _context):
        raise RuntimeError("boom processor")

    monkeypatch.setitem(node_module._PROCESSORS, "exposure", explode)
    diagnostics: list[EvaluationDiagnostic] = []
    evaluator = GraphEvaluator(graph, pixels, str(source), isolate=True, diagnostics=diagnostics)
    for viewer in (viewer_read, viewer_resize, viewer_exposure):
        image = evaluator.viewer_image(viewer.id)
        assert image is not None and image.shape == (4, 6, 4) and not image.any()

    assert len(diagnostics) == 3
    assert all(type(item) is EvaluationDiagnostic for item in diagnostics)  # one record class, no second model
    by_node = {item.node_id: item for item in diagnostics}
    assert by_node[read.id].kind == "read_image" and by_node[read.id].title == "Read Image"
    assert by_node[resize.id].kind == "shape" and by_node[resize.id].title == "Resize"
    assert by_node[exposure.id].kind == "processor" and by_node[exposure.id].title == "Exposure"
    assert len({item.kind for item in diagnostics}) == 3
    assert all(item.severity == "error" and item.fatal and item.message and item.detail for item in diagnostics)
    assert evaluator.failed_nodes == {read.id, resize.id, exposure.id}

    # Strict evaluation still raises EvaluationError for every fatal case, naming the same node.
    for failing in (read, resize, exposure):
        strict = GraphEvaluator(graph, pixels, str(source))
        with pytest.raises(EvaluationError) as excinfo:
            strict.node_outputs(failing.id)
        assert excinfo.value.diagnostic.node_id == failing.id
        assert excinfo.value.diagnostic.fatal
