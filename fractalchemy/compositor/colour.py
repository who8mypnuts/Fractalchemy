"""Shared sRGB transfer functions and colour-parameter decoding for the compositor.

This module is the single owner of the sRGB electro-optical / opto-electronic transfer functions used by
both display conversion and colour parameters.  The compositor pipeline stores image samples as linear
float32 RGBA; display conversion clips RGB and alpha to the display range ``0..1``, while colour
parameters are stored as display-coded hex strings and decoded once at consumption.
"""

from __future__ import annotations

from typing import Any, Callable

import numpy as np

__all__ = ["linear_to_srgb", "srgb_to_linear", "decode_colour_param", "display_transform_ids",
           "display_transform_label", "apply_display_transform", "register_display_transform",
           "unregister_display_transform", "to_display_uint16", "to_display_rgba8"]


def linear_to_srgb(values: np.ndarray) -> np.ndarray:
    """The sRGB opto-electronic transfer function (linear -> display) as float32.

    Values are not clipped here: negative inputs follow the linear toe and values above ``1`` map above
    ``1``.  The display edge (`to_display_uint16` / `to_display_rgba8`) performs the ``0..1`` clipping.
    """
    v = np.asarray(values, dtype=np.float32)
    curved = np.where(v <= 0.0031308, v * 12.92,
                      1.055 * np.power(np.clip(v, 0.0, None), 1.0 / 2.4) - 0.055)
    # Keep the white endpoint exact despite float32 rounding of the power expression.
    curved = np.where(v == 1.0, np.float32(1.0), curved)
    return curved.astype(np.float32)


def srgb_to_linear(values: np.ndarray) -> np.ndarray:
    """The inverse sRGB transfer function (display -> linear) as float32.

    Negative display-coded values are clipped to zero so the EOTF is evaluated on its non-negative domain.
    """
    v = np.clip(np.asarray(values, dtype=np.float32), 0.0, None)
    return np.where(v <= 0.04045, v / 12.92,
                    np.power((v + 0.055) / 1.055, 2.4)).astype(np.float32)


def _normalise_hex(value: Any) -> str | None:
    """A valid lowercase ``#rrggbb`` / ``#rrggbbaa`` string, or None when `value` is not a colour."""
    if isinstance(value, (tuple, list)) and len(value) >= 3:
        parts = []
        for component in value[:4]:
            number = float(component)
            if number <= 1.0:
                parts.append(max(0, min(255, int(round(number * 255)))))
            else:
                parts.append(max(0, min(255, int(number))))
        return "#" + "".join(f"{part:02x}" for part in parts)
    text = str(value or "").strip()
    if text.startswith("#") and len(text) in (4, 5, 7, 9):
        try:
            int(text[1:], 16)
        except ValueError:
            return None
        if len(text) in (4, 5):                     # expand #rgb / #rgba
            return "#" + "".join(ch * 2 for ch in text[1:])
        return text.lower()
    return None


def decode_colour_param(value: Any, fallback: str = "#000000") -> np.ndarray:
    """Decode a display-coded hex/sequence colour into a linear float32 RGBA vector.

    RGB components are converted from display sRGB ``0..1`` to linear; alpha is copied untouched.  Invalid
    values fall back to `fallback` (itself validated, defaulting to opaque black when invalid).
    """
    text = _normalise_hex(value)
    if text is None:
        text = _normalise_hex(fallback)
    if text is None:
        text = "#000000"
    digits = text[1:]
    if len(digits) == 6:
        digits += "ff"
    rgb = np.array([int(digits[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)
    alpha = np.float32(int(digits[6:8], 16) / 255.0)
    return np.concatenate((srgb_to_linear(rgb), np.array([alpha], dtype=np.float32))).astype(np.float32)


DEFAULT_DISPLAY_TRANSFORM_ID = "srgb"
DEFAULT_DISPLAY_TRANSFORM_LABEL = "Standard sRGB"
_DISPLAY_TRANSFORMS: dict[str, tuple[str, Callable[[np.ndarray], np.ndarray]]] = {}


def _srgb_display_transform(image: np.ndarray) -> np.ndarray:
    """The shipped linear-to-display transform: the sRGB curve with display clipping at the edge."""
    pixels = np.asarray(image, dtype=np.float32)
    out = np.empty(pixels.shape, dtype=np.float32)
    out[..., :3] = np.clip(linear_to_srgb(pixels[..., :3]), 0.0, 1.0)
    if pixels.shape[-1] > 3:
        out[..., 3] = np.clip(pixels[..., 3], 0.0, 1.0)
    return out


_DISPLAY_TRANSFORMS[DEFAULT_DISPLAY_TRANSFORM_ID] = (DEFAULT_DISPLAY_TRANSFORM_LABEL, _srgb_display_transform)


def register_display_transform(transform_id: str, label: str, fn: Callable[[np.ndarray], np.ndarray],
                                *, replace: bool = True) -> None:
    """Register a display transform (a linear RGBA → display RGBA callable).

    This is the registry seam used by tests and future transforms; the shipped registry contains sRGB only.
    """
    if not isinstance(transform_id, str) or not transform_id:
        raise ValueError("a display transform needs a non-empty id")
    if not isinstance(label, str) or not label:
        raise ValueError("a display transform needs a non-empty label")
    if not callable(fn):
        raise ValueError("a display transform needs a callable")
    if transform_id in _DISPLAY_TRANSFORMS and not replace:
        raise ValueError(f"display transform {transform_id!r} is already registered")
    _DISPLAY_TRANSFORMS[transform_id] = (label, fn)


def unregister_display_transform(transform_id: str) -> bool:
    """Remove a registered display transform; returns whether it existed."""
    return _DISPLAY_TRANSFORMS.pop(transform_id, None) is not None


def display_transform_ids() -> list[str]:
    """Registered display transform ids in registration order."""
    return list(_DISPLAY_TRANSFORMS)


def display_transform_label(transform_id: str) -> str:
    """The display label for `transform_id`; unknown ids report the default transform's label."""
    entry = _DISPLAY_TRANSFORMS.get(transform_id)
    return entry[0] if entry is not None else DEFAULT_DISPLAY_TRANSFORM_LABEL


def apply_display_transform(image: np.ndarray, transform_id: str = DEFAULT_DISPLAY_TRANSFORM_ID) -> np.ndarray:
    """A linear straight-alpha image as clipped display-coded float32 RGBA."""
    pixels = np.asarray(image, dtype=np.float32)
    entry = _DISPLAY_TRANSFORMS.get(transform_id)
    fn = entry[1] if entry is not None else _srgb_display_transform
    return np.clip(np.asarray(fn(pixels), dtype=np.float32), 0.0, 1.0)


def to_display_uint16(image: np.ndarray, transform_id: str = DEFAULT_DISPLAY_TRANSFORM_ID) -> np.ndarray:
    """A linear straight-alpha float32 image as display-referred uint16 RGBA (what `save_image` takes)."""
    display = apply_display_transform(image, transform_id)
    out = np.empty(display.shape, dtype=np.uint16)
    out[...] = np.round(display * 65535.0).astype(np.uint16)
    return out


def to_display_rgba8(image: np.ndarray, transform_id: str = DEFAULT_DISPLAY_TRANSFORM_ID) -> np.ndarray:
    """A linear straight-alpha float32 image as 8-bit sRGB RGBA for the viewer."""
    return (to_display_uint16(image, transform_id).astype(np.uint32) // 257).astype(np.uint8)
