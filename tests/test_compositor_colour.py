"""Shared compositor colour helpers: sRGB transfer functions, colour-param decode and display conversion."""

from __future__ import annotations

import importlib
import inspect
import warnings

import numpy as np
import pytest

import fractalchemy.compositor as compositor
import fractalchemy.compositor.colour as colour
import fractalchemy.compositor.nodes as nodes
import fractalchemy.render.exr as exr
from fractalchemy.compositor.colour import (apply_display_transform, decode_colour_param,
                                             display_transform_ids, display_transform_label, linear_to_srgb,
                                             register_display_transform, srgb_to_linear, to_display_rgba8,
                                             to_display_uint16, unregister_display_transform)
from fractalchemy.compositor.nodes import EvalContext, image_value, process_node

evaluate = importlib.import_module("fractalchemy.compositor.evaluate")


def reference_oetf(values: np.ndarray) -> np.ndarray:
    v = np.asarray(values, dtype=np.float64)
    return np.where(v <= 0.0031308, v * 12.92,
                    1.055 * np.power(np.clip(v, 0.0, None), 1.0 / 2.4) - 0.055)


def reference_eotf(values: np.ndarray) -> np.ndarray:
    v = np.clip(np.asarray(values, dtype=np.float64), 0.0, None)
    return np.where(v <= 0.04045, v / 12.92, np.power((v + 0.055) / 1.055, 2.4))


def old_to_display_uint16(image: np.ndarray) -> np.ndarray:
    """A frozen copy of the pre-WP1 display conversion, used for bit-for-bit compatibility checks."""
    values = np.asarray(image, dtype=np.float32)
    out = np.empty(values.shape, dtype=np.uint16)
    rgb = np.where(values[..., :3] <= 0.0031308,
                   values[..., :3] * 12.92,
                   1.055 * np.power(np.clip(values[..., :3], 0.0, None), 1.0 / 2.4) - 0.055).astype(np.float32)
    out[..., :3] = np.round(np.clip(rgb, 0.0, 1.0) * 65535.0).astype(np.uint16)
    out[..., 3] = np.round(np.clip(values[..., 3], 0.0, 1.0) * 65535.0).astype(np.uint16)
    return out


def pixels(*rgba: float, size: tuple[int, int] = (1, 1)) -> np.ndarray:
    width, height = size
    return np.full((height, width, 4), rgba, dtype=np.float32)


def eval_image(kind: str, image: np.ndarray, params: dict[str, object] | None = None) -> np.ndarray:
    context = EvalContext(image.shape[1], image.shape[0])
    outputs = process_node(kind, {"input": image_value(image)}, params or {}, context)
    return outputs["output"].array


def test_srgb_transfer_endpoints_and_midpoint():
    assert evaluate.linear_to_srgb is colour.linear_to_srgb
    linear = linear_to_srgb(np.array([0.0, 0.0031308, 0.5, 1.0], np.float32))
    assert linear.dtype == np.float32 and linear.shape == (4,)
    assert linear[0] == 0.0
    assert linear[3] == 1.0
    assert linear[2] == pytest.approx(0.7353569, abs=1e-5)
    assert linear[1] == pytest.approx(0.0404499, abs=1e-5)
    np.testing.assert_allclose(linear, reference_oetf([0.0, 0.0031308, 0.5, 1.0]), atol=2e-6)

    encoded = srgb_to_linear(np.array([0.0, 0.04045, 0.5, 1.0], np.float32))
    assert encoded.dtype == np.float32 and encoded[0] == 0.0 and encoded[3] == 1.0
    np.testing.assert_allclose(encoded, [0.0, 0.0031308, 0.2140411, 1.0], atol=2e-6)


def test_srgb_roundtrip_tolerance():
    values = np.linspace(0.0, 1.0, 257, dtype=np.float32)
    forward = srgb_to_linear(linear_to_srgb(values))
    inverse = linear_to_srgb(srgb_to_linear(values))
    assert forward.dtype == np.float32 and inverse.dtype == np.float32
    assert np.all(np.isfinite(forward)) and np.all(np.isfinite(inverse))
    assert np.max(np.abs(forward - values)) <= 5e-6
    assert np.max(np.abs(inverse - values)) <= 5e-6
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        negative = linear_to_srgb(np.array([-1.0], np.float32))
    assert np.all(np.isfinite(negative)) and negative[0] <= 0.0


def test_decode_colour_param_linearises_rgb_and_preserves_alpha():
    grey = decode_colour_param("#808080")
    assert grey.dtype == np.float32 and grey.shape == (4,)
    np.testing.assert_allclose(grey[:3], 0.2158605, atol=1e-5)
    assert grey[3] == 1.0
    np.testing.assert_allclose(decode_colour_param("#000000"), [0.0, 0.0, 0.0, 1.0])
    np.testing.assert_allclose(decode_colour_param("#ffffff"), [1.0, 1.0, 1.0, 1.0])
    with_alpha = decode_colour_param("#11223344")
    expected_rgb = reference_eotf(np.array([0x11, 0x22, 0x33]) / 255.0)
    np.testing.assert_allclose(with_alpha[:3], expected_rgb, atol=1e-6)
    assert with_alpha[3] == pytest.approx(0x44 / 255.0, abs=1e-6)
    fallback = decode_colour_param("bogus", fallback="#ffffff00")
    np.testing.assert_allclose(fallback, [1.0, 1.0, 1.0, 0.0])
    default_fallback = decode_colour_param(None)
    np.testing.assert_allclose(default_fallback, [0.0, 0.0, 0.0, 1.0])


def test_to_display_uint16_clips_hdr_and_negative_values():
    image = np.empty((1, 4, 4), dtype=np.float32)
    image[0, :, :3] = np.array([-1.0, 0.0, 0.5, 4.0], dtype=np.float32)[:, None]
    image[0, :, 3] = np.array([-0.5, 0.5, 2.0, 1.0], dtype=np.float32)
    display = to_display_uint16(image)
    assert display.dtype == np.uint16 and display.shape == image.shape
    expected_rgb = np.repeat(np.array([0, 0, 48192, 65535], dtype=np.uint16)[:, None], 3, axis=1)
    np.testing.assert_allclose(display[0, :, :3], expected_rgb, atol=1)
    np.testing.assert_allclose(display[0, :, 3], np.array([0, 32768, 65535, 65535]), atol=1)


def test_to_display_rgba8_matches_uint16_floor():
    rng = np.random.default_rng(7)
    image = np.empty((24, 32, 4), dtype=np.float32)
    image[..., :3] = rng.uniform(-1.0, 4.0, size=(24, 32, 3)).astype(np.float32)
    image[..., 3] = rng.uniform(-1.0, 2.0, size=(24, 32)).astype(np.float32)
    expected = (to_display_uint16(image).astype(np.uint32) // 257).astype(np.uint8)
    actual = to_display_rgba8(image)
    assert actual.dtype == np.uint8
    np.testing.assert_array_equal(actual, expected)


def test_registry_default_ids_labels_and_unknown_fallback():
    assert display_transform_ids() == ["srgb"]
    assert display_transform_label("srgb") == "Standard sRGB"
    assert display_transform_label("no-such-transform") == "Standard sRGB"
    image = np.random.default_rng(3).uniform(-0.5, 2.0, size=(1, 4, 4, 4)).astype(np.float32)
    np.testing.assert_array_equal(apply_display_transform(image), apply_display_transform(image, "srgb"))
    np.testing.assert_array_equal(apply_display_transform(image, "no-such-transform"),
                                  apply_display_transform(image, "srgb"))


def test_default_registry_output_matches_old_uint16_path_bit_for_bit():
    rng = np.random.default_rng(11)
    image = np.empty((5, 7, 4), dtype=np.float32)
    image[..., :3] = rng.uniform(-0.5, 4.0, size=(5, 7, 3)).astype(np.float32)
    image[..., 3] = rng.uniform(-0.5, 2.0, size=(5, 7)).astype(np.float32)
    image[0, 0] = [0.0, 0.0, 0.0, 1.0]
    image[0, 1] = [1.0, 1.0, 1.0, 1.0]
    image[0, 2] = [0.5, 0.5, 0.5, 1.0]
    image[0, 3] = [0.0031308, 0.0031308, 0.0031308, 0.5]
    old = old_to_display_uint16(image)
    np.testing.assert_array_equal(to_display_uint16(image), old)
    np.testing.assert_array_equal(to_display_uint16(image, "srgb"), old)
    np.testing.assert_array_equal(to_display_rgba8(image),
                                  (old.astype(np.uint32) // 257).astype(np.uint8))


def test_apply_display_transform_returns_clipped_display_float32(test_transform):
    image = np.array([[[0.25, 0.25, 0.25, 0.5],
                       [0.5, 0.5, 0.5, 1.5],
                       [1.0, 1.0, 1.0, -1.0]]], dtype=np.float32)
    display = apply_display_transform(image, test_transform)
    assert display.dtype == np.float32 and display.shape == image.shape
    np.testing.assert_allclose(display[0, :, :3], [[0.75, 0.75, 0.75], [0.5, 0.5, 0.5], [0.0, 0.0, 0.0]], atol=1e-6)
    np.testing.assert_allclose(display[0, :, 3], [0.5, 1.0, 0.0], atol=1e-6)
    assert np.all(display >= 0.0) and np.all(display <= 1.0)

    sixteen = to_display_uint16(image, test_transform)
    np.testing.assert_allclose(sixteen[0, :, :3], [[49151, 49151, 49151], [32768, 32768, 32768], [0, 0, 0]], atol=1)
    np.testing.assert_allclose(sixteen[0, :, 3], [32768, 65535, 0], atol=1)
    np.testing.assert_array_equal(to_display_rgba8(image, test_transform),
                                  (sixteen.astype(np.uint32) // 257).astype(np.uint8))


def test_registration_seam_adds_ordered_entry_and_unregisters():
    assert "test-invert" not in display_transform_ids()
    register_display_transform("test-invert", "Test Invert", lambda image: np.asarray(image, dtype=np.float32))
    register_display_transform("test-neutral", "Test Neutral", lambda image: np.asarray(image, dtype=np.float32))
    try:
        assert display_transform_ids()[-1] == "test-neutral"
        assert "test-invert" in display_transform_ids()
        assert display_transform_label("test-invert") == "Test Invert"
        image = pixels(0.5, 0.5, 0.5, 1.0)
        default = to_display_rgba8(image)
        np.testing.assert_array_equal(to_display_rgba8(image, "srgb"), default)
        np.testing.assert_array_equal(to_display_rgba8(image, "unknown"), default)
        assert not np.array_equal(to_display_rgba8(image, "test-neutral"), default)
    finally:
        unregister_display_transform("test-invert")
        unregister_display_transform("test-neutral")
    assert "test-invert" not in display_transform_ids()
    assert display_transform_label("test-invert") == "Standard sRGB"


def test_colour_module_has_single_transfer_owner():
    assert "def _linear_to_srgb" not in inspect.getsource(nodes)
    assert "def _srgb_to_linear" not in inspect.getsource(nodes)
    assert nodes._linear_to_srgb is colour.linear_to_srgb
    assert nodes._srgb_to_linear is colour.srgb_to_linear
    assert "def linear_to_srgb" not in inspect.getsource(evaluate)
    assert exr.srgb_to_linear(0.5) == pytest.approx(0.2140411, abs=1e-5)
    for name in ("linear_to_srgb", "srgb_to_linear", "decode_colour_param", "display_transform_ids",
                 "display_transform_label", "apply_display_transform", "to_display_uint16", "to_display_rgba8"):
        assert name in compositor.__all__
        assert getattr(compositor, name) is getattr(colour, name)
    for name in ("CompositorGraph", "load_image", "NODE_KINDS", "default_params", "process", "evaluate",
                 "recipe"):
        assert name in compositor.__all__


def test_color_space_is_explicit_and_does_not_double_decode_colour_params():
    source = pixels(0.5, 0.5, 0.5, 1.0)
    to_linear = eval_image("color_space", source, {"mode": "sRGB → linear"})
    np.testing.assert_allclose(to_linear[..., :3], 0.2140411, atol=1e-5)
    assert to_linear[..., 3][0, 0] == 1.0
    back = eval_image("color_space", pixels(0.2140411, 0.2140411, 0.2140411, 1.0),
                      {"mode": "Linear → sRGB"})
    np.testing.assert_allclose(back[..., :3], 0.5, atol=1e-5)

    grey = decode_colour_param("#808080")
    display = to_display_uint16(grey.reshape(1, 1, 4))
    assert display[0, 0, 0] == pytest.approx(32896, abs=1)
    # Decoding a colour parameter and explicitly converting it back restores the display-coded value once.
    restored = eval_image("color_space", grey.reshape(1, 1, 4), {"mode": "Linear → sRGB"})
    assert restored[0, 0, 0] == pytest.approx(128 / 255.0, abs=1e-5)
