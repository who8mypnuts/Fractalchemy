"""The shared premultiplied-alpha helpers: the contract every compositor filter is built on."""

from __future__ import annotations

import ast
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

import fractalchemy.compositor as compositor
from fractalchemy.compositor import BLEND_MODES
from fractalchemy.compositor import nodes as node_module
from fractalchemy.compositor.alpha import (ALPHA_EPSILON, premultiply, run_gaussian, run_premultiplied, safe_alpha,
                                            sample_plane, sample_premultiplied, shift_plane, shift_premultiplied,
                                            unpremultiply)
from fractalchemy.compositor.colour import decode_colour_param
from fractalchemy.compositor.nodes import (EvalContext, NODE_KINDS, SocketType, _average_shifts, _blend_rgb,
                                            _bright_pass, _blur_image, _fit_shape, _over, _resized, _sample, _shift,
                                            image_value, mask_value, process, process_node, scalar_value,
                                            vector_value)

REPO_ROOT = Path(__file__).resolve().parents[1]


def solid(rgba: tuple[float, float, float, float], size: tuple[int, int] = (1, 1)) -> np.ndarray:
    """A `(H, W, 4)` float32 image filled with one straight RGBA value."""
    height, width = size
    return np.tile(np.array(rgba, dtype=np.float32), (height, width, 1))


def pixels(*rows: tuple[float, ...]) -> np.ndarray:
    """One row of four floats per argument, as a `(1, len(rows), 4)` float32 image (x runs along axis 1)."""
    return np.array([list(row) for row in rows], dtype=np.float32)[None, :, :]


def bits(alpha: np.ndarray) -> np.ndarray:
    """The alpha channel as raw uint32 words, so NaN / Inf / -0.0 compare bit for bit."""
    return np.ascontiguousarray(np.asarray(alpha, dtype=np.float32)).view(np.uint32)


def eval_image(kind: str, image: np.ndarray, params: dict | None = None) -> np.ndarray:
    """Run one image processor on a `(H, W, 4)` array through the public node API."""
    return process(kind, image, params or {})


def eval_mask(kind: str, mask: np.ndarray, params: dict | None = None) -> np.ndarray:
    """Run one mask processor on a 2-D array (masks never carry an alpha channel)."""
    context = EvalContext(mask.shape[1], mask.shape[0])
    outputs = process_node(kind, {"mask": mask_value(mask)}, params or {}, context)
    return outputs["output"].array


def fringe_image() -> np.ndarray:
    """A 13×15 image: one hidden bright pixel (alpha 0, loud colour) beside an opaque neighbour."""
    image = np.zeros((13, 15, 4), dtype=np.float32)
    image[6, 6] = (100.0, 5.0, 90.0, 0.0)          # hidden: cannot be seen, must not contribute colour
    image[6, 7] = (1.0, 0.2, 0.1, 1.0)             # the opaque neighbour it must not bleed into
    return image


def with_hidden_rgb_zeroed(image: np.ndarray) -> np.ndarray:
    """The same image with the hidden pixel's RGB replaced by 0 — any difference means the hidden colour bled."""
    cleaned = image.copy()
    cleaned[6, 6, :3] = 0.0
    return cleaned


def frozen_blur(image: np.ndarray, sigma: float) -> np.ndarray:
    """The pre-WP2-2 Gaussian: premultiplied RGB and alpha blurred separately, divided behind a 1e-8 guard."""
    image = np.asarray(image, dtype=np.float32)
    alpha = image[..., 3]
    blurred_rgb = ndimage.gaussian_filter(image[..., :3] * alpha[..., None], sigma=(sigma, sigma, 0.0),
                                          mode="nearest")
    blurred_alpha = ndimage.gaussian_filter(alpha, sigma=sigma, mode="nearest")
    safe = np.where(blurred_alpha > 1e-8, blurred_alpha, 1.0)
    out = image.copy()
    out[..., 3] = blurred_alpha
    out[..., :3] = np.where(blurred_alpha[..., None] > 1e-8, blurred_rgb / safe[..., None], 0.0)
    return out.astype(np.float32)


# --- the constant and the roundtrip ---------------------------------------------------------------------------------
def test_alpha_epsilon_constant_and_premultiply_roundtrip():
    assert ALPHA_EPSILON == 1e-8 and isinstance(ALPHA_EPSILON, float)
    assert compositor.ALPHA_EPSILON is ALPHA_EPSILON
    assert compositor.premultiply is premultiply and compositor.unpremultiply is unpremultiply
    assert compositor.safe_alpha is safe_alpha and compositor.run_premultiplied is run_premultiplied

    image = pixels((0.8, 0.4, 0.2, 0.5))
    premultiplied = premultiply(image)
    assert premultiplied.dtype == np.float32 and premultiplied.shape == image.shape
    np.testing.assert_allclose(premultiplied[..., :3], [[[0.4, 0.2, 0.1]]], rtol=0, atol=1e-6)
    assert bits(premultiplied[..., 3])[0, 0] == bits(image[..., 3])[0, 0]              # alpha bit-identical

    opaque = solid((0.8, 0.4, 0.2, 1.0))
    premultiplied_opaque = premultiply(opaque)
    assert np.array_equal(premultiplied_opaque[..., :3], opaque[..., :3])              # × 1 is exact
    assert bits(premultiplied_opaque[..., 3])[0, 0] == bits(opaque[..., 3])[0, 0]

    hdr = pixels((5.0, 2.0, 0.5, 0.25))
    premultiplied_hdr = premultiply(hdr)
    np.testing.assert_allclose(premultiplied_hdr[..., :3], [[[1.25, 0.5, 0.125]]], rtol=1e-6, atol=1e-7)
    np.testing.assert_allclose(unpremultiply(premultiplied_hdr), hdr, rtol=1e-5, atol=1e-6)

    np.testing.assert_allclose(unpremultiply(premultiply(image)), image, rtol=1e-5, atol=1e-6)
    assert np.array_equal(image, pixels((0.8, 0.4, 0.2, 0.5)))                         # inputs not mutated


# --- the alpha edge matrix --------------------------------------------------------------------------------------------
def test_unpremultiply_alpha_edge_matrix():
    rgb = np.tile(np.array([0.25, 0.5, 1.0], dtype=np.float32), (10, 1, 1))
    alphas = np.array([0.0, -0.5, np.nan, np.inf, 5e-9, 1e-8, 1.1e-8, 1e-7, 0.5, 1.0], dtype=np.float32)
    premultiplied = np.empty((10, 1, 4), dtype=np.float32)
    premultiplied[..., :3] = rgb                                                # the premultiplied RGB as stored
    premultiplied[..., 3] = alphas[:, None]
    unsafe = np.array([False, False, False, False, False, False, True, True, True, True])

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        mask = safe_alpha(alphas)
        restored = unpremultiply(premultiplied)

    assert mask.dtype == bool and mask.shape == (10,)
    assert np.array_equal(mask, unsafe)
    assert restored.dtype == np.float32 and restored.shape == premultiplied.shape

    hidden = restored[..., :3].reshape(10, 3)
    np.testing.assert_array_equal(hidden[[0, 1, 2, 3, 4, 5]], np.zeros((6, 3)))       # unsafe → exactly 0
    assert not np.isnan(hidden[2]).any() and not np.isinf(hidden[3]).any()            # NaN / Inf alpha → 0
    np.testing.assert_allclose(hidden[6], np.array([0.25, 0.5, 1.0]) / 1.1e-8, rtol=1e-4)
    assert np.isfinite(hidden[6]).all()
    np.testing.assert_allclose(hidden[7], [2.5e6, 5.0e6, 1.0e7], rtol=1e-6, atol=1.0)
    np.testing.assert_allclose(hidden[8], [0.5, 1.0, 2.0], rtol=1e-6, atol=1e-6)
    np.testing.assert_allclose(hidden[9], [0.25, 0.5, 1.0], rtol=1e-6, atol=1e-6)

    assert np.array_equal(bits(restored[..., 3]).ravel(), bits(alphas))               # never clamped
    assert [str(w.message) for w in caught] == []                                     # no divide warnings

    nan_rgb = np.full((1, 1, 4), np.nan, dtype=np.float32)
    nan_rgb[..., 3] = np.nan
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        cleaned = unpremultiply(nan_rgb)
    np.testing.assert_array_equal(cleaned[..., :3], np.zeros((1, 1, 3)))
    assert np.isnan(cleaned[..., 3]).all()                                            # alpha still NaN
    assert [str(w.message) for w in caught] == []


def test_premultiply_leaves_alpha_and_does_not_clamp():
    alphas = np.array([-0.5, 0.0, np.nan, np.inf, 2.0], dtype=np.float32)
    image = np.zeros((5, 1, 4), dtype=np.float32)
    image[..., :3] = [0.25, 0.5, 1.0]
    image[..., 3] = alphas[:, None]

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        premultiplied = premultiply(image)

    assert np.array_equal(bits(premultiplied[..., 3]).ravel(), bits(alphas))          # alpha untouched
    np.testing.assert_allclose(premultiplied[0, 0, :3], [-0.125, -0.25, -0.5], rtol=1e-6)
    np.testing.assert_array_equal(premultiplied[1, 0, :3], np.zeros(3))
    assert np.isnan(premultiplied[2, 0, :3]).all()
    np.testing.assert_allclose(premultiplied[3, 0, :3], [np.inf, np.inf, np.inf], rtol=0, atol=0)
    np.testing.assert_allclose(premultiplied[4, 0, :3], [0.5, 1.0, 2.0], rtol=1e-6)   # > 1 not clipped
    assert [str(w.message) for w in caught] == []


# --- run_premultiplied ---------------------------------------------------------------------------------------------
def test_run_premultiplied_callback_contract_and_roundtrip():
    image = solid((0.8, 0.4, 0.2, 0.5))
    result = run_premultiplied(image, lambda premultiplied: premultiplied)
    assert result.dtype == np.float32 and result.shape == image.shape
    np.testing.assert_allclose(result, image, rtol=1e-5, atol=1e-6)

    seen: list[np.ndarray] = []
    run_premultiplied(image, lambda premultiplied: seen.append(premultiplied.copy()) or premultiplied)
    np.testing.assert_allclose(seen[0][..., :3], image[..., :3] * image[..., 3], rtol=1e-6, atol=1e-7)
    assert bits(seen[0][..., 3])[0, 0] == bits(image[..., 3])[0, 0]

    doubled = run_premultiplied(image, lambda premultiplied: premultiplied * np.array([2, 2, 2, 1], np.float32))
    np.testing.assert_allclose(doubled, solid((1.6, 0.8, 0.4, 0.5)), rtol=1e-5, atol=1e-6)

    hidden = run_premultiplied(solid((9.0, 9.0, 9.0, 0.0)),
                               lambda premultiplied: np.concatenate((np.full_like(premultiplied[..., :3], 3.0),
                                                                     premultiplied[..., 3:]), axis=-1))
    np.testing.assert_array_equal(hidden[..., :3], np.zeros((1, 1, 3)))
    assert hidden[..., 3] == 0.0

    opaque = solid((0.8, 0.4, 0.2, 1.0))
    identity = run_premultiplied(opaque, lambda premultiplied: premultiplied)
    assert np.array_equal(identity[..., :3], opaque[..., :3])
    assert bits(identity[..., 3])[0, 0] == bits(opaque[..., 3])[0, 0]


def test_run_premultiplied_shape_changing_callback():
    image = solid((0.6, 0.3, 0.1, 0.5), size=(8, 6))
    image[0, 0, :3] = [5.0, 5.0, 5.0]
    image[0, 0, 3] = 0.0                                                              # hidden bright RGB

    smaller = run_premultiplied(image, lambda premultiplied: premultiplied[::2, ::2])
    assert smaller.dtype == np.float32 and smaller.shape == (4, 3, 4)
    expected = unpremultiply(premultiply(image)[::2, ::2])
    np.testing.assert_allclose(smaller, expected, rtol=1e-5, atol=1e-6)
    np.testing.assert_array_equal(smaller[0, 0, :3], np.zeros(3))                     # stays zero
    assert not np.isnan(smaller).any()

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        averaged = run_premultiplied(image, lambda premultiplied: np.mean(premultiplied, axis=1, keepdims=True))
    assert averaged.shape == (8, 1, 4)
    np.testing.assert_allclose(averaged, unpremultiply(np.mean(premultiply(image), axis=1, keepdims=True)),
                               rtol=1e-5, atol=1e-6)
    assert [str(w.message) for w in caught] == []


def test_run_premultiplied_include_alpha_false_bit_identity():
    image = pixels((5.0, 5.0, 5.0, 0.0), (0.8, 0.4, 0.2, -0.5), (0.2, 0.2, 0.2, np.nan),
                   (0.2, 0.2, 0.2, np.inf), (0.8, 0.4, 0.2, 0.5))

    seen: list[np.ndarray] = []

    def _double_and_clear_alpha(premultiplied: np.ndarray) -> np.ndarray:
        seen.append(premultiplied.copy())
        out = premultiplied.copy()
        out[..., :3] *= 2.0
        out[..., 3] = 0.0
        return out

    result = run_premultiplied(image, _double_and_clear_alpha, include_alpha=False)
    np.testing.assert_allclose(seen[0], image, rtol=0, atol=0)                        # RGB not multiplied
    assert np.array_equal(bits(result[..., 3]).ravel(), bits(image[..., 3]).ravel())  # alpha bit-identical
    np.testing.assert_allclose(result[0, 0, :3], [10.0, 10.0, 10.0], rtol=1e-6)       # hidden RGB survives
    np.testing.assert_allclose(result[0, 4, :3], [1.6, 0.8, 0.4], rtol=1e-5, atol=1e-6)
    assert np.isnan(result[..., 3]).any()                                             # the original NaN stays


# --- filter-level behaviour -----------------------------------------------------------------------------------------
def test_alpha_helpers_filter_rgb_and_alpha_together_by_hand():
    image = pixels((0.0, 0.9, 0.2, 0.0), (0.4, 0.4, 0.4, 0.5), (0.9, 0.1, 0.1, 1.0))   # hidden green fringe

    def _average_x(premultiplied: np.ndarray) -> np.ndarray:
        return (premultiplied[:, :-1] + premultiplied[:, 1:]) / 2.0

    result = run_premultiplied(image, _average_x)
    assert result.shape == (1, 2, 4)
    expected = unpremultiply(_average_x(premultiply(image)))
    np.testing.assert_allclose(result, expected, rtol=1e-5, atol=1e-6)

    # The transparent green neighbour must not bleed into the straight result: premultiplied averaging gives
    # (0.1, 0.1, 0.1, 0.25) → (0.4, 0.4, 0.4), while averaging the straight RGB would give (0.2, 0.65, 0.3).
    np.testing.assert_allclose(result[0, 0], [0.4, 0.4, 0.4, 0.25], rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(result[0, 1], [11.0 / 15.0, 0.2, 0.2, 0.75], rtol=1e-5, atol=1e-6)
    straight = (image[:, :-1, :3] + image[:, 1:, :3]) / 2.0
    np.testing.assert_allclose(straight[0, 0], [0.2, 0.65, 0.3], rtol=1e-5, atol=1e-6)
    assert result[0, 0, 1] < straight[0, 0, 1]                                        # no dark / green fringe


def test_alpha_helpers_accept_float64_and_return_float32_without_mutation():
    source = np.array([[[0.8, 0.4, 0.2, 0.5], [0.1, 0.9, 0.3, 0.25]]], dtype=np.float64)
    frozen = source.copy()

    assert premultiply(source).dtype == np.float32
    assert unpremultiply(premultiply(source)).dtype == np.float32
    assert run_premultiplied(source, lambda premultiplied: premultiplied).dtype == np.float32
    assert safe_alpha(source[..., 3]).dtype == bool

    premultiplied = premultiply(source)
    assert premultiplied.shape == (1, 2, 4) and premultiplied.dtype == np.float32
    assert unpremultiply(premultiplied).shape == (1, 2, 4)
    assert np.array_equal(source, frozen)                                             # untouched


def test_alpha_module_needs_no_qt():
    """The helpers stay in the Qt-free core: importing them must not pull in PySide6."""
    probe = ("import sys; import fractalchemy.compositor.alpha;"
             "print('PySide6' in sys.modules or 'PyQt6' in sys.modules)")
    completed = subprocess.run([sys.executable, "-c", probe], cwd=REPO_ROOT, capture_output=True, text=True,
                               check=False)
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "False"


@pytest.mark.parametrize("alpha", [0.0, -0.5, np.nan, np.inf, -np.inf, 5e-9, 1e-8])
def test_safe_alpha_matrix(alpha):
    assert not safe_alpha(np.array([alpha], dtype=np.float32))[0]


@pytest.mark.parametrize("alpha", [1.1e-8, 1e-7, 0.5, 1.0, 2.0])
def test_safe_alpha_accepts_above_epsilon(alpha):
    assert safe_alpha(np.array([alpha], dtype=np.float32))[0]


# --- WP2-2: the Gaussian and its callers ---------------------------------------------------------------------------
def test_run_gaussian_is_the_shared_premultiplied_blur():
    """`alpha.run_gaussian` is the one Gaussian every compositor filter runs, and `_blur_image` is it."""
    image = fringe_image()
    sigma = 2.0

    blurred = run_gaussian(image, sigma)
    assert blurred.dtype == np.float32 and blurred.shape == image.shape
    np.testing.assert_allclose(blurred, _blur_image(image, sigma), rtol=0, atol=1e-6)
    np.testing.assert_array_equal(blurred, eval_image("blur", image, {"radius": sigma * 3.0}))

    # alpha smoothed with the same weights as the RGB, then divided safely
    np.testing.assert_allclose(blurred[..., 3], ndimage.gaussian_filter(image[..., 3], sigma=sigma,
                                                                       mode="nearest"), rtol=0, atol=1e-6)
    unsafe = ~safe_alpha(blurred[..., 3])
    np.testing.assert_array_equal(blurred[..., :3][unsafe], np.zeros((int(unsafe.sum()), 3)))

    # include_alpha=False leaves the alpha bit-identical and keeps it out of the kernel
    untouched_alpha = run_gaussian(image, sigma, include_alpha=False)
    np.testing.assert_array_equal(bits(untouched_alpha[..., 3]), bits(image[..., 3]))
    np.testing.assert_allclose(untouched_alpha[..., :3],
                               ndimage.gaussian_filter(image[..., :3], sigma=(sigma, sigma, 0.0),
                                                       mode="nearest"), rtol=1e-4, atol=1e-5)


def test_blur_hidden_bright_pixel_does_not_bleed():
    image = np.zeros((9, 9, 4), dtype=np.float32)
    image[4, 4] = (100.0, 100.0, 100.0, 0.0)       # hidden bright RGB
    image[4, 5] = (1.0, 0.0, 0.0, 1.0)             # opaque red beside it
    out = eval_image("blur", image, {"radius": 3.0})
    reference_alpha = ndimage.gaussian_filter(image[..., 3], sigma=1.0, mode="nearest")

    assert out.shape == image.shape and out.dtype == np.float32
    np.testing.assert_allclose(out[..., 3], reference_alpha, rtol=0, atol=1e-5)   # alpha blurred on its own

    visible = out[..., 3] > 1e-6
    assert visible.any()
    np.testing.assert_allclose(out[..., 1][visible], 0.0, rtol=0, atol=1e-4)      # no green / blue bleed
    np.testing.assert_allclose(out[..., 2][visible], 0.0, rtol=0, atol=1e-4)

    # No dark halo either: where the blur leaves real coverage the straight red is still red, not dimmed by
    # the hidden pixel's contribution to the premultiplied sum.
    strong = out[..., 3] > 0.05
    assert strong.any()
    np.testing.assert_allclose(out[..., 0][strong], 1.0, rtol=0, atol=1e-4)

    hidden = out[..., 3] <= 1e-8
    assert hidden.any()
    np.testing.assert_array_equal(out[..., :3][hidden], np.zeros((int(hidden.sum()), 3)))

    # The whole result is identical to blurring the image with the hidden RGB removed.
    np.testing.assert_array_equal(out, eval_image("blur", with_hidden_rgb_zeroed(image), {"radius": 3.0}))


def test_blur_constant_red_transparent_to_opaque_edge_has_no_dark_fringe():
    image = np.zeros((9, 12, 4), dtype=np.float32)
    image[:, :6] = (1.0, 0.0, 0.0, 1.0)            # opaque red
    image[:, 6:] = (1.0, 0.0, 0.0, 0.0)            # same red, hidden
    out = eval_image("blur", image, {"radius": 6.0})
    reference_alpha = ndimage.gaussian_filter(image[..., 3], sigma=2.0, mode="nearest")

    np.testing.assert_allclose(out[..., 3], reference_alpha, rtol=0, atol=1e-5)

    visible = out[..., 3] > 0.01
    assert visible.any()
    assert out[..., 0][visible].min() >= 0.98                                  # straight red stays red
    np.testing.assert_allclose(out[..., 1][visible], 0.0, rtol=0, atol=1e-4)
    np.testing.assert_allclose(out[..., 2][visible], 0.0, rtol=0, atol=1e-4)

    hidden = out[..., 3] <= 1e-8
    if hidden.any():
        np.testing.assert_array_equal(out[..., :3][hidden], np.zeros((int(hidden.sum()), 3)))


def test_blur_opaque_matches_previous_numerical_reference():
    rng = np.random.default_rng(11)
    image = np.empty((32, 40, 4), dtype=np.float32)
    image[..., :3] = rng.random((32, 40, 3), dtype=np.float32)
    image[..., 3] = 1.0

    out = eval_image("blur", image, {"radius": 4.5})
    reference = np.stack([ndimage.gaussian_filter(image[..., c], sigma=1.5, mode="nearest")
                          for c in range(3)], axis=-1)
    np.testing.assert_allclose(out[..., :3], reference, rtol=1e-4, atol=1e-5)  # opaque: unchanged behaviour
    np.testing.assert_allclose(out[..., 3], 1.0, rtol=0, atol=1e-6)
    np.testing.assert_allclose(out, frozen_blur(image, 1.5), rtol=1e-4, atol=1e-5)

    untouched = eval_image("blur", image, {"radius": 0.0})
    assert np.array_equal(untouched, image) and untouched.dtype == np.float32


def test_blur_plane_masks_are_two_dimensional_and_unaffected():
    mask = np.zeros((11, 13), dtype=np.float32)
    mask[5, 6] = 1.0

    out = eval_mask("mask_blur", mask, {"radius": 6.0})
    assert out.ndim == 2 and out.shape == mask.shape and out.dtype == np.float32   # a matte, never RGBA
    np.testing.assert_allclose(out, ndimage.gaussian_filter(mask, sigma=2.0, mode="nearest"), rtol=0, atol=1e-5)
    assert out.max() > 0.0 and out.min() >= 0.0                                    # peak kept, nothing negative

    assert np.array_equal(eval_mask("mask_blur", mask, {"radius": 0.0}), mask)     # radius 0 is a no-op


def test_glow_and_streaks_have_no_hidden_rgb_bleed():
    image = np.zeros((24, 32, 4), dtype=np.float32)
    image[12, 8:16] = (4.0, 4.0, 4.0, 1.0)          # a bright opaque region
    image[4, 24] = (100.0, 100.0, 100.0, 0.0)       # hidden bright, far from it
    cleaned = image.copy()
    cleaned[4, 24, :3] = 0.0                        # what the output must behave as if the input held

    for kind, params in [("glow", {"threshold": 1.0, "radius": 12.0, "intensity": 1.0}),
                         ("fog_glow", {"threshold": 1.0, "radius": 12.0, "intensity": 1.0}),
                         ("streaks", {"threshold": 1.0, "length": 30.0, "angle": 0.0})]:
        out = eval_image(kind, image, params)
        assert np.isfinite(out).all() and out.dtype == np.float32
        assert out[..., 3].min() >= 0.0 and out[..., 3].max() <= 1.0
        np.testing.assert_allclose(out, eval_image(kind, cleaned, params), rtol=0, atol=1e-6)   # no bleed

        unsafe = ~safe_alpha(out[..., 3])
        if unsafe.any():
            np.testing.assert_array_equal(out[..., :3][unsafe], np.zeros((int(unsafe.sum()), 3)))

    # The halo is built from the bright pass run through the premultiplied contract, and the base is cleaned
    # first, so the result is exactly "cleaned image + halo".
    halo = _blur_image(_bright_pass(image, 1.0), 12.0 / 3.0)
    expected = cleaned.copy()
    expected[..., :3] += halo[..., :3]
    expected[..., 3] = np.maximum(cleaned[..., 3], halo[..., 3])
    np.testing.assert_allclose(eval_image("glow", image, {"threshold": 1.0, "radius": 12.0, "intensity": 1.0}),
                               expected, rtol=1e-4, atol=1e-5)
    assert eval_image("glow", image, {"threshold": 1.0, "radius": 12.0, "intensity": 1.0})[4, 24, 0] < 4.0
    # the hidden pixel's own 100.0 never reaches the output


def test_high_low_pass_sharpen_diffusion_opaque_unchanged_and_alpha_safe():
    rng = np.random.default_rng(3)
    opaque = np.empty((24, 28, 4), dtype=np.float32)
    opaque[..., :3] = rng.random((24, 28, 3), dtype=np.float32)
    opaque[..., 3] = 1.0
    cases = [("high_pass", {"radius": 5.0}), ("low_pass", {"radius": 5.0}),
             ("sharpen", {"radius": 2.0, "amount": 1.0}), ("diffusion", {"radius": 20.0, "intensity": 0.5})]

    for kind, params in cases:
        blurred = frozen_blur(opaque, max(1e-4, params["radius"] / 3.0))
        if kind == "high_pass":
            expected = opaque.copy()
            expected[..., :3] = opaque[..., :3] - blurred[..., :3] + 0.5
        elif kind == "low_pass":
            expected = blurred
        elif kind == "sharpen":
            expected = opaque.copy()
            expected[..., :3] = opaque[..., :3] + (opaque[..., :3] - blurred[..., :3]) * params["amount"]
        else:
            expected = opaque * (1.0 - params["intensity"]) + blurred * params["intensity"]
        np.testing.assert_allclose(eval_image(kind, opaque, params), expected, rtol=1e-4, atol=1e-5)

    image = fringe_image()
    for kind, params in cases:
        out = eval_image(kind, image, params)
        np.testing.assert_array_equal(out, eval_image(kind, with_hidden_rgb_zeroed(image), params))
        unsafe = ~safe_alpha(out[..., 3])
        if unsafe.any():
            np.testing.assert_array_equal(out[..., :3][unsafe], np.zeros((int(unsafe.sum()), 3)))

    # high_pass / sharpen keep the input alpha; low_pass / diffusion carry the filtered (safely divided) one.
    np.testing.assert_array_equal(bits(eval_image("high_pass", image, {"radius": 5.0})[..., 3]),
                                  bits(image[..., 3]))
    np.testing.assert_array_equal(bits(eval_image("sharpen", image, {"radius": 2.0})[..., 3]),
                                  bits(image[..., 3]))
    filtered = ndimage.gaussian_filter(image[..., 3], sigma=5.0 / 3.0, mode="nearest")
    np.testing.assert_allclose(eval_image("low_pass", image, {"radius": 5.0})[..., 3], filtered, rtol=0, atol=1e-5)


def test_glow_conserves_opaque_baseline():
    rng = np.random.default_rng(5)
    image = np.empty((24, 32, 4), dtype=np.float32)
    image[..., :3] = rng.random((24, 32, 3), dtype=np.float32) * 3.0
    image[..., 3] = 1.0

    glow = eval_image("glow", image, {"threshold": 1.0, "radius": 12.0, "intensity": 1.0})
    halo = _blur_image(_bright_pass(image, 1.0), 12.0 / 3.0)
    expected = image.copy()
    expected[..., :3] += halo[..., :3]
    expected[..., 3] = np.maximum(image[..., 3], halo[..., 3])
    np.testing.assert_allclose(glow, expected, rtol=1e-4, atol=1e-5)
    np.testing.assert_allclose(glow[..., 3], 1.0, rtol=0, atol=1e-6)

    streaks = eval_image("streaks", image, {"threshold": 1.0, "length": 30.0, "angle": 0.0})
    smear = _average_shifts(_bright_pass(image, 1.0), 30.0, 0.0, 24)
    expected_streaks = image.copy()
    expected_streaks[..., :3] += smear[..., :3]
    np.testing.assert_allclose(streaks, expected_streaks, rtol=1e-4, atol=1e-5)
    np.testing.assert_allclose(streaks[..., 3], 1.0, rtol=0, atol=1e-6)


# --- WP2-4: resampling and geometry -------------------------------------------------------------------------------------
def geometry_source() -> np.ndarray:
    """An 8×8 image: an opaque red left half, and a right half whose green RGB is hidden under alpha 0."""
    image = np.zeros((8, 8, 4), dtype=np.float32)
    image[:, :4, 0] = 1.0
    image[:, :4, 3] = 1.0
    image[:, 4:, 1] = 1.0
    return image


def opaque_source(seed: int = 11, size: tuple[int, int] = (12, 14)) -> np.ndarray:
    """A seeded fully opaque image — the regression baseline for every geometry node."""
    rng = np.random.default_rng(seed)
    image = np.empty((size[0], size[1], 4), dtype=np.float32)
    image[..., :3] = rng.random((size[0], size[1], 3), dtype=np.float32)
    image[..., 3] = 1.0
    return image


def uv_grid(height: int, width: int) -> np.ndarray:
    """An identity UV field: each destination pixel maps to itself."""
    y, x = np.mgrid[0:height, 0:width]
    field = np.zeros((height, width, 2), dtype=np.float32)
    field[..., 0] = x / max(1.0, width - 1.0)
    field[..., 1] = y / max(1.0, height - 1.0)
    return field


def eval_vector(kind: str, image: np.ndarray, vector: np.ndarray, params: dict | None = None) -> np.ndarray:
    """Run a transform that takes a vector input (`displace`, `stmap`) through the public node API."""
    context = EvalContext(image.shape[1], image.shape[0])
    outputs = process_node(kind, {"input": image_value(image), "vector": vector_value(vector)}, params or {}, context)
    return outputs["output"].array


def test_shift_premultiplied_half_pixel_no_fringe_and_bounds():
    image = geometry_source()
    shifted = shift_premultiplied(image, 0.5, 0.0, order=1)

    reference = unpremultiply(ndimage.shift(premultiply(image), shift=(0.0, 0.5, 0.0), order=1,
                                            mode="constant", cval=0.0))
    np.testing.assert_allclose(shifted, reference, rtol=1e-4, atol=1e-5)

    # the transform node moves an image by that half pixel the very same way
    through_node = eval_image("transform", image, {"translate_x": 0.5, "translate_y": 0.0, "filter": "Bilinear"})
    np.testing.assert_allclose(through_node, shifted, rtol=0, atol=1e-6)

    # where the red half landed the colour is still straight red — it was never premultiplied twice
    landed = shifted[..., 3] > 0.999
    assert landed.any()
    np.testing.assert_allclose(shifted[..., :3][landed], np.tile(np.array([1.0, 0.0, 0.0], dtype=np.float32),
                                                                 (int(landed.sum()), 1)), rtol=1e-4, atol=1e-5)

    # the hidden green half contributes no colour anywhere it is not itself visible
    visible = shifted[..., 3] > 1e-4
    assert visible.any() and shifted[..., 1][visible].max() <= 1e-4

    # every unsafe alpha comes back with RGB exactly 0
    unsafe = ~safe_alpha(shifted[..., 3])
    np.testing.assert_array_equal(shifted[..., :3][unsafe], np.zeros((int(unsafe.sum()), 3)))

    # what moves out of frame is transparent RGB 0 — no wrap, no replicate
    far = shift_premultiplied(image, 2.75, 0.0, order=1)
    np.testing.assert_array_equal(far[:, :3], np.zeros((8, 3, 4)))
    assert far[:, 3:, 3].max() > 0.0


def test_sample_premultiplied_bilinear_bicubic_interpolates_straight_colour():
    source = pixels((1.0, 0.0, 0.0, 1.0), (0.0, 0.0, 1.0, 0.0))        # opaque red beside a hidden blue
    ys = np.zeros((1, 1), dtype=np.float32)
    for order in (1, 3):
        for position in (0.25, 0.5, 0.75):
            xs = np.full((1, 1), position, dtype=np.float32)
            sampled = sample_premultiplied(source, xs, ys, order=order)

            premultiplied = np.zeros((1, 1, 4), dtype=np.float32)
            for channel in range(4):
                premultiplied[0, 0, channel] = ndimage.map_coordinates(premultiply(source)[..., channel], [ys, xs],
                                                                       order=order, mode="constant",
                                                                       cval=0.0)[0, 0]
            np.testing.assert_allclose(sampled, unpremultiply(premultiplied), rtol=1e-4, atol=1e-5)

            # the hidden blue never reaches the straight RGB: red at every position, never purple
            np.testing.assert_allclose(sampled[..., :3], [[[1.0, 0.0, 0.0]]], rtol=0, atol=1e-6)
            straight_blue = ndimage.map_coordinates(source[..., 2], [ys, xs], order=order, mode="constant",
                                                    cval=0.0)[0, 0]
            assert straight_blue > 0.1                                  # what straight sampling would have given

    # bilinear alpha falls off linearly between the two pixels
    for position, alpha in ((0.25, 0.75), (0.5, 0.5), (0.75, 0.25)):
        xs = np.full((1, 1), position, dtype=np.float32)
        np.testing.assert_allclose(sample_premultiplied(source, xs, ys, 1)[0, 0, 3], alpha, rtol=0, atol=1e-6)

    # the plane API is untouched: a 2-D matte samples exactly as scipy has always sampled it
    plane = np.arange(16, dtype=np.float32).reshape(4, 4)
    py, px = np.mgrid[0:3, 0:3].astype(np.float32) + 0.5
    sampled_plane = ndimage.map_coordinates(plane, [py, px], order=1, mode="constant", cval=0.0)
    np.testing.assert_array_equal(sample_plane(plane, px, py, 1), sampled_plane)
    np.testing.assert_array_equal(_sample(plane, px, py, 1), sampled_plane)        # the node dispatcher agrees
    shifted_plane = ndimage.shift(plane, (0.0, 0.5), order=1, mode="constant", cval=0.0)
    np.testing.assert_array_equal(shift_plane(plane, 0.5, 0.0, 1), shifted_plane)
    np.testing.assert_array_equal(_shift(plane, 0.5, 0.0, 1), shifted_plane)


RESAMPLING_CASES = [
    ("transform-bilinear", "transform", {"translate_x": 0.5, "rotate": 15.0, "scale": 1.3,
                                         "filter": "Bilinear"}, None, (8, 8)),
    ("transform-bicubic", "transform", {"translate_x": -1.0, "rotate": -20.0, "scale": 0.85,
                                        "filter": "Bicubic"}, None, (8, 8)),
    ("transform-nearest", "transform", {"translate_x": 1.0, "translate_y": -1.0, "filter": "Nearest"},
     None, (8, 8)),
    ("corner-pin", "corner_pin", {"x0": 0.1, "y0": 0.05, "x1": 0.95, "y1": 0.0, "x2": 1.0, "y2": 0.9,
                                  "x3": 0.0, "y3": 1.0}, None, (8, 8)),
    ("shear", "shear", {"x": 0.2, "y": 0.1}, None, (8, 8)),
    ("twirl", "twirl", {"amount": 2.0, "radius": 0.5}, None, (8, 8)),
    ("ripple", "ripple", {"amplitude": 20.0, "wavelength": 80.0}, None, (8, 8)),
    ("polar", "polar", {}, None, (8, 8)),
    ("kaleidoscope", "kaleidoscope", {"segments": 6, "angle": 12.0}, None, (8, 8)),
    ("lens-distortion", "lens_distortion", {"k1": 0.2, "k2": 0.05}, None, (8, 8)),
    ("displace", "displace", {"amount": 1.0}, "right", (8, 8)),
    ("stmap", "stmap", {}, "identity", (8, 8)),
    ("offset-non-wrap", "offset_wrap", {"x": 1, "y": 0, "wrap": False}, None, (8, 8)),
    ("border-edge", "border_extend", {"left": 2, "right": 3, "top": 1, "bottom": 2, "mode": "Edge"},
     None, (11, 13)),
    ("border-wrap", "border_extend", {"left": 2, "right": 3, "top": 1, "bottom": 2, "mode": "Wrap"},
     None, (11, 13)),
    ("border-transparent", "border_extend", {"left": 2, "right": 3, "top": 1, "bottom": 2, "mode": "Transparent"},
     None, (11, 13)),
]


@pytest.mark.parametrize("name, kind, params, vector, shape", RESAMPLING_CASES,
                         ids=[case[0] for case in RESAMPLING_CASES])
def test_geometry_transforms_alpha_safe(name, kind, params, vector, shape):
    """Every resampling geometry keeps straight RGBA: hidden RGB never bleeds and unsafe alphas carry none."""
    image = geometry_source()
    if vector == "right":
        field = np.zeros((8, 8, 2), dtype=np.float32)
        field[..., 0] = 1.0
        out = eval_vector(kind, image, field, params)
    elif vector == "identity":
        out = eval_vector(kind, image, uv_grid(8, 8), params)
    else:
        out = eval_image(kind, image, params)

    assert out.shape == shape + (4,) and out.dtype == np.float32
    assert np.isfinite(out).all()

    unsafe = ~safe_alpha(out[..., 3])
    if not name.startswith("border-"):
        np.testing.assert_array_equal(out[..., :3][unsafe], np.zeros((int(unsafe.sum()), 3)))
    else:
        # WP3-3: integer border padding is a lossless straight copy, so hidden RGB may remain under
        # alpha 0; it must never become opaque or leak into a visible pixel.
        assert np.all(out[..., 3][unsafe] <= 1e-4)

    visible = out[..., 3] > 1e-4
    if visible.any():
        assert out[..., 1][visible].max() <= 1e-3              # the hidden green never becomes visible


def test_lossless_geometry_preserves_straight_rgba_and_hidden_rgb():
    """Flips, rolls and tiles interpolate nothing, so straight RGBA *and* hidden RGB travel with the pixel."""
    image = geometry_source()

    flips = {"Horizontal": (slice(None), slice(None, None, -1)), "Vertical": (slice(None, None, -1), slice(None)),
             "Both": (slice(None, None, -1), slice(None, None, -1))}
    for axis, index in flips.items():
        np.testing.assert_array_equal(eval_image("mirror", image, {"axis": axis}), image[index])

    for turns, expected in (("0°", image), ("90°", np.rot90(image, 1)), ("180°", np.rot90(image, 2)),
                            ("270°", np.rot90(image, 3))):
        out = eval_image("rotate90", image, {"turns": turns})
        np.testing.assert_array_equal(out, expected)
        assert out.shape == expected.shape                     # 90/270 swap the dimensions, 0/180 preserve them

    rolled = eval_image("offset_wrap", image, {"x": 1, "y": 0, "wrap": True})
    np.testing.assert_array_equal(rolled, np.roll(image, 1, axis=1))
    np.testing.assert_array_equal(rolled[0, 0], (0.0, 1.0, 0.0, 0.0))     # the hidden pixel kept its RGB

    np.testing.assert_array_equal(eval_image("tile", image, {"x": 2, "y": 1, "mirror": False}),
                                  np.tile(image, (1, 2, 1)))
    mirrored = eval_image("tile", image, {"x": 2, "y": 1, "mirror": True})
    assert mirrored.shape == (16, 32, 4)
    np.testing.assert_array_equal(np.unique(mirrored.reshape(-1, 4), axis=0),
                                  np.unique(image.reshape(-1, 4), axis=0))     # flipped, never recoloured


def test_border_extend_extends_premultiplied_colour():
    """WP3-3 supersedes premature padding: integer borders are lossless straight `np.pad` copies.

    Hidden RGB under alpha 0 travels with its pixel (alpha stays 0, so it never becomes visible);
    opaque pixels still match exact `edge` / `wrap` / zero padding.
    """
    image = geometry_source()
    pads = {"left": 2, "right": 3, "top": 1, "bottom": 2}     # the source lands at rows 1..9, cols 2..10
    padding = ((pads["top"], pads["bottom"]), (pads["left"], pads["right"]), (0, 0))

    for mode, expected in (("Edge", np.pad(image, padding, mode="edge")),
                           ("Wrap", np.pad(image, padding, mode="wrap")),
                           ("Transparent", np.pad(image, padding, mode="constant", constant_values=0.0))):
        out = eval_image("border_extend", image, {**pads, "mode": mode})
        assert out.shape == (11, 13, 4) and out.dtype == np.float32
        np.testing.assert_array_equal(out, expected)

    edge = eval_image("border_extend", image, {**pads, "mode": "Edge"})
    np.testing.assert_array_equal(edge[1:9, 6:10, 3], np.zeros((8, 4), dtype=np.float32))
    visible = edge[..., 3] > 1e-4
    assert visible.any() and edge[..., 1][visible].max() == 0.0  # hidden green never becomes visible
    transparent = eval_image("border_extend", image, {**pads, "mode": "Transparent"})
    np.testing.assert_array_equal(transparent[1:9, 2:10], image)
    border = np.ones((11, 13), dtype=bool)
    border[1:9, 2:10] = False
    np.testing.assert_array_equal(transparent[border], np.zeros((int(border.sum()), 4)))

    # an opaque image is padded exactly as straight per-channel padding would have padded it
    opaque = opaque_source(size=(6, 7))
    for mode, expected in (("Edge", np.pad(opaque, padding, mode="edge")),
                           ("Wrap", np.pad(opaque, padding, mode="wrap")),
                           ("Transparent", np.pad(opaque, padding, mode="constant", constant_values=0.0))):
        np.testing.assert_array_equal(eval_image("border_extend", opaque, {**pads, "mode": mode}), expected)


IDENTITY_CASES = [
    ("transform-nearest", "transform", {"translate_x": 0.0, "translate_y": 0.0, "rotate": 0.0, "scale": 1.0,
                                        "center_x": 0.5, "center_y": 0.5, "filter": "Nearest"}, None),
    ("transform-bilinear", "transform", {"translate_x": 0.0, "translate_y": 0.0, "rotate": 0.0, "scale": 1.0,
                                         "center_x": 0.5, "center_y": 0.5, "filter": "Bilinear"}, None),
    ("transform-bicubic", "transform", {"translate_x": 0.0, "translate_y": 0.0, "rotate": 0.0, "scale": 1.0,
                                        "center_x": 0.5, "center_y": 0.5, "filter": "Bicubic"}, None),
    ("shear", "shear", {"x": 0.0, "y": 0.0}, None),
    ("twirl", "twirl", {"amount": 0.0, "radius": 0.5}, None),
    ("ripple", "ripple", {"amplitude": 0.0, "wavelength": 80.0}, None),
    ("lens-distortion", "lens_distortion", {"k1": 0.0, "k2": 0.0}, None),
    ("displace", "displace", {"amount": 20.0}, "zero"),
    ("stmap", "stmap", {}, "identity"),
]
# `corner_pin` is deliberately absent: its default corners are the identity only up to the ~1e-16 noise of the
# SVD homography, which lands the leftmost source column a hair outside the frame.  That predates WP2-4 (the
# same 9 pixels mismatched before it) and is a geometry-accuracy issue, not an alpha one, so this task leaves
# it alone rather than change an opaque result.


@pytest.mark.parametrize("name, kind, params, vector", IDENTITY_CASES, ids=[case[0] for case in IDENTITY_CASES])
def test_identity_transforms_are_exact_or_near_exact(name, kind, params, vector):
    """An identity warp changes nothing — and on a source with hidden RGB it keeps the visible half intact."""
    image = opaque_source()
    if vector == "zero":
        field = np.zeros((12, 14, 2), dtype=np.float32)
    elif vector == "identity":
        field = uv_grid(12, 14)
    else:
        field = None
    out = eval_vector(kind, image, field, params) if field is not None else eval_image(kind, image, params)
    assert out.shape == image.shape
    np.testing.assert_allclose(out, image, rtol=0, atol=1e-6)

    fringe = geometry_source()
    warped = (eval_vector(kind, fringe, np.zeros((8, 8, 2), dtype=np.float32) if vector == "zero"
                          else uv_grid(8, 8), params) if vector else eval_image(kind, fringe, params))
    np.testing.assert_allclose(warped[:, :4], fringe[:, :4], rtol=0, atol=1e-5)        # the visible half survives
    np.testing.assert_allclose(warped[:, 4:, :3], np.zeros((8, 4, 3)), rtol=0, atol=1e-6)


def test_plane_and_fit_shape_helpers_unchanged():
    """Mattes and displacement maps stay plain 2-D planes; `_fit_shape` is still bilinear zoom + top-left fit."""
    plane = np.array([[0.0, 1.0], [2.0, 3.0]], dtype=np.float32)
    enlarged = _fit_shape(plane, 3, 3)
    np.testing.assert_array_equal(enlarged, ndimage.zoom(plane, (1.5, 1.5), order=1, mode="nearest"))
    np.testing.assert_array_equal(enlarged, [[0.0, 0.5, 1.0], [1.0, 1.5, 2.0], [2.0, 2.5, 3.0]])
    assert enlarged.dtype == np.float32 and enlarged.ndim == 2 and enlarged.shape == (3, 3)

    smaller = _fit_shape(np.arange(16, dtype=np.float32).reshape(4, 4), 2, 2)
    np.testing.assert_array_equal(smaller, ndimage.zoom(np.arange(16, dtype=np.float32).reshape(4, 4), (0.5, 0.5),
                                                        order=1, mode="nearest"))
    assert smaller.shape == (2, 2)
    np.testing.assert_array_equal(_resized(plane, 3, 3), enlarged)                     # the exported alias
    np.testing.assert_array_equal(_fit_shape(plane, 2, 2), plane)                      # already the right shape

    # a mask through the node API is resampled as a plane, never as an image
    matte = np.array([[0.0, 0.25], [0.75, 1.0]], dtype=np.float32)
    assert eval_mask("mask_blur", matte, {"radius": 0.0}).shape == matte.shape
    context = EvalContext(4, 4)
    np.testing.assert_array_equal(node_module.to_mask(image_value(opaque_source(size=(4, 4))), context),
                                  np.ones((4, 4), dtype=np.float32))


def test_average_shifts_is_premultiplied_end_to_end():
    """The motion smear averages premultiplied copies and unpremultiplies once, so hidden RGB stays hidden."""
    image = opaque_source(size=(10, 12))
    steps, length = 8, 20.0
    total = np.zeros_like(image)
    for step in range(steps):
        offset = (step - (steps - 1) / 2.0) / (steps - 1)
        total += ndimage.shift(premultiply(image), shift=(0.0, length * offset, 0.0), order=1, mode="constant",
                               cval=0.0)
    smeared = _average_shifts(image, length, 0.0, steps)
    np.testing.assert_allclose(smeared, unpremultiply(total / steps), rtol=1e-4, atol=1e-5)

    # the averaged alpha is the coverage the smear reached, and the colour is divided by it exactly once
    assert smeared[..., 3].min() >= 0.0 and smeared[..., 3].max() <= 1.0
    np.testing.assert_allclose(_average_shifts(image, 0.0, 0.0, steps), image, rtol=0, atol=1e-6)

    hidden = np.zeros((10, 12, 4), dtype=np.float32)
    hidden[5, 2] = (50.0, 50.0, 50.0, 0.0)
    smear = _average_shifts(hidden, length, 0.0, steps)
    np.testing.assert_allclose(smear[..., :3], np.zeros_like(smear[..., :3]), rtol=0, atol=1e-6)
    np.testing.assert_array_equal(smear[..., 3], np.zeros((10, 12), dtype=np.float32))


# --- WP2-3: spatial filters and morphology --------------------------------------------------------------------------
SPATIAL_FILTER_CASES = [
    ("box-blur", "box_blur", {"radius": 3}),
    ("median", "median", {"size": 5}),
    ("bilateral", "bilateral", {"sigma_color": 0.1, "sigma_space": 5}),
    ("defocus", "defocus", {"radius": 8, "focus": 10, "range": 5}),
    ("motion-blur", "motion_blur", {"length": 12, "angle": 0}),
    ("directional-blur", "directional_blur", {"length": 12, "angle": 90}),
    ("zoom-blur", "zoom_blur", {"amount": 0.3}),
    ("radial-blur", "radial_blur", {"amount": 20}),
    ("denoise", "denoise", {"strength": 0.5, "size": 3}),
    ("pixelate", "pixelate", {"size": 4}),
]


@pytest.mark.parametrize("kind,params", [(kind, params) for _, kind, params in SPATIAL_FILTER_CASES],
                         ids=[name for name, _, _ in SPATIAL_FILTER_CASES])
def test_spatial_filters_ignore_hidden_rgb(kind, params):
    """Every spatial filter premultiplies: hidden RGB under alpha 0 never colours a visible neighbour."""
    image = np.zeros((15, 17, 4), dtype=np.float32)
    image[2:13, 0:4] = (1.0, 0.0, 0.0, 1.0)          # opaque red region
    image[2:13, 4:8] = (50.0, 50.0, 50.0, 0.0)       # adjacent hidden bright RGB

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = eval_image(kind, image, params)

    assert not caught
    assert out.shape == image.shape and out.dtype == np.float32
    assert np.isfinite(out).all()
    alpha = out[..., 3]
    assert alpha.min() >= 0.0 and alpha.max() <= 1.0

    visible = alpha > 1e-6
    assert visible.any()
    rgb = out[..., :3]
    assert rgb[visible].min() >= 0.0 and rgb[visible].max() <= 2.0
    np.testing.assert_allclose(rgb[..., 1:3][visible], 0.0, rtol=0, atol=0.01)    # no hidden green/blue
    unsafe = alpha <= 1e-8
    np.testing.assert_array_equal(rgb[unsafe], np.zeros((int(unsafe.sum()), 3)))

    # The far right column was transparent-only and stays untouched transparent RGB 0.
    np.testing.assert_array_equal(alpha[:, -1], np.zeros(alpha.shape[0], dtype=np.float32))
    np.testing.assert_array_equal(rgb[:, -1], np.zeros((alpha.shape[0], 3), dtype=np.float32))

    # Zeroing the hidden RGB must not change the result at all.
    cleaned = image.copy()
    cleaned[..., :3][image[..., 3] <= 0.0] = 0.0
    np.testing.assert_allclose(out, eval_image(kind, cleaned, params), rtol=0, atol=1e-6)


def _morph_reference(premultiplied: np.ndarray, size: int, operation: str) -> np.ndarray:
    """Independent premultiplied-RGBA morphology reference for one operation."""
    kernel = (size, size, 1)
    if operation == "erode":
        return ndimage.minimum_filter(premultiplied, size=kernel, mode="nearest")
    if operation == "dilate":
        return ndimage.maximum_filter(premultiplied, size=kernel, mode="nearest")
    if operation == "open":
        eroded = ndimage.minimum_filter(premultiplied, size=kernel, mode="nearest")
        return ndimage.maximum_filter(eroded, size=kernel, mode="nearest")
    if operation == "close":
        dilated = ndimage.maximum_filter(premultiplied, size=kernel, mode="nearest")
        return ndimage.minimum_filter(dilated, size=kernel, mode="nearest")
    raise AssertionError(operation)


def _morphology_source() -> np.ndarray:
    image = np.zeros((7, 7, 4), dtype=np.float32)
    image[1, 1] = (1.0, 1.0, 1.0, 0.0)                       # hidden bright RGB under alpha 0
    image[2:5, 2:5] = (0.1, 0.8, 0.2, 1.0)                   # opaque block
    image[3, 2] = (0.8, 0.2, 0.1, 0.5)                       # semi-transparent coloured edge
    image[3, 1] = (1.0, 0.0, 0.0, 1.0)                       # opaque red next to transparent / semi edge
    return image


@pytest.mark.parametrize("kind", ["erode", "dilate", "open", "close"])
def test_morphology_operates_on_premultiplied_rgba(kind):
    """Erode / dilate / open / close filter all four premultiplied channels, then unpremultiply safely."""
    image = _morphology_source()
    premultiplied = premultiply(image)
    expected = unpremultiply(_morph_reference(premultiplied, 3, kind))

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = eval_image(kind, image, {"size": 3})

    assert not caught
    assert out.shape == image.shape and out.dtype == np.float32
    np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)
    assert out[..., :3].min() >= -1e-6 and out[..., :3].max() <= 1.0 + 1e-5

    # Colour and alpha both changed: the old alpha-only implementation is not the contract.
    legacy = image.copy()
    legacy_alpha = image[..., 3]
    if kind in ("erode", "open"):
        legacy_alpha = ndimage.minimum_filter(legacy_alpha, size=3, mode="nearest")
    if kind == "open":
        legacy_alpha = ndimage.maximum_filter(legacy_alpha, size=3, mode="nearest")
    if kind in ("dilate", "close"):
        legacy_alpha = ndimage.maximum_filter(legacy_alpha, size=3, mode="nearest")
    if kind == "close":
        legacy_alpha = ndimage.minimum_filter(legacy_alpha, size=3, mode="nearest")
    legacy[..., 3] = legacy_alpha
    assert not np.allclose(out, legacy, rtol=1e-5, atol=1e-6)

    unsafe = out[..., 3] <= 1e-8
    np.testing.assert_array_equal(out[..., :3][unsafe], np.zeros((int(unsafe.sum()), 3)))  # hidden RGB gone
    if kind == "erode":
        assert out[..., 3].sum() < image[..., 3].sum()
    elif kind == "dilate":
        assert out[..., 3].sum() > image[..., 3].sum()
    elif kind == "open":
        assert out[..., 3].sum() <= image[..., 3].sum() + 1e-6
        assert np.all(out[..., 3] <= image[..., 3] + 1e-6)
    else:
        assert out[..., 3].sum() >= image[..., 3].sum() - 1e-6
        assert np.all(out[..., 3] >= image[..., 3] - 1e-6)

    untouched = eval_image(kind, image, {"size": 0})
    assert np.array_equal(untouched, image)                  # size 0 is an exact no-op


def _top_left_fit(array: np.ndarray, height: int, width: int) -> np.ndarray:
    """Frozen pre-change `_fit_shape`: bilinear zoom, then top-left crop / zero pad."""
    array = np.asarray(array, dtype=np.float32)
    if array.shape != (height, width):
        zoom_y = height / max(1, array.shape[0])
        zoom_x = width / max(1, array.shape[1])
        if abs(zoom_y - 1.0) > 1e-6 or abs(zoom_x - 1.0) > 1e-6:
            array = ndimage.zoom(array, (zoom_y, zoom_x), order=1, mode="nearest")
        out = np.zeros((height, width), dtype=np.float32)
        h, w = min(height, array.shape[0]), min(width, array.shape[1])
        out[:h, :w] = array[:h, :w]
        array = out
    return np.asarray(array, dtype=np.float32)


def test_opaque_spatial_filter_regression():
    """Opaque inputs keep their pre-change numeric results for every migrated ordinary filter."""
    image = opaque_source(seed=23, size=(32, 40))
    height, width = image.shape[:2]

    box_radius = 3
    box_size = 2 * round(box_radius) + 1
    box_ref = np.stack([ndimage.uniform_filter(image[..., c], size=box_size, mode="nearest")
                        for c in range(4)], axis=-1)

    median_ref = np.stack([ndimage.median_filter(image[..., c], size=5, mode="nearest")
                           for c in range(4)], axis=-1)

    sigma_color, sigma_space = 0.1, 5
    bilateral_base = ndimage.gaussian_filter(image, sigma=(sigma_space / 3.0, sigma_space / 3.0, 0.0),
                                             mode="nearest")
    difference = np.mean((image[..., :3] - bilateral_base[..., :3]) ** 2, axis=-1)
    weight = np.exp(-difference / (2.0 * sigma_color * sigma_color))[..., None]
    bilateral_ref = bilateral_base * (1.0 - weight) + image * weight

    defocus_ref = ndimage.gaussian_filter(image, sigma=(8.0 / 3.0, 8.0 / 3.0, 0.0), mode="nearest")

    smoothed = np.stack([ndimage.median_filter(image[..., c], size=3, mode="nearest")
                         for c in range(4)], axis=-1)
    denoise_ref = image * 0.5 + smoothed * 0.5

    size = 4
    pixel_small = np.stack([ndimage.zoom(image[..., c], (1.0 / size, 1.0 / size), order=0)
                            for c in range(4)], axis=-1)
    pixel_small = np.stack([_top_left_fit(pixel_small[..., c], max(1, height // size), max(1, width // size))
                            for c in range(4)], axis=-1)
    pixel_ref = np.stack([_top_left_fit(pixel_small[..., c], height, width) for c in range(4)], axis=-1)

    length = 12.0
    angle = 0.0
    steps = max(2, min(64, int(abs(length)) + 2))
    motion_total = np.zeros_like(image)
    for step in range(steps):
        offset = (step - (steps - 1) / 2.0) / max(1, steps - 1)
        motion_total += ndimage.shift(premultiply(image),
                                      shift=(np.sin(np.radians(angle)) * length * offset,
                                             np.cos(np.radians(angle)) * length * offset, 0.0),
                                      order=1, mode="constant", cval=0.0)
    motion_ref = unpremultiply(motion_total / steps)

    cases = [
        ("box_blur", {"radius": box_radius}, box_ref, True),
        ("median", {"size": 5}, median_ref, True),
        ("bilateral", {"sigma_color": sigma_color, "sigma_space": sigma_space}, bilateral_ref, True),
        ("defocus", {"radius": 8, "focus": 10, "range": 5}, defocus_ref, True),
        ("denoise", {"strength": 0.5, "size": 3}, denoise_ref, True),
        ("pixelate", {"size": size}, pixel_ref, True),
        ("motion_blur", {"length": length, "angle": angle}, motion_ref, False),
    ]
    for kind, params, reference, alpha_is_one in cases:
        out = eval_image(kind, image, params)
        assert out.shape == image.shape and out.dtype == np.float32
        np.testing.assert_allclose(out, reference, rtol=1e-4, atol=1e-5)
        if alpha_is_one:
            np.testing.assert_allclose(out[..., 3], 1.0, rtol=0, atol=1e-6)

    for kind, params in [
        ("box_blur", {"radius": 0.0}), ("median", {"size": 0}), ("median", {"size": 1}),
        ("defocus", {"radius": 0.0}), ("denoise", {"strength": 0.0}), ("denoise", {"size": 0}),
        ("pixelate", {"size": 0}), ("pixelate", {"size": 1}), ("motion_blur", {"length": 0.0}),
        ("zoom_blur", {"amount": 0.0}), ("radial_blur", {"amount": 0.0}),
    ]:
        assert np.array_equal(eval_image(kind, image, params), image)


@pytest.mark.parametrize("kind,params", [
    ("motion_blur", {"length": 12, "angle": 0}),
    ("directional_blur", {"length": 12, "angle": 90}),
    ("zoom_blur", {"amount": 0.3}),
    ("radial_blur", {"amount": 20}),
], ids=["motion", "directional", "zoom", "radial"])
def test_average_shift_blurs_use_shared_alpha_shift_no_fringe(kind, params):
    """Average-shift blurs sum premultiplied copies, so edges fade to straight red, never dark or green."""
    image = np.zeros((24, 32, 4), dtype=np.float32)
    image[:, :16] = (1.0, 0.0, 0.0, 1.0)               # opaque red half
    image[:, 16:] = (1.0, 0.0, 0.0, 0.0)               # transparent straight red half
    image[:8, 24:] = (0.0, 1.0, 0.0, 0.0)              # hidden green under alpha 0

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = eval_image(kind, image, params)

    assert not caught
    assert out.shape == image.shape and out.dtype == np.float32
    assert np.isfinite(out).all()
    alpha = out[..., 3]
    assert alpha.min() >= 0.0 and alpha.max() <= 1.0

    visible = alpha > 0.01
    assert visible.any()
    assert out[..., 0][visible].min() >= 0.98
    np.testing.assert_allclose(out[..., 1:3][visible], 0.0, rtol=0, atol=1e-4)
    assert out[..., 1].max() <= 1e-4                   # hidden green never becomes visible anywhere
    unsafe = alpha <= 1e-8
    np.testing.assert_array_equal(out[..., :3][unsafe], np.zeros((int(unsafe.sum()), 3)))


def test_morphology_open_close_sequences_and_size_boundaries():
    """Open = erode→dilate and close = dilate→erode in premultiplied RGBA, including even kernel sizes."""
    rng = np.random.default_rng(17)
    image = np.empty((9, 11, 4), dtype=np.float32)
    image[..., :3] = rng.random((9, 11, 3), dtype=np.float32)
    image[..., 3] = rng.random((9, 11), dtype=np.float32)
    image[2:6, 3:8, 3] = 1.0
    image[4, 5] = (0.8, 0.2, 0.1, 0.5)
    image[0, 0] = (50.0, 50.0, 50.0, 0.0)              # hidden bright RGB
    premultiplied = premultiply(image)

    for size in (1, 2, 3):
        for kind in ("open", "close"):
            reference = unpremultiply(_morph_reference(premultiplied, size, kind))
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                out = eval_image(kind, image, {"size": size})
            assert not caught
            assert out.shape == image.shape and out.dtype == np.float32
            np.testing.assert_allclose(out, reference, rtol=1e-5, atol=1e-6)

        # The two-step node sequence agrees with the single open / close node.
        opened = eval_image("open", image, {"size": size})
        closed = eval_image("close", image, {"size": size})
        np.testing.assert_allclose(
            opened, eval_image("dilate", eval_image("erode", image, {"size": size}), {"size": size}),
            rtol=1e-4, atol=1e-5)
        np.testing.assert_allclose(
            closed, eval_image("erode", eval_image("dilate", image, {"size": size}), {"size": size}),
            rtol=1e-4, atol=1e-5)


# --- WP2-5: W3C-style blend and compositing equations -----------------------------------------------------
def eval_processor(kind: str, inputs: dict, params: dict | None = None) -> dict[str, np.ndarray]:
    """Run one processor with arbitrary typed sockets and return its outputs as plain arrays."""
    reference = next(value.array for value in inputs.values() if value is not None)
    height, width = reference.shape[:2]
    outputs = process_node(kind, inputs, params or {}, EvalContext(width, height))
    return {key: value.array for key, value in outputs.items()}


def ref_blend(mode: str, Cb, Cs):
    """Independent float64 straight-colour reference for the pinned W3C blend table."""
    Cb = np.asarray(Cb, dtype=np.float64)
    Cs = np.asarray(Cs, dtype=np.float64)
    mode = mode.lower()
    if mode == "over":
        return Cs.copy()
    if mode == "add":
        return Cs + Cb
    if mode == "subtract":
        return Cb - Cs
    if mode == "multiply":
        return Cs * Cb
    if mode == "screen":
        return 1.0 - (1.0 - Cs) * (1.0 - Cb)
    if mode == "overlay":
        return np.where(Cb <= 0.5, 2.0 * Cb * Cs, 1.0 - 2.0 * (1.0 - Cb) * (1.0 - Cs))
    if mode == "soft light":
        return np.where(Cs <= 0.5, Cb - (1.0 - 2.0 * Cs) * Cb * (1.0 - Cb),
                        Cb + (2.0 * Cs - 1.0) * (np.sqrt(np.maximum(Cb, 0.0)) - Cb))
    if mode == "hard light":
        return np.where(Cs <= 0.5, 2.0 * Cs * Cb, 1.0 - 2.0 * (1.0 - Cs) * (1.0 - Cb))
    if mode == "difference":
        return np.abs(Cs - Cb)
    if mode == "exclusion":
        return Cs + Cb - 2.0 * Cs * Cb
    if mode == "min":
        return np.minimum(Cs, Cb)
    if mode == "max":
        return np.maximum(Cs, Cb)
    if mode == "divide":
        divisor = np.where(np.abs(Cb) > 1e-8, Cb, 1e-8)
        return Cs / divisor
    if mode == "colour dodge":
        divisor = np.where(1.0 - Cs > 1e-8, 1.0 - Cs, 1e-8)
        return np.where(Cs >= 1.0, 1.0, np.minimum(1.0, Cb / divisor))
    if mode == "colour burn":
        divisor = np.where(Cs > 1e-8, Cs, 1e-8)
        return np.where(Cs <= 0.0, 0.0, 1.0 - np.minimum(1.0, (1.0 - Cb) / divisor))
    return Cs.copy()


def ref_composite(Cb, ab, Cs, as0, mode, factor=1.0, mask=None):
    """Independent float64 reference for the pinned premultiplied source-over equation."""
    Cb = np.asarray(Cb, dtype=np.float64)
    Cs = np.asarray(Cs, dtype=np.float64)
    ab = np.asarray(ab, dtype=np.float64)
    as0 = np.asarray(as0, dtype=np.float64)
    source_alpha = as0 * float(factor)
    if mask is not None:
        source_alpha = source_alpha * np.clip(np.asarray(mask, dtype=np.float64), 0.0, 1.0)
    blend = ref_blend(mode, Cb, Cs)
    ab_c = ab[..., None] if ab.ndim < Cb.ndim else ab
    as_c = source_alpha[..., None] if source_alpha.ndim < Cb.ndim else source_alpha
    co = (as_c * (1.0 - ab_c) * Cs + as_c * ab_c * blend + (1.0 - as_c) * ab_c * Cb)
    ao_raw = source_alpha + ab * (1.0 - source_alpha)
    safe = np.isfinite(ao_raw) & (ao_raw > ALPHA_EPSILON)
    divisor = np.where(safe, ao_raw, 1.0)[..., None]
    rgb = np.where(safe[..., None], co / divisor, 0.0)
    alpha = np.clip(ao_raw, 0.0, 1.0)
    return np.concatenate([rgb, alpha[..., None]], axis=-1)


@pytest.mark.parametrize("mode", BLEND_MODES)
def test_every_blend_mode_matches_straight_alpha_reference(mode):
    alpha_pairs = ((1.0, 1.0), (0.5, 1.0), (1.0, 0.5), (0.5, 0.5), (0.0, 1.0), (1.0, 0.0), (0.25, 0.75))
    color_pairs = (((0.2, 0.4, 0.6), (0.7, 0.3, 0.1)), ((0.0, 0.5, 1.0), (1.0, 0.5, 0.0)))
    backgrounds, foregrounds = [], []
    for ab, as0 in alpha_pairs:
        for Cb, Cs in color_pairs:
            backgrounds.append((*Cb, ab))
            foregrounds.append((*Cs, as0))
    if mode in ("Divide", "Colour Dodge", "Colour Burn"):
        for Cb in (0.0, 1.0):
            for Cs in (0.0, 1.0):
                for ab, as0 in ((1.0, 1.0), (0.5, 0.75)):
                    backgrounds.append((Cb, Cb, Cb, ab))
                    foregrounds.append((Cs, Cs, Cs, as0))
    bg = np.array(backgrounds, dtype=np.float32).reshape(1, -1, 4)
    fg = np.array(foregrounds, dtype=np.float32).reshape(1, -1, 4)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = eval_processor("mix", {"fg": image_value(fg), "bg": image_value(bg)},
                             {"blend": mode, "factor": 1.0})["output"]
    assert not caught
    expected = ref_composite(bg[..., :3].astype(np.float64), bg[..., 3].astype(np.float64),
                             fg[..., :3].astype(np.float64), fg[..., 3].astype(np.float64), mode)
    assert out.dtype == np.float32 and out.shape == expected.shape
    assert np.isfinite(out).all()
    np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)
    zero_alpha = out[..., 3] == 0.0
    if zero_alpha.any():
        np.testing.assert_array_equal(out[..., :3][zero_alpha], 0.0)

    # A 2×2 tile of identical pixels is evaluated pointwise to the same value everywhere.
    tile_fg = np.broadcast_to(fg[:, :1], (2, 2, 4)).copy()
    tile_bg = np.broadcast_to(bg[:, :1], (2, 2, 4)).copy()
    tiled = eval_processor("mix", {"fg": image_value(tile_fg), "bg": image_value(tile_bg)},
                           {"blend": mode, "factor": 1.0})["output"]
    tile_expected = ref_composite(tile_bg[..., :3].astype(np.float64), tile_bg[..., 3].astype(np.float64),
                                  tile_fg[..., :3].astype(np.float64), tile_fg[..., 3].astype(np.float64), mode)
    np.testing.assert_allclose(tiled, tile_expected, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(tiled, np.broadcast_to(tile_expected[0, 0], tiled.shape), rtol=1e-5, atol=1e-6)


def test_blend_edge_values_use_pinned_guards():
    cases = {
        "Divide": [(0.0, 0.5), (1e-9, 0.5), (-1e-9, 0.5), (1e-8, 0.5), (-2e-8, 0.5), (1.0, 1.0), (-1.0, 1.0)],
        "Colour Dodge": [(0.5, 1.0), (0.0, 1.0), (0.5, 1.0 - 1e-9), (0.0, 1.0 - 1e-9), (-0.25, 1.0 - 1e-9),
                         (0.5, 0.0), (1.0, 0.0), (0.75, 1.0)],
        "Colour Burn": [(0.25, 0.0), (0.75, -1.0), (1.0, 1e-9), (0.0, 1e-9), (0.5, 1e-9), (0.0, 0.5), (1.0, 0.5)],
    }
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for mode, pairs in cases.items():
            Cb = np.array([row[0] for row in pairs], dtype=np.float32).reshape(1, -1)
            Cs = np.array([row[1] for row in pairs], dtype=np.float32).reshape(1, -1)
            fg = np.concatenate([np.repeat(Cs[..., None], 3, axis=-1),
                                 np.ones((1, len(pairs), 1), dtype=np.float32)], axis=-1)
            bg = np.concatenate([np.repeat(Cb[..., None], 3, axis=-1),
                                 np.ones((1, len(pairs), 1), dtype=np.float32)], axis=-1)
            out = eval_processor("mix", {"fg": image_value(fg), "bg": image_value(bg)},
                                 {"blend": mode, "factor": 1.0})["output"]
            expected = ref_composite(bg[..., :3].astype(np.float64), bg[..., 3].astype(np.float64),
                                     fg[..., :3].astype(np.float64), fg[..., 3].astype(np.float64), mode)
            assert np.isfinite(out).all() and out.dtype == np.float32
            np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)

            # The raw helper keeps float64 guard precision when called with float64 inputs.
            wanted = ref_blend(mode, Cb.astype(np.float64), Cs.astype(np.float64))
            got = _blend_rgb(Cs.astype(np.float64), Cb.astype(np.float64), mode)
            np.testing.assert_allclose(got, wanted, rtol=1e-12, atol=1e-15)
            assert np.isfinite(got).all()
    assert not caught


@pytest.mark.parametrize("mode", BLEND_MODES)
def test_transparent_background_hidden_rgb_does_not_bleed(mode):
    bg = solid((0.0, 50.0, 0.0, 0.0))
    for fg_alpha in (0.5, 1.0):
        fg = solid((0.7, 0.3, 0.1, fg_alpha))
        out = eval_processor("mix", {"fg": image_value(fg), "bg": image_value(bg)},
                             {"blend": mode, "factor": 1.0})["output"]
        expected = ref_composite(bg[..., :3].astype(np.float64), bg[..., 3].astype(np.float64),
                                 fg[..., :3].astype(np.float64), fg[..., 3].astype(np.float64), mode)
        assert out.dtype == np.float32 and np.isfinite(out).all()
        np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)
        assert out[0, 0, 1] < 1.0                                 # the hidden 50.0 green never appears
        assert out[0, 0, 3] == pytest.approx(fg_alpha, abs=1e-6)

    both_clear = eval_processor(
        "mix", {"fg": image_value(solid((0.7, 0.3, 0.1, 0.0))), "bg": image_value(bg)},
        {"blend": mode, "factor": 1.0})["output"]
    np.testing.assert_array_equal(both_clear[..., :3], 0.0)
    assert both_clear[0, 0, 3] == 0.0


def test_mix_factor_and_mask_scale_source_alpha():
    fg = np.array([[[50.0, 50.0, 50.0, 0.8],
                    [0.7, 0.3, 0.1, 0.8],
                    [0.7, 0.3, 0.1, 0.8]]], dtype=np.float32)
    bg = np.broadcast_to(np.array([0.2, 0.4, 0.6, 0.4], dtype=np.float32), (1, 3, 4)).copy()
    mask = np.array([[0.0, 0.25, 1.0]], dtype=np.float32)

    out = eval_processor("mix", {"fg": image_value(fg), "bg": image_value(bg), "mask": mask_value(mask)},
                         {"blend": "Multiply", "factor": 0.5})["output"]
    expected = ref_composite(bg[..., :3].astype(np.float64), bg[..., 3].astype(np.float64),
                             fg[..., :3].astype(np.float64), fg[..., 3].astype(np.float64),
                             "Multiply", factor=0.5, mask=mask.astype(np.float64))
    assert out.dtype == np.float32 and np.isfinite(out).all()
    np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(out[0, 0], bg[0, 0], rtol=0, atol=1e-6)     # masked-out ignores hidden fg RGB

    factor_only = eval_processor("mix", {"fg": image_value(fg), "bg": image_value(bg)},
                                 {"blend": "Multiply", "factor": 0.5})["output"]
    expected_factor = ref_composite(bg[..., :3].astype(np.float64), bg[..., 3].astype(np.float64),
                                    fg[..., :3].astype(np.float64), fg[..., 3].astype(np.float64),
                                    "Multiply", factor=0.5)
    np.testing.assert_allclose(factor_only, expected_factor, rtol=1e-5, atol=1e-6)

    over = eval_processor("alpha_over", {"fg": image_value(fg), "bg": image_value(bg)},
                          {"factor": 0.5})["output"]
    expected_over = ref_composite(bg[..., :3].astype(np.float64), bg[..., 3].astype(np.float64),
                                  fg[..., :3].astype(np.float64), fg[..., 3].astype(np.float64),
                                  "Over", factor=0.5)
    np.testing.assert_allclose(over, expected_over, rtol=1e-5, atol=1e-6)

    # alpha_under deliberately feeds the background in as the source over the foreground backdrop.
    fg_colour = np.broadcast_to(np.array([0.9, 0.1, 0.2, 0.7], dtype=np.float32), (1, 3, 4)).copy()
    bg_colour = np.broadcast_to(np.array([0.1, 0.2, 0.8, 0.5], dtype=np.float32), (1, 3, 4)).copy()
    under = eval_processor("alpha_under",
                           {"fg": image_value(fg_colour), "bg": image_value(bg_colour), "mask": mask_value(mask)},
                           {"factor": 0.5})["output"]
    expected_under = ref_composite(fg_colour[..., :3].astype(np.float64), fg_colour[..., 3].astype(np.float64),
                                   bg_colour[..., :3].astype(np.float64), bg_colour[..., 3].astype(np.float64),
                                   "Over", factor=0.5, mask=mask.astype(np.float64))
    np.testing.assert_allclose(under, expected_under, rtol=1e-5, atol=1e-6)
    swapped = ref_composite(bg_colour[..., :3].astype(np.float64), bg_colour[..., 3].astype(np.float64),
                            fg_colour[..., :3].astype(np.float64), fg_colour[..., 3].astype(np.float64),
                            "Over", factor=0.5, mask=mask.astype(np.float64))
    assert np.abs(under - swapped).max() > 1e-3


def test_opaque_mix_and_over_unchanged():
    fg = opaque_source(seed=21)
    bg = opaque_source(seed=22)
    for mode in BLEND_MODES:
        out = eval_processor("mix", {"fg": image_value(fg), "bg": image_value(bg)},
                             {"blend": mode, "factor": 1.0})["output"]
        expected = ref_blend(mode, bg[..., :3].astype(np.float64), fg[..., :3].astype(np.float64))
        assert out.dtype == np.float32 and np.isfinite(out).all()
        np.testing.assert_allclose(out[..., :3], expected, rtol=1e-5, atol=1e-6)
        np.testing.assert_allclose(out[..., 3], 1.0, rtol=0, atol=1e-6)

    over = _over(fg, bg)
    np.testing.assert_allclose(over[..., :3], fg[..., :3], rtol=0, atol=1e-6)
    np.testing.assert_allclose(over[..., 3], 1.0, rtol=0, atol=1e-6)
    alpha_over = eval_processor("alpha_over", {"fg": image_value(fg), "bg": image_value(bg)}, {})["output"]
    np.testing.assert_allclose(alpha_over, over, rtol=1e-5, atol=1e-6)

    # Semi-transparent alpha_over / alpha_under follow the pinned equations.
    fg_s = solid((0.8, 0.2, 0.1, 0.6), size=(4, 5))
    bg_s = solid((0.1, 0.3, 0.9, 0.4), size=(4, 5))
    expected_over = ref_composite(bg_s[..., :3].astype(np.float64), bg_s[..., 3].astype(np.float64),
                                  fg_s[..., :3].astype(np.float64), fg_s[..., 3].astype(np.float64), "Over")
    semi_over = eval_processor("alpha_over", {"fg": image_value(fg_s), "bg": image_value(bg_s)}, {})["output"]
    np.testing.assert_allclose(semi_over, expected_over, rtol=1e-5, atol=1e-6)
    expected_under = ref_composite(fg_s[..., :3].astype(np.float64), fg_s[..., 3].astype(np.float64),
                                   bg_s[..., :3].astype(np.float64), bg_s[..., 3].astype(np.float64), "Over")
    semi_under = eval_processor("alpha_under", {"fg": image_value(fg_s), "bg": image_value(bg_s)}, {})["output"]
    np.testing.assert_allclose(semi_under, expected_under, rtol=1e-5, atol=1e-6)

    unknown = eval_processor("mix", {"fg": image_value(fg_s), "bg": image_value(bg_s)},
                             {"blend": "not a real blend", "factor": 1.0})["output"]
    legacy_over = eval_processor("mix", {"fg": image_value(fg_s), "bg": image_value(bg_s)},
                                 {"blend": "Over", "factor": 1.0})["output"]
    np.testing.assert_allclose(unknown, legacy_over, rtol=1e-5, atol=1e-6)


def test_premultiply_unpremultiply_nodes_use_shared_semantics():
    image = pixels((0.8, 0.4, 0.2, 0.5))
    prem = eval_image("premultiply", image)
    assert prem.dtype == np.float32 and prem.shape == image.shape
    np.testing.assert_allclose(prem[..., :3], [[[0.4, 0.2, 0.1]]], rtol=0, atol=1e-6)
    assert bits(prem[..., 3])[0, 0] == bits(image[..., 3])[0, 0]

    restored = eval_image("unpremultiply", prem)
    assert restored.dtype == np.float32
    np.testing.assert_allclose(restored, image, rtol=1e-6, atol=1e-6)
    assert bits(restored[..., 3])[0, 0] == bits(image[..., 3])[0, 0]

    cleared = eval_image("unpremultiply", pixels((0.8, 0.4, 0.2, 0.0)))
    np.testing.assert_array_equal(cleared[..., :3], 0.0)
    assert cleared[0, 0, 3] == 0.0

    unsafe = pixels((0.8, 0.4, 0.2, -0.5), (0.8, 0.4, 0.2, np.nan), (0.8, 0.4, 0.2, np.inf),
                    (0.8, 0.4, 0.2, 5e-9))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = eval_image("unpremultiply", unsafe)
    assert not caught
    assert out.dtype == np.float32 and np.isfinite(out[..., :3]).all()
    np.testing.assert_array_equal(out[..., :3], 0.0)
    np.testing.assert_array_equal(bits(out[..., 3]), bits(unsafe[..., 3]))


def test_key_mix_drop_shadow_stroke_texture_overlay_and_premultiplied_merge():
    # key_mix == mix with factor 1 and a mask; mask 0 gives the background, 1 gives fg over bg.
    fg = np.array([[[0.8, 0.3, 0.1, 1.0], [0.8, 0.3, 0.1, 1.0], [0.8, 0.3, 0.1, 1.0]]], dtype=np.float32)
    bg = solid((0.2, 0.4, 0.6, 1.0), size=(1, 3))
    mask = np.array([[0.0, 0.5, 1.0]], dtype=np.float32)
    keyed = eval_processor("key_mix", {"fg": image_value(fg), "bg": image_value(bg), "mask": mask_value(mask)}, {})["output"]
    mixed = eval_processor("mix", {"fg": image_value(fg), "bg": image_value(bg), "mask": mask_value(mask)},
                           {"blend": "Over", "factor": 1.0})["output"]
    np.testing.assert_allclose(keyed, mixed, rtol=1e-6, atol=1e-6)
    expected_key = ref_composite(bg[..., :3].astype(np.float64), bg[..., 3].astype(np.float64),
                                 fg[..., :3].astype(np.float64), fg[..., 3].astype(np.float64),
                                 "Over", factor=1.0, mask=mask.astype(np.float64))
    np.testing.assert_allclose(keyed, expected_key, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(keyed[0, 0], bg[0, 0], rtol=0, atol=1e-6)
    np.testing.assert_allclose(keyed[0, 2], fg[0, 2], rtol=0, atol=1e-6)

    # drop_shadow: shifted/blurred matte alpha × opacity, black shadow, original image over it.
    image = np.zeros((9, 11, 4), dtype=np.float32)
    image[3:6, 4:7] = (1.0, 0.2, 0.1, 1.0)
    image[7, 9] = (0.0, 50.0, 0.0, 0.0)
    shadow_params = {"offset_x": 2.0, "offset_y": 1.0, "blur": 6.0, "opacity": 0.7}
    shadow_out = eval_processor("drop_shadow", {"input": image_value(image)}, shadow_params)["output"]
    shifted = ndimage.shift(image[..., 3], shift=(1.0, 2.0), order=1, mode="constant", cval=0.0).astype(np.float32)
    blurred = ndimage.gaussian_filter(shifted, sigma=max(1e-4, 6.0 / 3.0), mode="nearest").astype(np.float32)
    shadow_alpha = (np.clip(blurred, 0.0, 1.0) * np.float32(0.7)).astype(np.float32)
    shadow_expected = ref_composite(np.zeros_like(image[..., :3], dtype=np.float64),
                                    shadow_alpha.astype(np.float64),
                                    image[..., :3].astype(np.float64), image[..., 3].astype(np.float64), "Over")
    assert shadow_out.dtype == np.float32 and np.isfinite(shadow_out).all()
    np.testing.assert_allclose(shadow_out, shadow_expected, rtol=1e-5, atol=1e-6)
    clean_image = image.copy()
    clean_image[7, 9, :3] = 0.0
    clean_out = eval_processor("drop_shadow", {"input": image_value(clean_image)}, shadow_params)["output"]
    np.testing.assert_allclose(shadow_out, clean_out, rtol=0, atol=1e-6)
    unsafe_shadow = shadow_out[..., 3] <= 1e-8
    if unsafe_shadow.any():
        np.testing.assert_array_equal(shadow_out[..., :3][unsafe_shadow], 0.0)

    # stroke: linearised colour, ring composited with the shared straight-alpha over helper.
    stroke_image = np.zeros((5, 5, 4), dtype=np.float32)
    stroke_mask = np.zeros((5, 5), dtype=np.float32)
    stroke_mask[2, 2] = 1.0
    linear_colour = decode_colour_param("#808080")[:3]
    grey_stroke = eval_processor("stroke", {"input": image_value(stroke_image), "mask": mask_value(stroke_mask)},
                                 {"width": 1, "color": "#808080"})["output"]
    assert grey_stroke.dtype == np.float32
    np.testing.assert_allclose(grey_stroke[2, 1, :3], linear_colour, rtol=0, atol=1e-4)
    assert grey_stroke[2, 1, 3] == pytest.approx(1.0, abs=1e-5)
    np.testing.assert_array_equal(grey_stroke[..., :3][grey_stroke[..., 3] <= 1e-8], 0.0)

    fringe = np.zeros((9, 11, 4), dtype=np.float32)
    fringe[3:7, 3:7] = (1.0, 0.0, 0.0, 1.0)
    fringe[7, 7] = (0.0, 50.0, 0.0, 0.0)
    stroke_colour = decode_colour_param("#ff0000")[:3]
    stroke_params = {"width": 2, "color": "#ff0000"}
    fringe_out = eval_processor("stroke", {"input": image_value(fringe)}, stroke_params)["output"]
    matte = fringe[..., 3]
    ring = np.clip(ndimage.maximum_filter(matte, size=2 * 2 + 1, mode="nearest") - matte, 0.0, 1.0)
    fringe_expected = ref_composite(fringe[..., :3].astype(np.float64), fringe[..., 3].astype(np.float64),
                                    stroke_colour.astype(np.float64).reshape(1, 1, 3),
                                    ring.astype(np.float64), "Over")
    np.testing.assert_allclose(fringe_out, fringe_expected, rtol=1e-5, atol=1e-6)
    visible = fringe_out[..., 3] > 1e-6
    assert fringe_out[..., 1][visible].max() <= 1e-3
    np.testing.assert_array_equal(fringe_out[..., :3][fringe_out[..., 3] <= 1e-8], 0.0)

    # texture_overlay is exactly mix with the texture as foreground over the image.
    texture = opaque_source(seed=31, size=(6, 7))
    base = opaque_source(seed=32, size=(6, 7))
    texture_mask = np.linspace(0.0, 1.0, 42, dtype=np.float32).reshape(6, 7)
    for mode in ("Overlay", "Multiply", "Screen", "Soft Light"):
        overlay = eval_processor("texture_overlay",
                                 {"input": image_value(base), "texture": image_value(texture),
                                  "mask": mask_value(texture_mask)},
                                 {"mode": mode, "factor": 0.6})["output"]
        direct = eval_processor("mix",
                                {"fg": image_value(texture), "bg": image_value(base),
                                 "mask": mask_value(texture_mask)},
                                {"blend": mode, "factor": 0.6})["output"]
        np.testing.assert_allclose(overlay, direct, rtol=1e-5, atol=1e-6)

    # premultiplied_merge is the explicit pointwise premultiply node (no composite double premultiply).
    prem_image = pixels((0.8, 0.4, 0.2, 0.5), (0.2, 0.6, 0.9, 0.25))
    prem_bg = solid((0.1, 0.9, 0.3, 1.0), size=(1, 2))
    prem_out = eval_processor("premultiplied_merge",
                              {"fg": image_value(prem_image), "bg": image_value(prem_bg)},
                              {"factor": 1.0})["output"]
    expected_prem = premultiply(prem_image)
    assert prem_out.dtype == np.float32 and prem_out.shape == prem_image.shape
    np.testing.assert_allclose(prem_out[..., :3], expected_prem[..., :3], rtol=1e-6, atol=1e-6)
    np.testing.assert_array_equal(bits(prem_out[..., 3]), bits(prem_image[..., 3]))

    # difference: absolute RGB channel difference × gain; first input alpha; unsafe RGB zeroed.
    diff_a = pixels((0.8, 0.4, 0.2, 1.0), (0.6, 0.3, 0.1, 0.5), (50.0, 5.0, 90.0, 0.0))
    diff_b = pixels((0.2, 0.4, 0.6, 1.0), (0.1, 0.2, 0.4, 0.25), (0.1, 0.2, 0.3, 1.0))
    diff_out = eval_processor("difference", {"a": image_value(diff_a), "b": image_value(diff_b)},
                              {"gain": 1.5})["output"]
    diff_expected = diff_a.copy()
    diff_expected[..., :3] = np.abs(diff_a[..., :3] - diff_b[..., :3]) * np.float32(1.5)
    diff_expected[..., :3] = np.where(safe_alpha(diff_expected[..., 3])[..., None],
                                      diff_expected[..., :3], 0.0)
    assert diff_out.dtype == np.float32 and np.isfinite(diff_out).all()
    np.testing.assert_allclose(diff_out, diff_expected, rtol=1e-5, atol=1e-6)
    np.testing.assert_array_equal(diff_out[0, 2, :3], 0.0)

    # dissolve: premultiplied linear interpolation, then safe unpremultiply (hidden RGB cannot bleed).
    dis_a = pixels((0.8, 0.2, 0.1, 1.0), (0.0, 50.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0))
    dis_b = pixels((0.1, 0.2, 0.8, 1.0), (0.1, 0.2, 0.8, 1.0), (0.4, 0.5, 0.6, 0.0))
    dis_factor = 0.35
    dis_out = eval_processor("dissolve", {"a": image_value(dis_a), "b": image_value(dis_b)},
                             {"factor": dis_factor})["output"]
    co = (dis_a[..., :3].astype(np.float64) * dis_a[..., 3:4].astype(np.float64) * (1.0 - dis_factor)
          + dis_b[..., :3].astype(np.float64) * dis_b[..., 3:4].astype(np.float64) * dis_factor)
    ao = dis_a[..., 3].astype(np.float64) * (1.0 - dis_factor) + dis_b[..., 3].astype(np.float64) * dis_factor
    dis_safe = np.isfinite(ao) & (ao > ALPHA_EPSILON)
    dis_rgb = np.where(dis_safe[..., None], co / np.where(dis_safe, ao, 1.0)[..., None], 0.0)
    dis_expected = np.concatenate([dis_rgb, ao[..., None]], axis=-1).astype(np.float32)
    assert dis_out.dtype == np.float32 and np.isfinite(dis_out).all()
    np.testing.assert_allclose(dis_out, dis_expected, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(dis_out[0, 1, :3], dis_b[0, 1, :3], rtol=1e-5, atol=1e-6)  # no green from hidden a
    np.testing.assert_array_equal(dis_out[0, 2, :3], 0.0)

    # light_wrap: shared blurred background weighted by inverse foreground alpha, hidden RGB excluded.
    lw_fg = np.zeros((8, 9, 4), dtype=np.float32)
    lw_fg[2:5, 2:5] = (1.0, 0.0, 0.0, 1.0)
    lw_fg[1, 1] = (0.0, 50.0, 0.0, 0.0)
    lw_bg = np.zeros((8, 9, 4), dtype=np.float32)
    lw_bg[4:8, 5:9] = (0.0, 0.0, 1.0, 1.0)
    lw_bg[0, 0] = (0.0, 50.0, 0.0, 0.0)
    lw_mask = np.linspace(0.0, 1.0, 72, dtype=np.float32).reshape(8, 9)
    lw_params = {"radius": 9.0, "intensity": 0.6}
    lw_out = eval_processor("light_wrap",
                            {"fg": image_value(lw_fg), "bg": image_value(lw_bg), "mask": mask_value(lw_mask)},
                            lw_params)["output"]
    wrap = frozen_blur(lw_bg, max(0.1, 9.0 / 3.0))
    edge = (1.0 - np.clip(lw_fg[..., 3], 0.0, 1.0)) * (1.0 - lw_mask)
    lw_expected = lw_fg.copy()
    lw_expected[..., :3] += wrap[..., :3] * edge[..., None] * np.float32(0.6)
    lw_expected[..., :3] = np.where(safe_alpha(lw_fg[..., 3])[..., None], lw_expected[..., :3], 0.0)
    assert lw_out.dtype == np.float32 and np.isfinite(lw_out).all()
    np.testing.assert_allclose(lw_out, lw_expected, rtol=1e-4, atol=1e-5)
    lw_visible = lw_out[..., 3] > 1e-6
    assert lw_visible.any()
    assert lw_out[..., 1][lw_visible].max() <= 1e-3
    np.testing.assert_array_equal(lw_out[..., :3][lw_out[..., 3] <= 1e-8], 0.0)


def test_alpha_matte_mask_key_paths_keep_hidden_rgb_out():
    image = np.zeros((9, 11, 4), dtype=np.float32)
    image[3:6, 3:6] = (1.0, 0.0, 0.0, 1.0)
    image[6, 6] = (0.0, 50.0, 0.0, 0.0)
    mask = np.ones((9, 11), dtype=np.float32) * 0.7

    def check_image(out: np.ndarray) -> None:
        assert out.dtype == np.float32 and out.shape == image.shape and np.isfinite(out).all()
        visible = out[..., 3] > 1e-6
        assert visible.any()
        assert out[..., 1][visible].max() <= 1e-3
        hidden = out[..., 3] <= 1e-8
        if hidden.any():
            np.testing.assert_array_equal(out[..., :3][hidden], 0.0)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        luma = eval_processor("luma_key", {"input": image_value(image)}, {})
        check_image(luma["output"])
        assert luma["matte"].shape == image.shape[:2] and luma["matte"].dtype == np.float32
        assert np.isfinite(luma["matte"]).all()

        chroma = eval_processor("chroma_key", {"input": image_value(image)}, {})
        check_image(chroma["output"])
        assert chroma["matte"].shape == image.shape[:2] and chroma["matte"].dtype == np.float32
        assert np.isfinite(chroma["matte"]).all()

        hold = eval_processor("holdout", {"input": image_value(image), "mask": mask_value(mask)}, {})["output"]
        check_image(hold)

        alpha_matte = eval_processor("alpha_matte", {"input": image_value(image)}, {})["output"]
        assert alpha_matte.shape == image.shape[:2] and alpha_matte.dtype == np.float32
        np.testing.assert_array_equal(alpha_matte, image[..., 3])
        assert np.isfinite(alpha_matte).all()

        cleaned = eval_processor("matte_cleanup", {"mask": mask_value(image[..., 3])},
                                 {"erode": 1, "dilate": 1, "blur": 4.0})["output"]
        assert cleaned.shape == image.shape[:2] and cleaned.dtype == np.float32
        assert np.isfinite(cleaned).all()

        extended = eval_processor("edge_extend", {"input": image_value(image), "mask": mask_value(mask)},
                                  {"radius": 4.0})["output"]
        check_image(extended)

        masked = eval_processor("mask_mix", {"input": image_value(image), "mask": mask_value(mask)}, {})["output"]
        check_image(masked)

        despill = eval_processor("despill", {"input": image_value(image), "mask": mask_value(mask)},
                                 {"strength": 0.5})["output"]
        check_image(despill)

        suppress = eval_processor("spill_suppress", {"input": image_value(image)},
                                  {"strength": 0.5})["output"]
        check_image(suppress)
    assert not caught


# --- WP2-6: explicit straight-alpha Porter-Duff modes ----------------------------------------------------------
def ref_porter_duff(mode, Cf, fa, Cb, ba):
    """Independent float64 straight-alpha Porter-Duff reference on `Cf`/`Cb` RGB and `fa`/`ba` alpha."""
    Cf = np.asarray(Cf, dtype=np.float64)
    Cb = np.asarray(Cb, dtype=np.float64)
    fa = np.asarray(fa, dtype=np.float64)
    ba = np.asarray(ba, dtype=np.float64)
    f = fa[..., None]
    b = ba[..., None]
    if mode == "Over":
        ao = fa + ba * (1.0 - fa)
        co = f * Cf + b * (1.0 - f) * Cb
    elif mode == "Under":
        ao = ba + fa * (1.0 - ba)
        co = b * Cb + f * (1.0 - b) * Cf
    elif mode == "In":
        ao = fa * ba
        co = f * b * Cf
    elif mode == "Out":
        ao = fa * (1.0 - ba)
        co = f * (1.0 - b) * Cf
    elif mode == "Atop":
        ao = ba
        co = f * b * Cf + (1.0 - f) * b * Cb
    elif mode == "Xor":
        ao = fa * (1.0 - ba) + ba * (1.0 - fa)
        co = f * (1.0 - b) * Cf + b * (1.0 - f) * Cb
    else:
        raise ValueError(mode)
    safe = np.isfinite(ao) & (ao > ALPHA_EPSILON)
    divisor = np.where(safe, ao, 1.0)[..., None]
    rgb = np.where(safe[..., None], co / divisor, 0.0)
    alpha = np.clip(ao, 0.0, 1.0)
    return np.concatenate([rgb, alpha[..., None]], axis=-1)


def _porter_duff_inputs(Cf, fa, Cb, ba):
    fg = np.concatenate([np.asarray(Cf, dtype=np.float32), np.asarray(fa, dtype=np.float32)[..., None]], axis=-1)
    bg = np.concatenate([np.asarray(Cb, dtype=np.float32), np.asarray(ba, dtype=np.float32)[..., None]], axis=-1)
    return {"fg": image_value(fg), "bg": image_value(bg)}, fg, bg


@pytest.mark.parametrize("mode", ("Over", "In", "Out", "Atop", "Xor", "Under"))
@pytest.mark.parametrize("fa,ba", ((1.0, 1.0), (1.0, 0.0), (0.0, 1.0), (0.0, 0.0), (0.5, 0.5),
                                   (0.25, 0.75), (0.75, 0.25), (0.3, 0.0), (0.6, 0.4)))
def test_porter_duff_six_modes_match_reference_table(mode, fa, ba):
    spec = NODE_KINDS["porter_duff"]
    assert len(spec.params) == 1
    mode_param = spec.params[0]
    assert mode_param.name == "mode" and mode_param.kind == "enum"
    assert mode_param.choices == ("Over", "In", "Out", "Atop", "Xor", "Under")
    assert mode_param.default == "Over"

    Cf = (0.8, 0.2, 0.1)
    Cb = (0.1, 0.4, 0.9)
    inputs, fg, bg = _porter_duff_inputs(np.array([[Cf]], dtype=np.float32), np.array([[fa]], dtype=np.float32),
                                         np.array([[Cb]], dtype=np.float32), np.array([[ba]], dtype=np.float32))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = eval_processor("porter_duff", inputs, {"mode": mode})["output"]
    assert not caught
    expected = ref_porter_duff(mode, fg[..., :3].astype(np.float64), fg[..., 3].astype(np.float64),
                               bg[..., :3].astype(np.float64), bg[..., 3].astype(np.float64))
    assert out.dtype == np.float32 and out.shape == expected.shape
    assert np.isfinite(out).all()
    np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)
    zero_alpha = out[..., 3] == 0.0
    if zero_alpha.any():
        np.testing.assert_array_equal(out[..., :3][zero_alpha], 0.0)
    assert ((out[..., 3] >= 0.0) & (out[..., 3] <= 1.0)).all()


def test_porter_duff_zero_alpha_outputs_have_zero_rgb():
    zero_cases = (
        ("In", 0.0, 0.8), ("In", 0.7, 0.0),
        ("Out", 0.0, 0.4), ("Out", 0.6, 1.0),
        ("Atop", 0.8, 0.0),
        ("Xor", 0.0, 0.0), ("Xor", 1.0, 1.0),
        ("Over", 0.0, 0.0),
        ("Under", 0.0, 0.0),
    )
    Cf = np.array([[[0.8, 0.2, 0.1]]], dtype=np.float32)
    Cb = np.array([[[0.1, 0.4, 0.9]]], dtype=np.float32)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for mode, fa, ba in zero_cases:
            inputs, _, _ = _porter_duff_inputs(Cf, np.array([[fa]], dtype=np.float32), Cb,
                                               np.array([[ba]], dtype=np.float32))
            out = eval_processor("porter_duff", inputs, {"mode": mode})["output"]
            assert out.dtype == np.float32
            np.testing.assert_array_equal(out[..., :3], 0.0)
            assert out[0, 0, 3] == 0.0
    assert not caught


def test_porter_duff_symmetry_and_identities():
    rng = np.random.default_rng(20260625)
    fg = rng.random((5, 7, 4), dtype=np.float32)
    bg = rng.random((5, 7, 4), dtype=np.float32)
    fg[..., 3] = (0.05 + 0.9 * rng.random((5, 7), dtype=np.float32)).astype(np.float32)
    bg[..., 3] = (0.05 + 0.9 * rng.random((5, 7), dtype=np.float32)).astype(np.float32)

    def run(mode, foreground, background):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            out = eval_processor("porter_duff", {"fg": image_value(foreground), "bg": image_value(background)},
                                 {"mode": mode})["output"]
        assert not caught
        return out

    xf = run("Xor", fg, bg)
    xb = run("Xor", bg, fg)
    np.testing.assert_allclose(xf, xb, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(run("Under", fg, bg), run("Over", bg, fg), rtol=1e-5, atol=1e-6)

    opaque_bg = bg.copy()
    opaque_bg[..., 3] = 1.0
    np.testing.assert_allclose(run("Atop", fg, opaque_bg), run("Over", fg, opaque_bg), rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(run("In", fg, opaque_bg), fg, rtol=1e-5, atol=1e-6)

    clear_bg = bg.copy()
    clear_bg[..., 3] = 0.0
    np.testing.assert_allclose(run("Out", fg, clear_bg), fg, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(run("Over", fg, clear_bg), fg, rtol=1e-5, atol=1e-6)

    opaque_fg = fg.copy()
    opaque_fg[..., 3] = 1.0
    fg_rgb_opaque = np.concatenate([opaque_fg[..., :3], np.ones((5, 7, 1), dtype=np.float32)], axis=-1)
    bg_rgb_opaque = np.concatenate([opaque_bg[..., :3], np.ones((5, 7, 1), dtype=np.float32)], axis=-1)
    for mode in ("Over", "In", "Atop"):
        np.testing.assert_allclose(run(mode, opaque_fg, opaque_bg), fg_rgb_opaque, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(run("Under", opaque_fg, opaque_bg), bg_rgb_opaque, rtol=1e-5, atol=1e-6)
    for mode in ("Out", "Xor"):
        out = run(mode, opaque_fg, opaque_bg)
        np.testing.assert_array_equal(out[..., :3], 0.0)
        np.testing.assert_array_equal(out[..., 3], 0.0)


def test_porter_duff_opaque_regression_and_spec_unchanged():
    fg = opaque_source(seed=51, size=(4, 5))
    bg = opaque_source(seed=52, size=(4, 5))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for mode in ("Over", "In", "Out", "Atop", "Xor", "Under"):
            out = eval_processor("porter_duff", {"fg": image_value(fg), "bg": image_value(bg)},
                                 {"mode": mode})["output"]
            expected = ref_porter_duff(mode, fg[..., :3].astype(np.float64), fg[..., 3].astype(np.float64),
                                       bg[..., :3].astype(np.float64), bg[..., 3].astype(np.float64))
            np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-6)
            if mode in ("Over", "In", "Atop"):
                np.testing.assert_allclose(out[..., :3], fg[..., :3], rtol=1e-5, atol=1e-6)
                np.testing.assert_allclose(out[..., 3], 1.0, rtol=0, atol=1e-6)
            elif mode == "Under":
                np.testing.assert_allclose(out[..., :3], bg[..., :3], rtol=1e-5, atol=1e-6)
                np.testing.assert_allclose(out[..., 3], 1.0, rtol=0, atol=1e-6)
            else:
                np.testing.assert_array_equal(out[..., :3], 0.0)
                np.testing.assert_array_equal(out[..., 3], 0.0)
    assert not caught

    spec = NODE_KINDS["porter_duff"]
    assert [socket.key for socket in spec.inputs] == ["fg", "bg"]
    assert all(socket.type is SocketType.IMAGE for socket in spec.inputs)
    assert len(spec.outputs) == 1 and spec.outputs[0].key == "output"
    assert spec.outputs[0].type is SocketType.IMAGE
    assert [param.name for param in spec.params] == ["mode"]
    assert spec.params[0].choices == ("Over", "In", "Out", "Atop", "Xor", "Under")
    assert spec.params[0].default == "Over"
    assert spec.title == "Porter-Duff" and spec.category == "Composite"
    with pytest.raises(ValueError):
        eval_processor("porter_duff", {"fg": image_value(fg), "bg": image_value(bg)}, {"mode": "Clear"})


# --- WP2-7: audit/classify every processor and add a coverage guard --------------------------------------------
def test_every_node_kind_has_alpha_classification(monkeypatch):
    classifications = node_module.ALPHA_CLASSIFICATIONS
    assert isinstance(classifications, dict)
    assert set(classifications) == set(NODE_KINDS)
    valid = {"pointwise", "spatial", "composite", "explicit", "raw"}
    assert set(classifications.values()) <= valid
    assert node_module.ALPHA_CATEGORIES == frozenset(valid)
    assert compositor.ALPHA_CLASSIFICATIONS is classifications
    assert compositor.alpha_category is node_module.alpha_category
    assert compositor.alpha_coverage_problems is node_module.alpha_coverage_problems
    for kind in NODE_KINDS:
        assert node_module.alpha_category(kind) == classifications[kind]
    with pytest.raises(KeyError):
        node_module.alpha_category("no_such_kind")
    assert node_module.alpha_coverage_problems(NODE_KINDS) == []
    problems = node_module.alpha_coverage_problems([*NODE_KINDS, "synthetic_extra_kind"])
    assert isinstance(problems, list) and len(problems) == 1
    assert "synthetic_extra_kind" in problems[0]

    raw = {"input", "viewer", "time", "value", "math", "map_range", "scalar_clamp", "scalar_mix", "compare",
           "switch_data"}
    spatial = {
        "blur", "box_blur", "median", "bilateral", "defocus", "motion_blur", "directional_blur", "zoom_blur",
        "radial_blur", "glow", "fog_glow", "streaks", "high_pass", "low_pass", "sharpen", "diffusion", "denoise",
        "pixelate", "erode", "dilate", "open", "close", "edge_detect", "emboss", "mask_blur", "matte_cleanup",
        "edge_extend",
    }
    composite = {
        "mix", "merge", "alpha_over", "alpha_under", "porter_duff", "key_mix", "drop_shadow", "stroke",
        "texture_overlay", "difference", "dissolve", "light_wrap", "premultiplied_merge", "z_combine",
        "depth_merge",
    }
    explicit = {
        "transform", "crop", "resize", "reformat", "corner_pin", "mirror", "rotate90", "offset_wrap", "tile",
        "border_extend", "shear", "polar", "kaleidoscope", "twirl", "ripple", "displace", "stmap",
        "lens_distortion",
    }
    assert {kind for kind, category in classifications.items() if category == "raw"} == raw
    assert spatial == {kind for kind, category in classifications.items() if category == "spatial"}
    assert composite == {kind for kind, category in classifications.items() if category == "composite"}
    assert {kind for kind, category in classifications.items() if category == "explicit"} == explicit
    remaining = set(NODE_KINDS) - raw - spatial - composite - explicit
    assert all(classifications[kind] == "pointwise" for kind in remaining)
    assert {"switch", "premultiply", "unpremultiply"} <= remaining

    monkeypatch.setitem(classifications, "blur", "mystery")
    flagged = node_module.alpha_coverage_problems(["blur", "synthetic_missing"])
    assert len(flagged) == 2
    assert any("blur" in message and "mystery" in message for message in flagged)
    assert any("synthetic_missing" in message for message in flagged)


def _slice_role(node: ast.AST) -> str | None:
    """Classify a subscript as an RGB colour slice (`[..., :3]`) or an alpha slice (`[..., 3]` / `3:4`)."""
    if not isinstance(node, ast.Subscript):
        return None
    target = node.slice
    if isinstance(target, ast.Tuple) and target.elts:
        target = target.elts[-1]
    if isinstance(target, ast.Slice):
        lower_is_zero = target.lower is None or (
            isinstance(target.lower, ast.Constant) and target.lower.value == 0)
        upper_is_three = isinstance(target.upper, ast.Constant) and target.upper.value == 3
        if lower_is_zero and upper_is_three and target.step is None:
            return "rgb"
        if isinstance(target.lower, ast.Constant) and target.lower.value == 3:
            return "alpha"
    if isinstance(target, ast.Constant) and target.value == 3:
        return "alpha"
    return None


def _mult_operands(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return _mult_operands(node.left) + _mult_operands(node.right)
    return [node]


def _mentions_alpha(node: ast.AST) -> bool:
    if _slice_role(node) == "alpha":
        return True
    return any(isinstance(child, ast.Name) and child.id in ("alpha", "a") for child in ast.walk(node))


def test_no_duplicate_premultiply_formulas_outside_helpers():
    source = (REPO_ROOT / "fractalchemy" / "compositor" / "nodes.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = [node for node in ast.walk(tree)
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    by_name = {node.name: node for node in functions}
    assert {"premultiply", "unpremultiply", "safe_alpha"}.isdisjoint(by_name)

    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "alpha":
            imported.update(alias.name for alias in node.names)
    assert {"premultiply", "unpremultiply", "safe_alpha"} <= imported
    called = {node.func.id for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert {"premultiply", "unpremultiply", "safe_alpha", "run_premultiplied"} <= called

    def called_in(function: ast.AST) -> set[str]:
        return {node.func.id for node in ast.walk(function)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}

    assert "premultiply" in called_in(by_name["_premultiply"])
    assert "unpremultiply" in called_in(by_name["_unpremultiply"])

    violations: list[str] = []
    for function in functions:
        if function.name in ("_premultiply", "_unpremultiply"):
            continue
        for node in ast.walk(function):
            if isinstance(node, ast.Constant) and isinstance(node.value, float) and node.value == 1e-8:
                violations.append(f"line {node.lineno}: local 1e-8 guard in {function.name}")
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
                operands = _mult_operands(node)
                has_rgb = any(_slice_role(operand) == "rgb" for operand in operands)
                has_alpha = any(_mentions_alpha(operand) for operand in operands)
                if has_rgb and has_alpha:
                    violations.append(f"line {node.lineno}: RGB×alpha in {function.name}: {ast.unparse(node)}")
            if isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Mult):
                if _slice_role(node.target) == "rgb" and _mentions_alpha(node.value):
                    violations.append(f"line {node.lineno}: RGB×alpha in {function.name}: {ast.unparse(node)}")
                if _mentions_alpha(node.target) and _slice_role(node.value) == "rgb":
                    violations.append(f"line {node.lineno}: alpha×RGB in {function.name}: {ast.unparse(node)}")
    assert not violations, "\n".join(violations)


def test_matte_key_and_stroke_fringe_paths():
    height, width = 13, 15
    image = np.zeros((height, width, 4), dtype=np.float32)
    image[7:11, 7:11] = (1.0, 0.0, 0.0, 1.0)
    image[6, 6] = (0.0, 50.0, 0.0, 0.0)
    cleaned = with_hidden_rgb_zeroed(image)
    mask = np.linspace(0.05, 0.75, height * width, dtype=np.float32).reshape(height, width)
    texture = solid((0.8, 0.0, 0.2, 1.0), size=(height, width))
    subject = image[..., 3] == 1.0

    def run(kind: str, source: np.ndarray, params: dict, needs_mask: bool, needs_texture: bool):
        inputs = {"input": image_value(source)}
        if needs_mask:
            inputs["mask"] = mask_value(mask)
        if needs_texture:
            inputs["texture"] = image_value(texture)
        return eval_processor(kind, inputs, params)

    cases = [
        ("chroma_key", {}, False, False),
        ("luma_key", {}, False, False),
        ("holdout", {}, True, False),
        ("edge_extend", {"radius": 4.0}, True, False),
        ("mask_mix", {}, True, False),
        ("despill", {"strength": 0.5}, True, False),
        ("stroke", {"width": 1, "color": "#ffffff"}, False, False),
        ("drop_shadow", {"offset_x": 2.0, "offset_y": 1.0, "blur": 6.0, "opacity": 0.7}, False, False),
        ("texture_overlay", {"mode": "Overlay", "factor": 0.6}, True, True),
    ]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for kind, params, needs_mask, needs_texture in cases:
            outputs = run(kind, image, params, needs_mask, needs_texture)
            clean_outputs = run(kind, cleaned, params, needs_mask, needs_texture)
            out = outputs["output"]
            assert out.dtype == np.float32 and out.shape == image.shape and np.isfinite(out).all()
            np.testing.assert_array_equal(out, clean_outputs["output"])
            hidden = out[..., 3] <= 1e-8
            if hidden.any():
                np.testing.assert_array_equal(out[..., :3][hidden], 0.0)
            visible = out[..., 3] > 1e-6
            assert visible.any()
            assert out[..., 1][subject & visible].max() <= 1e-3
            for key, value in outputs.items():
                if key != "output":
                    assert value.dtype == np.float32 and value.ndim == 2
                    assert value.shape == (height, width) and np.isfinite(value).all()
    assert not caught

    white = decode_colour_param("#ffffff")[:3]
    np.testing.assert_allclose(white, 1.0)
    stroke_out = run("stroke", image, {"width": 1, "color": "#ffffff"}, False, False)["output"]
    np.testing.assert_allclose(stroke_out[7, 6, :3], white, rtol=0, atol=1e-6)
    assert stroke_out[7, 6, 3] == pytest.approx(1.0, abs=1e-6)


def test_mask_operations_stay_two_dimensional():
    height, width = 13, 15
    image = np.zeros((height, width, 4), dtype=np.float32)
    image[4:9, 4:9] = (1.0, 0.0, 0.0, 1.0)
    image[11, 12] = (0.0, 50.0, 0.0, 0.0)
    cleaned = with_hidden_rgb_zeroed(image)
    context = EvalContext(width, height)

    def run(kind: str, inputs: dict, params: dict | None = None) -> dict[str, np.ndarray]:
        outputs = process_node(kind, inputs, params or {}, context)
        return {key: value.array for key, value in outputs.items()}

    def check_mask(value: np.ndarray) -> None:
        assert isinstance(value, np.ndarray) and value.dtype == np.float32
        assert value.ndim == 2 and value.shape == (height, width) and np.isfinite(value).all()

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for kind in ("constant_mask", "noise_mask", "rectangle_mask", "ellipse_mask"):
            check_mask(run(kind, {})["output"])

        matte = run("alpha_matte", {"input": image_value(image)})["output"]
        cleaned_matte = run("alpha_matte", {"input": image_value(cleaned)})["output"]
        check_mask(matte)
        np.testing.assert_array_equal(matte, cleaned_matte)
        np.testing.assert_array_equal(matte, image[..., 3])

        luma = run("luma_key", {"input": image_value(image)})
        chroma = run("chroma_key", {"input": image_value(image)})
        from_luma = run("alpha_from_luma", {"input": image_value(image)})
        shape = run("shape", {})
        for value in (luma["matte"], chroma["matte"], from_luma["matte"], shape["matte"]):
            check_mask(value)

        other = np.clip(matte * 0.5 + 0.25, 0.0, 1.0).astype(np.float32)
        depth = np.linspace(0.0, 30.0, height * width, dtype=np.float32).reshape(height, width)
        mask_outputs = {
            "mask_combine": run("mask_combine", {"a": mask_value(matte), "b": mask_value(other)})["output"],
            "mask_blur": run("mask_blur", {"mask": mask_value(matte)}, {"radius": 4.0})["output"],
            "mask_levels": run("mask_levels", {"mask": mask_value(matte)},
                               {"black": 0.1, "white": 0.9, "gamma": 1.2})["output"],
            "matte_cleanup": run("matte_cleanup", {"mask": mask_value(matte)},
                                 {"erode": 1, "dilate": 1, "blur": 2.0})["output"],
            "matte_from_depth": run("matte_from_depth", {"depth": scalar_value(depth)})["output"],
        }
        for value in mask_outputs.values():
            check_mask(value)
        for kind, params in (("mask_blur", {"radius": 4.0}), ("mask_levels", {"black": 0.1, "white": 0.9}),
                             ("matte_cleanup", {"erode": 1, "dilate": 1, "blur": 2.0})):
            from_cleaned = run(kind, {"mask": mask_value(cleaned_matte)}, params)["output"]
            check_mask(from_cleaned)
            np.testing.assert_array_equal(from_cleaned, run(kind, {"mask": mask_value(matte)}, params)["output"])
    assert not caught


def test_existing_library_broadness_and_processor_coverage_pass():
    assert {kind.key for kind in node_module.ADDABLE_KINDS} <= set(node_module._PROCESSORS)
    assert set(NODE_KINDS) - set(node_module._PROCESSORS) == {"input", "viewer"}
    assert all(callable(processor) for processor in node_module._PROCESSORS.values())
    nodeids = [
        "tests/test_compositor_typed.py::test_the_library_is_broad_and_every_kind_has_a_processor",
        "tests/test_compositor_typed.py::test_node_kinds_declare_unique_socket_keys_and_valid_parameter_defaults",
    ]
    completed = subprocess.run([sys.executable, "-m", "pytest", "-q", *nodeids], cwd=REPO_ROOT,
                               capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stdout + completed.stderr
