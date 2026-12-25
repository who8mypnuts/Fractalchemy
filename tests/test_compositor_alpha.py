"""The shared premultiplied-alpha helpers: the contract every compositor filter is built on."""

from __future__ import annotations

import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

import fractalchemy.compositor as compositor
from fractalchemy.compositor.alpha import (ALPHA_EPSILON, premultiply, run_gaussian, run_premultiplied,
                                            safe_alpha, unpremultiply)
from fractalchemy.compositor.nodes import (EvalContext, _average_shifts, _bright_pass, _blur_image, mask_value,
                                            process, process_node)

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
