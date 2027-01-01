"""Reading a source image from the hard drive into the compositor's one image type.

The compositor never carries an array from a render: it is handed a path and always re-reads the
file (on open and on Refresh).  Everything comes out as a linear, **straight-alpha** `(H, W, 4)`
float32 image:

* LDR files (PNG / TIFF / JPEG / BMP / WebP / AVIF / HEIF / JXL …) hold display-referred sRGB values,
  decoded with the inverse sRGB curve; alpha is already straight;
* OpenEXR files hold linear values.  Our own renders record `fractalchemy:colorspace` and
  `fractalchemy:alpha` attributes and those are the authority; a foreign EXR is treated as linear
  Rec.709 / sRGB primaries with associated (premultiplied) alpha, and the node says so.  Associated
  alpha is unpremultiplied on load.

Channel names are mapped plainly (R→R, G→G, B→B, A→A); a missing colour channel falls back to `Y`
or the first plane as grey, and a missing alpha is 1.0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..render.exr import read_exr_attributes, srgb_to_linear
from ..solid.hdri import HdriError, read_exr_planes


class ImageLoadError(ValueError):
    """The file could not be read as an image the compositor understands."""


@dataclass
class LoadedImage:
    """A source image and the facts read from its file.

    Attributes:
        path: The file it was read from.
        pixels: `(H, W, 4)` float32, linear, straight alpha.
        channels: The channel names the file declared (`R`, `G`, `B`, `A`, `Y`, …).
        colorspace: What the file's header / format says its values are (display text).
        alpha: `straight`, `associated` or `none`, as read (before conversion).
        linear: Whether the file stored linear values (EXR) rather than display-referred ones.
        partial: Kept for the outcome interface; a file read from disk is never partial.
        notes: Extra remarks for the facts panel.
    """
    path: str
    pixels: np.ndarray
    channels: tuple[str, ...] = ()
    colorspace: str = ""
    alpha: str = "straight"
    linear: bool = False
    partial: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def width(self) -> int:
        """Image width in pixels."""
        return int(self.pixels.shape[1])

    @property
    def height(self) -> int:
        """Image height in pixels."""
        return int(self.pixels.shape[0])

    @property
    def size_text(self) -> str:
        """`1920 × 1080`."""
        return f"{self.width} × {self.height}"

    @property
    def alpha_text(self) -> str:
        """The alpha mode in words for the facts line."""
        if self.alpha == "associated":
            return "associated (premultiplied) — unpremultiplied on load"
        if self.alpha == "none":
            return "none (opaque)"
        return "straight"


def load_image(path: str | Path) -> LoadedImage:
    """Read `path` from disk as a linear, straight-alpha float32 RGBA image.

    Raises:
        ImageLoadError: When the file is not an image this module can read.
    """
    path = Path(path)
    if path.suffix.lower() == ".exr":
        return _load_exr(path)
    return _load_ldr(path)


# --- OpenEXR -----------------------------------------------------------------------------------------------
def _load_exr(path: Path) -> LoadedImage:
    try:
        planes = read_exr_planes(path)
    except (HdriError, OSError, ValueError) as exc:
        raise ImageLoadError(f"{path.name}: {exc}") from exc
    try:
        attributes = read_exr_attributes(path)
    except (ValueError, OSError):
        attributes = {}
    notes: list[str] = []
    names = list(planes)
    rgb = _exr_rgb(planes, names, notes)
    alpha_plane = planes.get("A")
    alpha = alpha_plane.astype(np.float32) if alpha_plane is not None else np.ones(rgb.shape[:2], dtype=np.float32)
    recorded = attributes.get("fractalchemy:alpha", "").lower()
    if "associated" in recorded or "premultiplied" in recorded:
        alpha_mode = "associated"
    elif "none" in recorded:
        alpha_mode = "none"
    elif alpha_plane is not None:
        alpha_mode = "associated"
        notes.append("No alpha attribute: a foreign EXR is assumed to have associated alpha.")
    else:
        alpha_mode = "none"
    if alpha_mode == "associated":
        rgb = _unpremultiply(rgb, alpha, notes)
    if alpha_plane is None:
        notes.append("No alpha channel: the image is opaque.")
    colorspace = attributes.get("fractalchemy:colorspace") or "linear Rec.709 / sRGB primaries (assumed)"
    pixels = np.concatenate([rgb, alpha[..., None]], axis=-1).astype(np.float32)
    return LoadedImage(str(path), np.ascontiguousarray(pixels), tuple(names), colorspace, alpha_mode, True,
                       notes=notes)


def _exr_rgb(planes: dict[str, np.ndarray], names: list[str], notes: list[str]) -> np.ndarray:
    if all(c in planes for c in "RGB"):
        return np.stack([planes["R"], planes["G"], planes["B"]], axis=-1).astype(np.float32)
    if "Y" in planes:
        notes.append("No RGB channels: the Y channel is used as grey.")
        return np.repeat(planes["Y"][..., None], 3, axis=-1).astype(np.float32)
    if names:
        notes.append(f"No RGB or Y channels: {names[0]} is used as grey.")
        return np.repeat(planes[names[0]][..., None], 3, axis=-1).astype(np.float32)
    raise ImageLoadError("the EXR has no channels")


def _unpremultiply(rgb: np.ndarray, alpha: np.ndarray, notes: list[str]) -> np.ndarray:
    a = alpha[..., None]
    out = np.where(a > 1e-8, rgb / np.where(a > 1e-8, a, 1.0), 0.0)
    notes.append("Associated alpha was unpremultiplied.")
    return out.astype(np.float32)


# --- LDR images ---------------------------------------------------------------------------------------------
def _load_ldr(path: Path) -> LoadedImage:
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - Pillow is a hard dependency
        raise ImageLoadError("Pillow is not installed") from exc
    try:
        with Image.open(path) as image:
            bands = tuple(image.getbands())
            image.load()
            if image.mode in ("P", "1", "CMYK", "YCbCr", "LAB", "HSV"):
                image = image.convert("RGBA")
            arr = np.asarray(image)
    except (OSError, ValueError) as exc:
        raise ImageLoadError(f"{path.name}: {exc}") from exc
    if arr.ndim == 2:
        arr = np.repeat(arr[..., None], 3, axis=-1)
    if arr.dtype == np.uint16:
        scale = 65535.0
    elif np.issubdtype(arr.dtype, np.integer):
        scale = float(max(1, int(arr.max()))) if arr.max() > 255 else 255.0
    else:
        scale = 1.0
    values = arr.astype(np.float32) / scale
    rgb, alpha, has_alpha = _split_rgba(values)
    linear = srgb_to_linear(np.clip(rgb, 0.0, 1.0))
    pixels = np.concatenate([linear, alpha[..., None]], axis=-1).astype(np.float32)
    return LoadedImage(str(path), np.ascontiguousarray(pixels), bands,
                       "sRGB display values", "straight" if has_alpha else "none", False)


def _split_rgba(values: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool]:
    if values.ndim != 3:
        raise ImageLoadError("the image has an unexpected shape")
    channels = values.shape[2]
    if channels == 1:
        rgb = np.repeat(values, 3, axis=2)
        alpha = np.ones(values.shape[:2], dtype=np.float32)
        return rgb, alpha, False
    if channels == 2:                                  # luminance + alpha
        rgb = np.repeat(values[..., :1], 3, axis=2)
        return rgb, values[..., 1], True
    rgb = values[..., :3]
    if channels >= 4:
        return rgb, values[..., 3], True
    return rgb, np.ones(values.shape[:2], dtype=np.float32), False


__all__ = ["ImageLoadError", "LoadedImage", "load_image"]
