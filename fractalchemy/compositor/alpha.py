"""Shared premultiplied-alpha helpers for the compositor's image processors.

Every value in the pipeline is a linear, **straight**-alpha `(H, W, 4)` float32 image.  Filters that mix
neighbouring pixels — blur, resize, convolution — are only correct in premultiplied space, so the shared
contract is *premultiply → filter → unpremultiply*, with alpha itself never modified and never clamped.

An alpha that is not a finite number above `ALPHA_EPSILON` is **unsafe**: the pixel is invisible or its
colour is undefined, so its straight RGB carries no meaningful value and `unpremultiply` zeroes it instead
of dividing (negative, NaN and infinite alpha are all unsafe).  Clamping alpha to the display range is the
job of the display / save edges, not of these helpers.
"""

from __future__ import annotations

from typing import Callable

import numpy as np
from scipy import ndimage

#: Alphas at or below this are treated as unsafe: the straight RGB is zeroed rather than divided.
ALPHA_EPSILON = 1e-8

__all__ = ["ALPHA_EPSILON", "premultiply", "unpremultiply", "safe_alpha", "run_premultiplied", "run_gaussian",
           "sample_plane", "sample_premultiplied", "shift_plane", "shift_premultiplied"]


def safe_alpha(alpha: np.ndarray) -> np.ndarray:
    """A boolean mask of the alphas that may be divided by: finite and strictly greater than `ALPHA_EPSILON`."""
    values = np.asarray(alpha, dtype=np.float32)
    return np.isfinite(values) & (values > ALPHA_EPSILON)


def premultiply(image: np.ndarray) -> np.ndarray:
    """A straight-alpha image as float32 with RGB × alpha and the alpha channel copied through untouched.

    Nothing is clamped: an alpha outside 0..1 simply scales the RGB accordingly (and a NaN or negative
    alpha yields the corresponding NaN / negative RGB), which is the point of the helper being separate
    from `unpremultiply` — the filter runs on the premultiplied result.
    """
    pixels = np.asarray(image, dtype=np.float32)
    out = np.empty_like(pixels)
    out[..., :3] = pixels[..., :3] * pixels[..., 3:4]
    out[..., 3] = pixels[..., 3]
    return out


def unpremultiply(image: np.ndarray) -> np.ndarray:
    """A premultiplied float32 RGBA array back to straight alpha, dividing RGB only where alpha is safe.

    Where `safe_alpha` is False the RGB is set to exactly 0 (the pixel contributes no visible colour) and
    the alpha is copied through bit-identically — negative, NaN and infinite alphas are never clamped, and
    no division warning is raised.
    """
    pixels = np.asarray(image, dtype=np.float32)
    alpha = pixels[..., 3]
    valid = safe_alpha(alpha)
    divisor = np.where(valid, alpha, np.float32(1.0))[..., None]
    out = np.empty_like(pixels)
    out[..., :3] = np.where(valid[..., None], pixels[..., :3] / divisor, np.float32(0.0))
    out[..., 3] = alpha
    return out


def run_premultiplied(image: np.ndarray, operation: Callable[[np.ndarray], np.ndarray],
                      *, include_alpha: bool = True) -> np.ndarray:
    """Run `operation` on an `(H, W, 4)` premultiplied array and return a straight-alpha float32 result.

    The callback receives the premultiplied RGBA (it may change the height / width — the unpremultiply
    step follows its actual output shape) and may modify it in place.  With `include_alpha=False` the
    array is passed through unpremultiplied: alpha is excluded from the filtering, the returned alpha is
    the input alpha bit for bit, and the RGB is treated as unassociated with it.
    """
    pixels = np.asarray(image, dtype=np.float32)
    if not include_alpha:
        result = np.asarray(operation(pixels.copy()), dtype=np.float32)
        if result.ndim == 3 and result.shape == pixels.shape:
            result = result.copy()
            result[..., 3] = pixels[..., 3]                       # the alpha always passes through untouched
        return result
    return unpremultiply(np.asarray(operation(premultiply(pixels)), dtype=np.float32))


def run_gaussian(image: np.ndarray, sigma: float, *, include_alpha: bool = True) -> np.ndarray:
    """Gaussian-blur a straight-alpha `(H, W, 4)` image through `run_premultiplied` (sigma in pixels).

    The kernel runs on the premultiplied array over the two image axes only, so alpha is smoothed with the
    same weights as the RGB and the result is unpremultiplied safely — the alpha-correct Gaussian every
    compositor filter shares.  Single-plane mattes use `nodes._blur_plane` instead and never reach here.
    """
    def _blur(premultiplied: np.ndarray) -> np.ndarray:
        spatial = (float(sigma), float(sigma))
        return ndimage.gaussian_filter(premultiplied, sigma=spatial + (0.0,) * (premultiplied.ndim - 2),
                                       mode="nearest")

    return run_premultiplied(image, _blur, include_alpha=include_alpha)


# --- resampling ---------------------------------------------------------------------------------------------
# Every coordinate warp and translation in the compositor funnels through these four helpers, so the two
# families stay side by side: the `(H, W, 4)` image versions interpolate *premultiplied* RGBA and come back
# straight, while the plane versions are the plain 2-D sampling mattes and displacement maps have always had.
# Out-of-frame samples are constant 0 in both families, which for an image means transparent with RGB 0.


def sample_plane(plane: np.ndarray, source_x: np.ndarray, source_y: np.ndarray, order: int = 1) -> np.ndarray:
    """Sample a single 2-D plane (a matte, a displacement map) at floating-point source coordinates."""
    values = np.asarray(plane, dtype=np.float32)
    return ndimage.map_coordinates(values, [source_y, source_x], order=order, mode="constant",
                                   cval=0.0).astype(np.float32)


def sample_premultiplied(image: np.ndarray, source_x: np.ndarray, source_y: np.ndarray,
                         order: int = 1) -> np.ndarray:
    """Resample a straight-alpha `(H, W, 4)` image at floating-point source coordinates.

    The interpolation runs on the premultiplied RGBA, so a transparent neighbour contributes no colour and
    the result is unpremultiplied safely: pixels that land outside the frame (or on an unsafe alpha) come
    back transparent with RGB exactly 0 instead of a dark or hidden-RGB fringe.
    """
    def _resample(premultiplied: np.ndarray) -> np.ndarray:
        # one coordinate pair per channel: `map_coordinates` wants a coordinate array per input axis, and the
        # fourth axis is the channel, which is never a coordinate
        out = np.zeros(source_x.shape + (premultiplied.shape[2],), dtype=np.float32)
        for channel in range(premultiplied.shape[2]):
            out[..., channel] = ndimage.map_coordinates(premultiplied[..., channel], [source_y, source_x],
                                                        order=order, mode="constant", cval=0.0)
        return out

    return run_premultiplied(image, _resample)


def shift_plane(plane: np.ndarray, dx: float, dy: float, order: int = 1) -> np.ndarray:
    """Translate a single 2-D plane by (dx, dy) pixels, zero-filling what leaves the frame."""
    values = np.asarray(plane, dtype=np.float32)
    return ndimage.shift(values, shift=(float(dy), float(dx)), order=order, mode="constant",
                         cval=0.0).astype(np.float32)


def shift_premultiplied(image: np.ndarray, dx: float, dy: float, order: int = 1) -> np.ndarray:
    """Translate a straight-alpha `(H, W, 4)` image by (dx, dy) pixels through the premultiplied helpers.

    Everything that moves out of frame becomes transparent with RGB 0, and an edge fades towards transparent
    rather than towards a straight colour, so no dark fringe appears along the moving boundary.
    """
    def _translate(premultiplied: np.ndarray) -> np.ndarray:
        shift = (float(dy), float(dx)) + (0.0,) * (premultiplied.ndim - 2)
        return ndimage.shift(premultiplied, shift=shift, order=order, mode="constant", cval=0.0)

    return run_premultiplied(image, _translate)
