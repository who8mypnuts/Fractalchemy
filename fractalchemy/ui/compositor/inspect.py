"""The dedicated inspect viewer: raw linear A/B composites with channel views, a checkerboard and fit/100% zoom.

Side **A** shows the loaded source Input image, side **B** the active evaluated Output composite; each side keeps
its own raw array, its own fit rectangle and its own conversion cache. Every control only mutates local state and
repaints — this widget never runs graph work, never owns background jobs and converts a raw array at most once
per (side, array identity, display transform).
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from ...compositor.colour import (DEFAULT_DISPLAY_TRANSFORM_ID, apply_display_transform, display_transform_ids,
                                  to_display_rgba8)

CHECKER_SIZE = 16
CHECKER_LIGHT = (192, 192, 192)
CHECKER_DARK = (128, 128, 128)

SIDES = ("A", "B")
SIDE_LABELS = {"A": "A (Source)", "B": "B (Output)"}
CHANNELS = ("RGB", "R", "G", "B", "A", "Luma")
ZOOM_MODES = ("fit", "100%")


class InspectViewer(QWidget):
    """A side-by-side-capable image inspector for raw linear straight-alpha float images (see the module docstring)."""

    def __init__(self, parent: QWidget | None = None):
        """Args:
            parent: Owning widget; the inspector is a plain child widget.
        """
        super().__init__(parent)
        self._images: dict[str, np.ndarray | None] = {"A": None, "B": None}
        self._cache: dict = {}                       # (side, array identity, transform id) → (array, channels)
        self._conversion_count = 0
        self._transform = DEFAULT_DISPLAY_TRANSFORM_ID
        self._channel = "RGB"
        self._side = "B"
        self._zoom_mode = "fit"
        self._pan = (0.0, 0.0)
        self._checker_pixmap: QPixmap | None = None

    # --- state ----------------------------------------------------------------------------------------------------
    @property
    def active_side(self) -> str:
        """The side currently displayed: `"A"` (source) or `"B"` (composite)."""
        return self._side

    @property
    def conversion_count(self) -> int:
        """How many raw-array conversions the display cache has performed so far."""
        return self._conversion_count

    def set_images(self, source: np.ndarray | None = None, output: np.ndarray | None = None) -> None:
        """Set both sides' raw linear images (references are kept, never copied); `(0, 0, 4)` counts as None.

        A side set to None also drops its cached conversions; malformed shapes raise `ValueError`.
        """
        values = {"A": self._validate(source), "B": self._validate(output)}
        for side, value in values.items():
            if value is None:
                self._cache = {key: entry for key, entry in self._cache.items() if key[0] != side}
        self._images = values
        self.update()

    @staticmethod
    def _validate(image: np.ndarray | None) -> np.ndarray | None:
        """The image as an `(H, W, 4)` array, or None when it is absent or empty."""
        if image is None:
            return None
        array = np.asarray(image)
        if array.ndim != 3 or array.shape[2] != 4:
            raise ValueError(f"inspect images must be (H, W, 4) arrays, got {array.shape}")
        if array.shape[0] == 0 or array.shape[1] == 0:
            return None
        return array

    def set_display_transform(self, transform_id: str) -> None:
        """Display through the registered transform `transform_id`; unknown ids raise `ValueError`."""
        if transform_id not in display_transform_ids():
            raise ValueError(f"unknown display transform {transform_id!r}")
        self._transform = transform_id
        self.update()

    def set_channel(self, mode: str) -> None:
        """Show one channel view — `"RGB"`, `"R"`, `"G"`, `"B"`, `"A"` or `"Luma"`; unknown modes raise."""
        if mode not in CHANNELS:
            raise ValueError(f"unknown inspect channel {mode!r}")
        self._channel = mode
        self.update()

    def set_ab(self, side: str) -> None:
        """Show side `"A"` (source) or `"B"` (composite); unknown sides raise."""
        if side not in SIDES:
            raise ValueError(f"unknown inspect side {side!r}")
        self._side = side
        self.update()

    def set_zoom_mode(self, mode: str) -> None:
        """Zoom `"fit"` (scale to the viewport, centred) or `"100%"` (one image pixel per widget pixel)."""
        if mode not in ZOOM_MODES:
            raise ValueError(f"unknown inspect zoom mode {mode!r}")
        self._zoom_mode = mode
        self.update()

    def set_pan(self, dx: float, dy: float) -> None:
        """Move the image by an absolute widget-pixel offset, replacing the previous pan."""
        self._pan = (float(dx), float(dy))
        self.update()

    def pan(self, dx: float, dy: float) -> None:
        """Move the image by a widget-pixel offset relative to the current pan."""
        self.set_pan(self._pan[0] + dx, self._pan[1] + dy)

    # --- geometry (logical widget coordinates; the device pixel ratio never enters) --------------------------------
    def _geometry(self, side: str):
        """`(scale, origin_x, origin_y, width, height)` for a side, or None when the side is empty."""
        image = self._images.get(side)
        if image is None:
            return None
        height, width = image.shape[:2]
        if self._zoom_mode == "100%":
            scale, origin_x, origin_y = 1.0, 0.0, 0.0
        else:
            scale = min(self.width() / width, self.height() / height)
            origin_x = (self.width() - width * scale) / 2.0
            origin_y = (self.height() - height * scale) / 2.0
        return scale, origin_x + self._pan[0], origin_y + self._pan[1], width, height

    def image_rect(self, side: str) -> QRectF | None:
        """The side's rectangle in widget coordinates, or None when the side is empty."""
        geometry = self._geometry(side)
        if geometry is None:
            return None
        scale, origin_x, origin_y, width, height = geometry
        return QRectF(origin_x, origin_y, width * scale, height * scale)

    def image_to_widget(self, side: str, x, y) -> QPointF | None:
        """The widget point of the centre of image pixel `(x, y)`, or None when the side is empty."""
        geometry = self._geometry(side)
        if geometry is None:
            return None
        scale, origin_x, origin_y, _width, _height = geometry
        return QPointF(origin_x + (x + 0.5) * scale, origin_y + (y + 0.5) * scale)

    def widget_to_image(self, side: str, point: QPointF) -> tuple[int, int] | None:
        """The nearest image pixel under widget point `point`, or None when it lies outside the side."""
        geometry = self._geometry(side)
        if geometry is None:
            return None
        scale, origin_x, origin_y, width, height = geometry
        if scale <= 0.0:
            return None
        fx = (point.x() - origin_x) / scale
        fy = (point.y() - origin_y) / scale
        if 0.0 <= fx < width and 0.0 <= fy < height:
            return math.floor(fx), math.floor(fy)
        return None

    # --- readout ----------------------------------------------------------------------------------------------------
    def pixel_readout(self, widget_pos: QPointF) -> dict:
        """The raw/display values of the image pixel under `widget_pos`, computed fresh on every call.

        Keys: `inside`, `side`, `x`, `y`, `label`, `linear`, `display`, `luma_linear`, `display_luma`, `channel`,
        `text`. Outside the active image `x/y/linear/display/luma_linear/display_luma` are None and the text says
        so; `linear` keeps full HDR precision (never clipped or quantised) and `display_luma` is the selected
        transform applied to the grey Rec.709 linear luma (not Rec.709 of the display RGB).
        """
        side = self._side
        label = SIDE_LABELS[side]
        raw = self._images.get(side)
        mapped = self.widget_to_image(side, widget_pos) if raw is not None else None
        if raw is None or mapped is None:
            return {"inside": False, "side": side, "x": None, "y": None, "label": label, "linear": None,
                    "display": None, "luma_linear": None, "display_luma": None, "channel": self._channel,
                    "text": f"{label}: outside image"}
        x, y = mapped
        linear = tuple(float(value) for value in raw[y, x])
        display = self._readout_display(linear)
        luma_linear = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
        display_luma = self._display_luma(luma_linear)
        readout = {"inside": True, "side": side, "x": x, "y": y, "label": label, "linear": linear,
                   "display": display, "luma_linear": luma_linear, "display_luma": display_luma,
                   "channel": self._channel, "text": ""}
        readout["text"] = self._format_readout(readout)
        return readout

    def readout_text(self, widget_pos: QPointF) -> str:
        """The `text` field of `pixel_readout(widget_pos)`."""
        return self.pixel_readout(widget_pos)["text"]

    def _readout_display(self, linear: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        """Display-coded RGB through the selected transform (clipped), with the raw alpha clipped to `[0, 1]`."""
        pixel = np.array([[linear]], dtype=np.float32)
        display = apply_display_transform(pixel, self._transform)[0, 0]
        return (float(display[0]), float(display[1]), float(display[2]), min(max(linear[3], 0.0), 1.0))

    def _display_luma(self, luma_linear: float) -> float:
        """The red component of the selected transform applied to the grey `(luma, luma, luma, 1)`."""
        grey = np.array([[[luma_linear, luma_linear, luma_linear, 1.0]]], dtype=np.float32)
        return float(apply_display_transform(grey, self._transform)[0, 0, 0])

    @staticmethod
    def _format_readout(readout: dict) -> str:
        """Label, pixel, linear/display RGBA and the selected channel value, six significant digits minimum."""
        linear = " ".join(f"{value:.6g}" for value in readout["linear"])
        display = " ".join(f"{value:.6g}" for value in readout["display"])
        lines = [f"{readout['label']}  x={readout['x']} y={readout['y']}",
                 f"linear RGBA: {linear}",
                 f"display RGBA: {display}",
                 f"luma linear: {readout['luma_linear']:.6g}  display: {readout['display_luma']:.6g}"]
        mode = readout["channel"]
        if mode == "Luma":
            lines.append(f"channel Luma: {readout['display_luma']:.6g}")
        elif mode == "A":
            lines.append(f"channel A: {readout['display'][3]:.6g}")
        elif mode in ("R", "G", "B"):
            lines.append(f"channel {mode}: {readout['display'][('R', 'G', 'B').index(mode)]:.6g}")
        else:
            lines.append(f"channel {mode}")
        return "\n".join(lines)

    # --- display --------------------------------------------------------------------------------------------------
    def display_qimage(self, side: str) -> QImage | None:
        """The side's current channel view as an RGBA8888 QImage with straight alpha, or None when empty.

        Conversions are cached per (side, raw array identity, transform id); repeat requests, repaints and
        channel switches reuse the entry without reconverting.
        """
        image = self._images.get(side)
        if image is None:
            return None
        key = (side, id(image), self._transform)
        entry = self._cache.get(key)
        if entry is None:
            entry = (image, self._convert(image, self._transform))
            self._cache[key] = entry
            self._conversion_count += 1
        rgba = np.ascontiguousarray(entry[1][CHANNELS.index(self._channel)])
        height, width = image.shape[:2]
        return QImage(rgba.data, width, height, width * 4, QImage.Format.Format_RGBA8888).copy()

    @staticmethod
    def _convert(image: np.ndarray, transform_id: str) -> tuple[np.ndarray, ...]:
        """The six uint8 channel views (RGB, R, G, B, A, Luma) of one raw array under one transform.

        RGB and alpha use the pinned `to_display_rgba8` quantisation; Luma is Rec.709 on the raw linear RGB
        passed through the display transform as grey, so HDR values clip only at display quantisation.
        """
        display = to_display_rgba8(image, transform_id)

        def gray(channel: np.ndarray) -> np.ndarray:
            out = np.empty((image.shape[0], image.shape[1], 4), dtype=np.uint8)
            out[..., 0] = channel
            out[..., 1] = channel
            out[..., 2] = channel
            out[..., 3] = 255
            return out

        luma = 0.2126 * image[..., 0] + 0.7152 * image[..., 1] + 0.0722 * image[..., 2]
        grey = np.stack((luma, luma, luma, np.ones_like(luma)), axis=-1).astype(np.float32)
        display_grey = apply_display_transform(grey, transform_id)[..., 0]
        luma8 = (np.round(display_grey * 65535.0).astype(np.uint32) // 257).astype(np.uint8)
        return (display, gray(display[..., 0]), gray(display[..., 1]), gray(display[..., 2]),
                gray(display[..., 3]), gray(luma8))

    # --- painting ---------------------------------------------------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        """The fixed checkerboard across the viewport with the active side drawn into its rectangle on top."""
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._checker_tile()))
        painter.drawRect(self.rect())
        image = self.display_qimage(self._side)
        rect = self.image_rect(self._side)
        if image is not None and rect is not None and not rect.isEmpty():
            painter.drawImage(rect, image)
        painter.end()

    def _checker_tile(self) -> QPixmap:
        """A two-by-two-cell tile of the fixed checker pattern, painted from widget `(0, 0)`."""
        if self._checker_pixmap is None:
            tile = QImage(2 * CHECKER_SIZE, 2 * CHECKER_SIZE, QImage.Format.Format_RGB32)
            tile.fill(QColor(*CHECKER_LIGHT))
            painter = QPainter(tile)
            dark = QColor(*CHECKER_DARK)
            painter.fillRect(CHECKER_SIZE, 0, CHECKER_SIZE, CHECKER_SIZE, dark)
            painter.fillRect(0, CHECKER_SIZE, CHECKER_SIZE, CHECKER_SIZE, dark)
            painter.end()
            self._checker_pixmap = QPixmap.fromImage(tile)
        return self._checker_pixmap
