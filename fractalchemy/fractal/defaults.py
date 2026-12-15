"""The default blank flame that *File ▸ New Fractal* and the Transform Editor start from."""

from __future__ import annotations

from ..model import Gradient
from ..model.presets import preset_gradient
from . import xform_ops
from .scene import Camera, Flame

DEFAULT_NAME = "untitled"
DEFAULT_WIDTH = 800
DEFAULT_HEIGHT = 600
DEFAULT_GRADIENT = "Yellow · cyan · magenta"


def blank_flame(name: str = DEFAULT_NAME, *, width: int = DEFAULT_WIDTH, height: int = DEFAULT_HEIGHT,
                gradient: Gradient | None = None) -> Flame:
    """One linear transform on the reference triangle, the default camera and colouring, and a bright palette.

    The camera frames the reference triangle the way Apophysis does (`scale` = `width / 4`), so the
    Transform Editor starts on a triangle of a comfortable size.
    """
    flame = Flame(name, [xform_ops.new_xform()],
                  camera=Camera(center=(0.0, 0.0), scale=width / 4.0, zoom=0.0, rotate=0.0,
                                width=width, height=height))
    flame.set_gradient(gradient if gradient is not None else preset_gradient(DEFAULT_GRADIENT))
    return flame


__all__ = ["DEFAULT_GRADIENT", "DEFAULT_HEIGHT", "DEFAULT_NAME", "DEFAULT_WIDTH", "blank_flame"]
