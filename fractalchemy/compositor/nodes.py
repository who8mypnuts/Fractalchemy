"""The compositor's node registry: typed sockets, parameters and pure-numpy processors.

Every node kind declares typed **inputs** and **outputs**.  A value travelling on a wire is one of:

================  ==============================================  =============================
socket type       array shape                                     meaning
================  ==============================================  =============================
``image``         ``(H, W, 4)`` float32                           linear, straight-alpha RGBA
``mask``          ``(H, W)`` float32                              matte, 0..1
``scalar``        ``(H, W)`` float32                              generic single-channel field
``depth``         ``(H, W)`` float32                              Z distance
``vector``        ``(H, W, C)`` float32                           motion vectors / UV map
``color``         ``(4,)`` float32                                a constant RGBA colour
================  ==============================================  =============================

The legacy 1-in / 1-out image nodes keep the socket keys ``input`` / ``output`` so older graphs,
presets and callers continue to work unchanged.  The module below stays Qt-free; the UI reads the
same registry to lay out ports, parameters and the searchable Add popup.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable, Mapping

import numpy as np
from scipy import ndimage

from .alpha import (ALPHA_EPSILON, premultiply, run_gaussian, run_premultiplied, safe_alpha, sample_plane,
                    sample_premultiplied, shift_plane, shift_premultiplied, unpremultiply)
from .colour import decode_colour_param, linear_to_srgb as _linear_to_srgb, srgb_to_linear as _srgb_to_linear
from .diagnostics import EvaluationCancelled, EvaluationDiagnostic, EvaluationError

REC709 = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
# Explicit geometry never allocates a raster larger than this in either dimension (WP3-3).
MAX_IMAGE_DIMENSION = 8192


# --- model ----------------------------------------------------------------------------------------------------
class SocketType(StrEnum):
    """The kinds of value a port can carry."""
    IMAGE = "image"
    MASK = "mask"
    SCALAR = "scalar"
    DEPTH = "depth"
    VECTOR = "vector"
    COLOR = "color"


@dataclass(frozen=True)
class SocketSpec:
    """One input or output port of a node kind.

    Attributes:
        key: Stable socket identifier within the node (stored on every link).
        label: Short text shown beside the port.
        type: The value type carried.
        required: Whether evaluation needs this input.
        variadic: Whether the port accepts several links (reserved; most nodes are fixed).
        default: Value used when an optional input is unconnected.
    """
    key: str
    label: str
    type: SocketType = SocketType.IMAGE
    required: bool = True
    variadic: bool = False
    default: Any = None


@dataclass(frozen=True)
class ParamSpec:
    """One editable parameter of a node kind.

    ``kind`` selects the editor: ``float`` (slider), ``int``, ``bool``, ``enum`` (``choices``),
    ``color`` (hex string), ``text`` or ``file``.  Numeric parameters share the slider / typed-value
    machinery; the others are edited in the Selected Node panel.

    Attributes:
        name: The parameter key stored in the graph.
        label: The text painted in the node.
        minimum: Lowest accepted value (numeric kinds).
        maximum: Highest accepted value (numeric kinds).
        default: Value of a fresh node.
        log: Whether the slider is logarithmic.
        step: A single arrow-key / fine step.
        suffix: Text after the value (`` px``).
        kind: Editor kind (see above).
        choices: The labels of an ``enum`` parameter.
    """
    name: str
    label: str
    minimum: float = 0.0
    maximum: float = 1.0
    default: Any = 0.0
    log: bool = False
    step: float = 0.01
    suffix: str = ""
    kind: str = "float"
    choices: tuple[str, ...] = ()

    def clamp(self, value: Any) -> Any:
        """`value` coerced to this parameter's kind and range."""
        if self.kind == "bool":
            return bool(value)
        if self.kind == "enum":
            text = str(value)
            return text if text in self.choices else self.default
        if self.kind == "color":
            return _normalise_colour(value, str(self.default))
        if self.kind in ("text", "file"):
            return "" if value is None else str(value)
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = float(self.default)
        number = min(float(self.maximum), max(float(self.minimum), number))
        if self.kind == "int":
            return int(round(number))
        return number

    def numeric(self) -> bool:
        """Whether this parameter uses the slider / typed-number editor."""
        return self.kind in ("float", "int")

    def fraction(self, value: Any) -> float:
        """Where `value` sits on the slider, 0..1 (logarithmic when `log`)."""
        v = float(self.clamp(value))
        if self.log:
            lo, hi = float(np.log(self.minimum)), float(np.log(self.maximum))
            return float((np.log(v) - lo) / (hi - lo))
        return float((v - float(self.minimum)) / (float(self.maximum) - float(self.minimum)))

    def value_at(self, fraction: float) -> Any:
        """The value at slider `fraction`, 0..1."""
        f = min(1.0, max(0.0, float(fraction)))
        if self.log:
            raw = float(np.exp(np.log(self.minimum) + f * (np.log(self.maximum) - np.log(self.minimum))))
        else:
            raw = float(self.minimum) + f * (float(self.maximum) - float(self.minimum))
        return int(round(raw)) if self.kind == "int" else raw

    def format(self, value: Any) -> str:
        """The compact text painted in the node."""
        if self.kind == "bool":
            return "On" if value else "Off"
        if self.kind == "color":
            return str(value)
        if self.kind in ("enum", "text", "file"):
            return str(value)
        return f"{float(value):.2f}{self.suffix}"


@dataclass(frozen=True)
class NodeKind:
    """A kind of node: its title, category, ports and parameters.

    Attributes:
        key: Identifier stored in the graph.
        title: Text shown in the node header.
        category: Grouping in the Add popup.
        params: Editable parameters, in display order.
        inputs: Input ports, in display order.
        outputs: Output ports, in display order.
        removable: False for the source Input; Output nodes are protected while only one exists.
        description: One line shown in the Add popup.
        keywords: Extra search terms.
    """
    key: str
    title: str
    category: str = "Grade"
    params: tuple[ParamSpec, ...] = ()
    inputs: tuple[SocketSpec, ...] = (SocketSpec("input", "Image", SocketType.IMAGE),)
    outputs: tuple[SocketSpec, ...] = (SocketSpec("output", "Image", SocketType.IMAGE),)
    removable: bool = True
    description: str = ""
    keywords: tuple[str, ...] = ()

    @property
    def splices_into_a_wire(self) -> bool:
        """Whether the node can be inserted inline on one image wire."""
        return (self.removable and len(self.inputs) == 1 and len(self.outputs) == 1
                and self.inputs[0].type is SocketType.IMAGE and self.outputs[0].type is SocketType.IMAGE
                and not self.inputs[0].variadic)

    def input(self, key: str) -> SocketSpec | None:
        """The input socket named `key`."""
        return next((spec for spec in self.inputs if spec.key == key), None)

    def output(self, key: str) -> SocketSpec | None:
        """The output socket named `key`."""
        return next((spec for spec in self.outputs if spec.key == key), None)

    def param(self, key: str) -> ParamSpec | None:
        """The parameter named `key`."""
        return next((spec for spec in self.params if spec.name == key), None)


IMAGE_IN = SocketSpec("input", "Image", SocketType.IMAGE)
IMAGE_OUT = SocketSpec("output", "Image", SocketType.IMAGE)
MASK_IN = SocketSpec("mask", "Mask", SocketType.MASK)
VALUE_IN = SocketSpec("input", "Value", SocketType.SCALAR)
VALUE_OUT = SocketSpec("output", "Value", SocketType.SCALAR)
MASK_OUT = SocketSpec("output", "Mask", SocketType.MASK)
MATTE_OUT = SocketSpec("matte", "Matte", SocketType.MASK)


# --- parameter / socket helpers -------------------------------------------------------------------------------
def _f(name: str, label: str, lo: float, hi: float, default: float, **kw) -> ParamSpec:
    return ParamSpec(name, label, lo, hi, default, **kw)


def _i(name: str, label: str, lo: int, hi: int, default: int, **kw) -> ParamSpec:
    return ParamSpec(name, label, lo, hi, int(default), kind="int", **kw)


def _b(name: str, label: str, default: bool = False) -> ParamSpec:
    return ParamSpec(name, label, 0.0, 1.0, bool(default), kind="bool")


def _e(name: str, label: str, choices: tuple[str, ...], default: str | None = None) -> ParamSpec:
    return ParamSpec(name, label, 0.0, len(choices) - 1.0, default or choices[0], kind="enum", choices=choices)


def _c(name: str, label: str, default: str) -> ParamSpec:
    return ParamSpec(name, label, 0.0, 1.0, default, kind="color")


def _t(name: str, label: str, default: str = "") -> ParamSpec:
    return ParamSpec(name, label, 0.0, 1.0, default, kind="text")


def _file(name: str, label: str, default: str = "") -> ParamSpec:
    return ParamSpec(name, label, 0.0, 1.0, default, kind="file")


def _image_node(key: str, title: str, category: str, params=(), inputs=(IMAGE_IN,), outputs=(IMAGE_OUT,),
                **kw) -> NodeKind:
    if isinstance(params, ParamSpec):
        params = (params,)
    if isinstance(inputs, SocketSpec):
        inputs = (inputs,)
    if isinstance(outputs, SocketSpec):
        outputs = (outputs,)
    return NodeKind(key, title, category, tuple(params), tuple(inputs), tuple(outputs), **kw)


BLEND_MODES: tuple[str, ...] = ("Over", "Add", "Subtract", "Multiply", "Screen", "Overlay", "Soft Light",
                                "Hard Light", "Difference", "Exclusion", "Min", "Max", "Divide", "Colour Dodge",
                                "Colour Burn")


# --- definitions ----------------------------------------------------------------------------------------------
_DEFINITIONS: tuple[NodeKind, ...] = (
    # --- sources ----------------------------------------------------------------------------------------------
    NodeKind("input", "Input", "Source", (), outputs=(IMAGE_OUT,), removable=False,
             description="The source image from disk"),
    NodeKind("viewer", "Output", "Output", (), inputs=(IMAGE_IN,), outputs=(), removable=False,
             description="A viewer showing the composite"),
    _image_node("color", "Color", "Source", (_c("color", "Colour", "#808080"), _f("alpha", "Alpha", 0, 1, 1)),
                inputs=(), description="A solid colour"),
    _image_node("gradient", "Gradient", "Source", (
        _e("type", "Type", ("Linear", "Radial", "Angular", "Diamond")),
        _c("color1", "Start", "#000000"), _c("color2", "End", "#ffffff"),
        _f("angle", "Angle", -180, 180, 0), _f("center_x", "Center X", 0, 1, 0.5),
        _f("center_y", "Center Y", 0, 1, 0.5)), inputs=(), description="A linear or radial ramp"),
    _image_node("checker", "Checker", "Source", (
        _i("size", "Size", 2, 400, 32, suffix=" px"), _c("color1", "Colour A", "#202020"),
        _c("color2", "Colour B", "#d0d0d0")), inputs=(), description="A checkerboard"),
    _image_node("grid", "Grid", "Source", (
        _i("size", "Size", 2, 400, 40, suffix=" px"), _i("thickness", "Thickness", 1, 40, 1),
        _c("color1", "Background", "#101010"), _c("color2", "Line", "#e0e0e0")), inputs=(),
        description="A grid of lines"),
    NodeKind("noise", "Noise", "Source", (
        _e("type", "Type", ("Fractal", "White", "Turbulence")), _f("scale", "Scale", 1, 400, 40),
        _f("detail", "Detail", 0, 8, 2, step=0.1), _i("seed", "Seed", 0, 9999, 0),
        _f("contrast", "Contrast", 0, 3, 1)), inputs=(),
        outputs=(IMAGE_OUT, SocketSpec("value", "Value", SocketType.SCALAR)),
        description="Procedural noise"),
    NodeKind("voronoi", "Voronoi", "Source", (
        _f("scale", "Scale", 2, 80, 12, step=0.1), _i("seed", "Seed", 0, 9999, 0),
        _f("jitter", "Jitter", 0, 1, 1)), inputs=(),
        outputs=(IMAGE_OUT, SocketSpec("value", "Value", SocketType.SCALAR)),
        description="Cellular texture"),
    NodeKind("wave", "Wave", "Source", (
        _f("scale", "Scale", 1, 500, 60, step=1), _f("amplitude", "Amplitude", 0, 2, 1),
        _e("direction", "Direction", ("Horizontal", "Vertical", "Radial")),
        _f("phase", "Phase", -180, 180, 0)), inputs=(),
        outputs=(IMAGE_OUT, SocketSpec("value", "Value", SocketType.SCALAR)),
        description="A sine pattern"),
    _image_node("bricks", "Bricks", "Source", (
        _i("size", "Size", 4, 400, 60, suffix=" px"), _i("mortar", "Mortar", 0, 40, 4),
        _c("color1", "Brick", "#8a4b3a"), _c("color2", "Mortar", "#d8d0c0")), inputs=(),
        description="A brick pattern"),
    NodeKind("shape", "Shape", "Source", (
        _e("shape", "Shape", ("Rectangle", "Ellipse")), _f("width", "Width", 0, 2, 0.6),
        _f("height", "Height", 0, 2, 0.6), _f("center_x", "Center X", 0, 1, 0.5),
        _f("center_y", "Center Y", 0, 1, 0.5), _f("feather", "Feather", 0, 200, 0),
        _c("color", "Colour", "#ffffff")), inputs=(),
        outputs=(IMAGE_OUT, MATTE_OUT), description="A rectangular or elliptical shape"),
    _image_node("read_image", "Read Image", "Source", (_file("path", "File"),), inputs=(),
                description="A second image from disk"),
    NodeKind("constant_mask", "Constant Mask", "Mask", (_f("value", "Value", 0, 1, 1),), inputs=(),
             outputs=(MASK_OUT,), description="A uniform matte"),
    NodeKind("noise_mask", "Noise Mask", "Mask", (
        _f("scale", "Scale", 1, 400, 40), _f("detail", "Detail", 0, 8, 2, step=0.1),
        _i("seed", "Seed", 0, 9999, 0)), inputs=(), outputs=(MASK_OUT,), description="A procedural matte"),
    NodeKind("time", "Time", "Utility", (_i("frame", "Offset", 0, 100000, 0, step=1),), inputs=(),
             outputs=(VALUE_OUT,), description="The current frame plus an offset as a value"),
    _image_node("color_ramp", "Colour Ramp", "Source", (
        _c("color1", "Start", "#000000"), _c("color2", "End", "#ffffff")),
        inputs=(VALUE_IN,), description="Map a value through a colour ramp"),

    # --- colour ----------------------------------------------------------------------------------------------
    _image_node("exposure", "Exposure", "Colour", (_f("gain", "Gain", 0.05, 8.0, 1.0, log=True, step=0.02),),
                keywords=("brightness",)),
    _image_node("gamma", "Gamma", "Colour", (_f("exponent", "Exponent", 0.2, 5.0, 1.0),), keywords=("curve",)),
    _image_node("contrast", "Contrast", "Colour", (
        _f("amount", "Amount", 0.0, 3.0, 1.0), _f("pivot", "Pivot", 0.0, 1.0, 0.5))),
    _image_node("saturation", "Saturation", "Colour", (_f("amount", "Amount", 0.0, 3.0, 1.0),),
                keywords=("desaturate", "vibrance")),
    _image_node("brightness", "Brightness", "Colour", (_f("offset", "Offset", -1.0, 1.0, 0.0),)),
    _image_node("levels", "Levels", "Colour", (
        _f("black", "Black", 0.0, 1.0, 0.0), _f("white", "White", 0.0, 1.0, 1.0),
        _f("gamma", "Gamma", 0.1, 4.0, 1.0), _i("channel", "Channel", 0, 4, 0)),
        keywords=("black point", "white point")),
    _image_node("curves", "Curves", "Colour", (
        _f("black", "Black", 0.0, 1.0, 0.0), _f("shadows", "Shadows", 0.0, 1.0, 0.25),
        _f("midtones", "Midtones", 0.0, 1.0, 0.5), _f("highlights", "Highlights", 0.0, 1.0, 0.75),
        _f("white", "White", 0.0, 1.0, 1.0)), keywords=("tone curve", "s curve")),
    _image_node("hue_saturation", "Hue / Saturation", "Colour", (
        _f("hue", "Hue", -180, 180, 0), _f("saturation", "Saturation", 0, 3, 1),
        _f("value", "Value", 0, 3, 1)), keywords=("hsv", "hsl")),
    _image_node("hue_shift", "Hue Shift", "Colour", (_f("degrees", "Degrees", -180, 180, 0),)),
    _image_node("color_balance", "Colour Balance", "Colour", (
        _f("lift_r", "Lift R", -0.5, 0.5, 0), _f("lift_g", "Lift G", -0.5, 0.5, 0),
        _f("lift_b", "Lift B", -0.5, 0.5, 0), _f("slope_r", "Slope R", 0, 2, 1),
        _f("slope_g", "Slope G", 0, 2, 1), _f("slope_b", "Slope B", 0, 2, 1)),
        keywords=("lift", "slope", "grading")),
    _image_node("white_balance", "White Balance", "Colour", (
        _f("temperature", "Temperature", -1, 1, 0), _f("tint", "Tint", -1, 1, 0))),
    _image_node("cdl", "CDL", "Colour", (
        _f("slope", "Slope", 0, 4, 1), _f("offset", "Offset", -1, 1, 0),
        _f("power", "Power", 0.1, 4, 1), _f("saturation", "Saturation", 0, 3, 1)),
        keywords=("asc", "grade")),
    _image_node("channel_mixer", "Channel Mixer", "Colour", (
        _f("rr", "R ← R", 0, 2, 1), _f("rg", "R ← G", 0, 2, 0), _f("rb", "R ← B", 0, 2, 0),
        _f("gr", "G ← R", 0, 2, 0), _f("gg", "G ← G", 0, 2, 1), _f("gb", "G ← B", 0, 2, 0),
        _f("br", "B ← R", 0, 2, 0), _f("bg", "B ← G", 0, 2, 0), _f("bb", "B ← B", 0, 2, 1))),
    _image_node("invert", "Invert", "Colour", (
        _e("channels", "Channels", ("RGB", "Alpha", "RGB and Alpha"))),
        keywords=("negate",)),
    _image_node("posterize", "Posterize", "Colour", (_i("levels", "Levels", 2, 64, 8),)),
    _image_node("threshold", "Threshold", "Colour", (
        _f("threshold", "Threshold", 0, 1, 0.5), _f("softness", "Softness", 0, 1, 0))),
    _image_node("solarize", "Solarize", "Colour", (_f("threshold", "Threshold", 0, 1, 0.5),)),
    _image_node("tint", "Tint", "Colour", (
        _c("color", "Colour", "#c08060"), _f("amount", "Amount", 0, 1, 0.5))),
    _image_node("vibrance", "Vibrance", "Colour", (_f("amount", "Amount", -1, 2, 0.5),)),
    _image_node("split_toning", "Split Toning", "Colour", (
        _c("shadow", "Shadow", "#304060"), _c("highlight", "Highlight", "#e0b080"),
        _f("balance", "Balance", 0, 1, 0.5), _f("amount", "Amount", 0, 1, 1))),
    _image_node("desaturate", "Desaturate", "Colour", (
        _e("mode", "Mode", ("Luma (Rec.709)", "Average", "Max", "Min")),
        _f("amount", "Amount", 0, 1, 1)), keywords=("black and white", "monochrome")),
    _image_node("gradient_map", "Gradient Map", "Colour", (
        _c("color1", "Low", "#000000"), _c("color2", "High", "#ffffff"),
        _f("amount", "Amount", 0, 1, 1))),
    _image_node("clamp", "Clamp", "Colour", (
        _f("minimum", "Minimum", 0, 1, 0), _f("maximum", "Maximum", 0, 1, 1),
        _f("softness", "Softness", 0, 1, 0))),
    _image_node("tonemap", "Tonemap", "Colour", (
        _e("mode", "Mode", ("Reinhard", "Filmic", "Exponential")),
        _f("exposure", "Exposure", -5, 5, 0)), keywords=("hdr",)),
    _image_node("color_space", "Colour Space", "Colour", (
        _e("mode", "Mode", ("sRGB → linear", "Linear → sRGB"))),
        keywords=("gamma", "srgb")),
    _image_node("false_color", "False Colour", "Colour", (), keywords=("exposure check", "zebra")),
    _image_node("bleach_bypass", "Bleach Bypass", "Colour", (_f("amount", "Amount", 0, 1, 1),)),
    _image_node("color_suppress", "Colour Suppress", "Colour", (
        _f("hue", "Hue", -180, 180, 120), _f("amount", "Amount", 0, 1, 1))),

    # --- channels ---------------------------------------------------------------------------------------------
    NodeKind("separate_rgba", "Separate RGBA", "Channels", (), inputs=(IMAGE_IN,),
             outputs=(SocketSpec("r", "R", SocketType.SCALAR), SocketSpec("g", "G", SocketType.SCALAR),
                      SocketSpec("b", "B", SocketType.SCALAR), SocketSpec("a", "A", SocketType.SCALAR)),
             description="Split an image into four value outputs"),
    NodeKind("combine_rgba", "Combine RGBA", "Channels", (),
             inputs=(SocketSpec("r", "R", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("g", "G", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("b", "B", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("a", "A", SocketType.SCALAR, False, default=1.0)),
             outputs=(IMAGE_OUT,), description="Pack four value inputs into an image"),
    NodeKind("separate_rgb", "Separate RGB", "Channels", (), inputs=(IMAGE_IN,),
             outputs=(SocketSpec("r", "R", SocketType.SCALAR), SocketSpec("g", "G", SocketType.SCALAR),
                      SocketSpec("b", "B", SocketType.SCALAR)), description="Split the colour channels"),
    NodeKind("combine_rgb", "Combine RGB", "Channels", (),
             inputs=(SocketSpec("r", "R", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("g", "G", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("b", "B", SocketType.SCALAR, False, default=0.0)),
             outputs=(IMAGE_OUT,), description="Pack three value inputs into an image"),
    NodeKind("separate_hsva", "Separate HSVA", "Channels", (), inputs=(IMAGE_IN,),
             outputs=(SocketSpec("h", "H", SocketType.SCALAR), SocketSpec("s", "S", SocketType.SCALAR),
                      SocketSpec("v", "V", SocketType.SCALAR), SocketSpec("a", "A", SocketType.SCALAR)),
             description="Split HSV and alpha"),
    NodeKind("combine_hsva", "Combine HSVA", "Channels", (),
             inputs=(SocketSpec("h", "H", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("s", "S", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("v", "V", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("a", "A", SocketType.SCALAR, False, default=1.0)),
             outputs=(IMAGE_OUT,), description="Pack HSV and alpha"),
    _image_node("shuffle", "Shuffle", "Channels", (
        _e("r", "R from", ("R", "G", "B", "A", "Luma", "0", "1")),
        _e("g", "G from", ("R", "G", "B", "A", "Luma", "0", "1"), "G"),
        _e("b", "B from", ("R", "G", "B", "A", "Luma", "0", "1"), "B"),
        _e("a", "A from", ("R", "G", "B", "A", "Luma", "0", "1"), "A")),
        keywords=("channel copy",)),
    _image_node("set_alpha", "Set Alpha", "Channels", (), inputs=(IMAGE_IN, MASK_IN),
                description="Replace alpha from a matte"),
    NodeKind("alpha_from_luma", "Alpha from Luma", "Channels", (), inputs=(IMAGE_IN,),
             outputs=(IMAGE_OUT, MATTE_OUT), description="Derive a matte from luminance"),
    _image_node("invert_alpha", "Invert Alpha", "Channels", ()),
    _image_node("premultiply", "Premultiply", "Channels", ()),
    _image_node("unpremultiply", "Unpremultiply", "Channels", ()),
    _image_node("copy_alpha", "Copy Alpha", "Channels", (), inputs=(IMAGE_IN, SocketSpec("source", "Source", SocketType.IMAGE))),
    _image_node("copy_rgb", "Copy RGB", "Channels", (), inputs=(IMAGE_IN, SocketSpec("source", "Source", SocketType.IMAGE))),
    _image_node("channel_boolean", "Channel Boolean", "Channels", (
        _e("operation", "Operation", ("Add", "Subtract", "Multiply", "Divide", "Min", "Max", "Difference")),
        _f("value", "Value", -2, 2, 1)),
        inputs=(IMAGE_IN, SocketSpec("b", "B", SocketType.IMAGE, False))),
    _image_node("set_channel", "Set Channel", "Channels", (
        _e("channel", "Channel", ("R", "G", "B", "A")), _f("value", "Value", -2, 2, 1))),
    NodeKind("extract_pass", "Extract Pass", "Channels", (
        _e("channel", "Channel", ("R", "G", "B", "A", "Luma")),), inputs=(IMAGE_IN,),
        outputs=(SocketSpec("value", "Value", SocketType.SCALAR),), description="One channel as a value"),
    NodeKind("combine_pass", "Combine Pass", "Channels", (),
             inputs=(SocketSpec("r", "R", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("g", "G", SocketType.SCALAR, False, default=0.0),
                     SocketSpec("b", "B", SocketType.SCALAR, False, default=0.0)),
             outputs=(IMAGE_OUT,), description="Three values as a greyscale image"),
    _image_node("alpha_threshold", "Alpha Threshold", "Channels", (
        _f("threshold", "Threshold", 0, 1, 0.5), _f("softness", "Softness", 0, 1, 0))),

    # --- transform --------------------------------------------------------------------------------------------
    _image_node("transform", "Transform", "Transform", (
        _f("translate_x", "Translate X", -2000, 2000, 0, step=1), _f("translate_y", "Translate Y", -2000, 2000, 0, step=1),
        _f("rotate", "Rotate", -180, 180, 0), _f("scale", "Scale", 0.01, 10, 1, log=True, step=0.01),
        _f("center_x", "Center X", 0, 1, 0.5), _f("center_y", "Center Y", 0, 1, 0.5),
        _e("filter", "Filter", ("Bilinear", "Nearest", "Bicubic"))), keywords=("move", "rotate", "scale")),
    _image_node("crop", "Crop", "Transform", (
        _f("x", "X", 0, 1, 0), _f("y", "Y", 0, 1, 0), _f("width", "Width", 0, 1, 1),
        _f("height", "Height", 0, 1, 1), _f("feather", "Feather", 0, 200, 0))),
    _image_node("resize", "Resize", "Transform", (
        _i("width", "Width", 1, 8192, 1920, suffix=" px"), _i("height", "Height", 1, 8192, 1080, suffix=" px"),
        _e("filter", "Filter", ("Bilinear", "Nearest", "Bicubic"))), keywords=("scale", "resample")),
    _image_node("reformat", "Reformat", "Transform", (
        _i("width", "Width", 1, 8192, 1920), _i("height", "Height", 1, 8192, 1080),
        _e("fit", "Fit", ("Stretch", "Fit", "Fill"))), keywords=("fit", "letterbox")),
    _image_node("corner_pin", "Corner Pin", "Transform", (
        _f("x0", "Top left X", -1, 2, 0), _f("y0", "Top left Y", -1, 2, 0),
        _f("x1", "Top right X", -1, 2, 1), _f("y1", "Top right Y", -1, 2, 0),
        _f("x2", "Bottom right X", -1, 2, 1), _f("y2", "Bottom right Y", -1, 2, 1),
        _f("x3", "Bottom left X", -1, 2, 0), _f("y3", "Bottom left Y", -1, 2, 1)),
        keywords=("perspective", "warp")),
    _image_node("mirror", "Mirror", "Transform", (
        _e("axis", "Axis", ("Horizontal", "Vertical", "Both")),)),
    _image_node("rotate90", "Rotate 90", "Transform", (
        _e("turns", "Turns", ("0°", "90°", "180°", "270°")),)),
    _image_node("offset_wrap", "Offset / Wrap", "Transform", (
        _f("x", "Offset X", -2000, 2000, 0, step=1), _f("y", "Offset Y", -2000, 2000, 0, step=1),
        _b("wrap", "Wrap", True))),
    _image_node("tile", "Tile", "Transform", (
        _i("x", "Tiles X", 1, 16, 2), _i("y", "Tiles Y", 1, 16, 2), _b("mirror", "Mirror", False))),
    _image_node("border_extend", "Border Extend", "Transform", (
        _i("left", "Left", 0, 500, 16), _i("right", "Right", 0, 500, 16),
        _i("top", "Top", 0, 500, 16), _i("bottom", "Bottom", 0, 500, 16),
        _e("mode", "Mode", ("Edge", "Wrap", "Transparent")))),
    _image_node("shear", "Shear", "Transform", (
        _f("x", "X", -2, 2, 0), _f("y", "Y", -2, 2, 0))),
    _image_node("polar", "Polar Coordinates", "Transform", (
        _e("mode", "Mode", ("Linear → Polar", "Polar → Linear")),)),
    _image_node("kaleidoscope", "Kaleidoscope", "Transform", (
        _i("segments", "Segments", 2, 32, 6), _f("angle", "Angle", -180, 180, 0))),
    _image_node("twirl", "Twirl", "Transform", (
        _f("amount", "Amount", -10, 10, 2), _f("radius", "Radius", 0, 2, 0.5))),
    _image_node("ripple", "Ripple", "Transform", (
        _f("amplitude", "Amplitude", 0, 200, 20), _f("wavelength", "Wavelength", 2, 500, 100),
        _f("phase", "Phase", -180, 180, 0),
        _e("direction", "Direction", ("Horizontal", "Vertical", "Radial")))),
    _image_node("displace", "Displace", "Transform", (_f("amount", "Amount", -500, 500, 20),),
                inputs=(IMAGE_IN, SocketSpec("vector", "Vector", SocketType.VECTOR))),
    _image_node("stmap", "STMap", "Transform", (), inputs=(IMAGE_IN, SocketSpec("vector", "UV", SocketType.VECTOR))),
    _image_node("lens_distortion", "Lens Distortion", "Transform", (
        _f("k1", "K1", -1, 1, 0.2), _f("k2", "K2", -1, 1, 0),
        _f("center_x", "Center X", 0, 1, 0.5), _f("center_y", "Center Y", 0, 1, 0.5))),

    # --- filters ----------------------------------------------------------------------------------------------
    _image_node("blur", "Blur", "Filter", (_f("radius", "Radius", 0.0, 100.0, 0.0, step=0.25, suffix=" px"),),
                keywords=("gaussian", "soften")),
    _image_node("box_blur", "Box Blur", "Filter", (_f("radius", "Radius", 0, 100, 4, step=0.25, suffix=" px"),)),
    _image_node("median", "Median", "Filter", (_i("size", "Size", 1, 31, 3),), keywords=("despeckle",)),
    _image_node("bilateral", "Surface Blur", "Filter", (
        _f("sigma_color", "Colour", 0, 1, 0.1), _f("sigma_space", "Space", 0, 100, 5, step=0.5)),
        keywords=("bilateral", "denoise")),
    _image_node("defocus", "Defocus", "Filter", (
        _f("radius", "Radius", 0, 100, 8, step=0.25), _f("focus", "Focus depth", 0, 100, 10),
        _f("range", "Depth range", 0.01, 100, 5)),
        inputs=(IMAGE_IN, SocketSpec("depth", "Depth", SocketType.DEPTH, False)), keywords=("bokeh", "dof")),
    _image_node("motion_blur", "Motion Blur", "Filter", (
        _f("length", "Length", 0, 200, 20, step=0.5), _f("angle", "Angle", -180, 180, 0))),
    _image_node("directional_blur", "Directional Blur", "Filter", (
        _f("length", "Length", 0, 200, 20, step=0.5), _f("angle", "Angle", -180, 180, 0))),
    _image_node("zoom_blur", "Zoom Blur", "Filter", (
        _f("amount", "Amount", 0, 1, 0.2), _f("center_x", "Center X", 0, 1, 0.5),
        _f("center_y", "Center Y", 0, 1, 0.5))),
    _image_node("radial_blur", "Radial Blur", "Filter", (
        _f("amount", "Amount", 0, 180, 20), _f("center_x", "Center X", 0, 1, 0.5),
        _f("center_y", "Center Y", 0, 1, 0.5)), keywords=("spin",)),
    _image_node("glow", "Glow", "Filter", (
        _f("threshold", "Threshold", 0, 4, 1), _f("radius", "Radius", 0, 100, 20, step=0.25),
        _f("intensity", "Intensity", 0, 5, 1)), keywords=("bloom",)),
    _image_node("fog_glow", "Fog Glow", "Filter", (
        _f("threshold", "Threshold", 0, 4, 1), _f("radius", "Radius", 0, 200, 40, step=0.25),
        _f("intensity", "Intensity", 0, 5, 1))),
    _image_node("streaks", "Streaks", "Filter", (
        _f("threshold", "Threshold", 0, 4, 1), _f("length", "Length", 0, 500, 100, step=0.5),
        _f("angle", "Angle", -180, 180, 0)), keywords=("anamorphic", "star")),
    _image_node("high_pass", "High Pass", "Filter", (_f("radius", "Radius", 0, 100, 5, step=0.25),)),
    _image_node("low_pass", "Low Pass", "Filter", (_f("radius", "Radius", 0, 100, 5, step=0.25),)),
    _image_node("sharpen", "Sharpen", "Filter", (
        _f("radius", "Radius", 0, 50, 2, step=0.1), _f("amount", "Amount", 0, 5, 1)),
        keywords=("unsharp mask",)),
    _image_node("edge_detect", "Edge Detect", "Filter", (
        _e("mode", "Mode", ("Sobel", "Laplacian", "Prewitt")),)),
    _image_node("emboss", "Emboss", "Filter", (
        _f("strength", "Strength", 0, 5, 1), _f("angle", "Angle", -180, 180, 45))),
    _image_node("erode", "Erode", "Filter", (_i("size", "Size", 0, 50, 2),)),
    _image_node("dilate", "Dilate", "Filter", (_i("size", "Size", 0, 50, 2),)),
    _image_node("open", "Open", "Filter", (_i("size", "Size", 0, 50, 2),)),
    _image_node("close", "Close", "Filter", (_i("size", "Size", 0, 50, 2),)),
    _image_node("denoise", "Denoise", "Filter", (
        _f("strength", "Strength", 0, 1, 0.5), _i("size", "Size", 1, 9, 3))),
    _image_node("pixelate", "Pixelate", "Filter", (_i("size", "Size", 1, 200, 8),), keywords=("mosaic",)),
    _image_node("diffusion", "Diffusion", "Filter", (
        _f("radius", "Radius", 0, 100, 20, step=0.25), _f("intensity", "Intensity", 0, 2, 0.5))),

    # --- composite --------------------------------------------------------------------------------------------
    _image_node("mix", "Mix", "Composite", (
        _e("blend", "Blend", BLEND_MODES), _f("factor", "Factor", 0, 1, 1)),
        inputs=(SocketSpec("fg", "Foreground", SocketType.IMAGE), SocketSpec("bg", "Background", SocketType.IMAGE),
                SocketSpec("mask", "Mask", SocketType.MASK, False)), keywords=("blend",)),
    _image_node("merge", "Merge", "Composite", (
        _e("operation", "Operation", BLEND_MODES), _f("mix", "Mix", 0, 1, 1)),
        inputs=(SocketSpec("a", "A", SocketType.IMAGE), SocketSpec("b", "B", SocketType.IMAGE),
                SocketSpec("mask", "Mask", SocketType.MASK, False))),
    _image_node("alpha_over", "Alpha Over", "Composite", (_f("factor", "Factor", 0, 1, 1),),
                inputs=(SocketSpec("fg", "Foreground", SocketType.IMAGE), SocketSpec("bg", "Background", SocketType.IMAGE),
                        SocketSpec("mask", "Mask", SocketType.MASK, False))),
    _image_node("alpha_under", "Alpha Under", "Composite", (_f("factor", "Factor", 0, 1, 1),),
                inputs=(SocketSpec("fg", "Foreground", SocketType.IMAGE), SocketSpec("bg", "Background", SocketType.IMAGE),
                        SocketSpec("mask", "Mask", SocketType.MASK, False))),
    _image_node("porter_duff", "Porter-Duff", "Composite", (
        _e("mode", "Mode", ("Over", "In", "Out", "Atop", "Xor", "Under")),),
        inputs=(SocketSpec("fg", "Foreground", SocketType.IMAGE), SocketSpec("bg", "Background", SocketType.IMAGE))),
    _image_node("switch", "Switch", "Composite", (_i("index", "Index", 1, 4, 1),),
                inputs=tuple(SocketSpec(f"input{i}", f"Input {i}", SocketType.IMAGE) for i in range(1, 5))),
    _image_node("key_mix", "Key Mix", "Composite", (), inputs=(
        SocketSpec("fg", "Foreground", SocketType.IMAGE), SocketSpec("bg", "Background", SocketType.IMAGE),
        MASK_IN)),
    NodeKind("z_combine", "Z Combine", "Composite", (
        _f("mix", "Mix", 0, 1, 1),),
        inputs=(SocketSpec("image_a", "Image A", SocketType.IMAGE),
                SocketSpec("depth_a", "Depth A", SocketType.DEPTH),
                SocketSpec("image_b", "Image B", SocketType.IMAGE),
                SocketSpec("depth_b", "Depth B", SocketType.DEPTH)),
        outputs=(IMAGE_OUT, SocketSpec("depth", "Depth", SocketType.DEPTH)),
        description="Merge by depth"),
    _image_node("depth_merge", "Depth Merge", "Composite", (),
                inputs=(SocketSpec("image_a", "Image A", SocketType.IMAGE),
                        SocketSpec("depth_a", "Depth A", SocketType.DEPTH),
                        SocketSpec("image_b", "Image B", SocketType.IMAGE),
                        SocketSpec("depth_b", "Depth B", SocketType.DEPTH))),
    _image_node("dissolve", "Dissolve", "Composite", (_f("factor", "Factor", 0, 1, 0.5),),
                inputs=(SocketSpec("a", "A", SocketType.IMAGE), SocketSpec("b", "B", SocketType.IMAGE))),
    _image_node("difference", "Difference", "Composite", (_f("gain", "Amount", 0, 10, 1),),
                inputs=(SocketSpec("a", "A", SocketType.IMAGE), SocketSpec("b", "B", SocketType.IMAGE)),
                keywords=("compare",)),
    _image_node("light_wrap", "Light Wrap", "Composite", (
        _f("radius", "Radius", 0, 200, 30, step=0.25), _f("intensity", "Intensity", 0, 2, 0.6)),
        inputs=(SocketSpec("fg", "Foreground", SocketType.IMAGE), SocketSpec("bg", "Background", SocketType.IMAGE),
                SocketSpec("mask", "Mask", SocketType.MASK, False))),
    _image_node("drop_shadow", "Drop Shadow", "Composite", (
        _f("offset_x", "Offset X", -500, 500, 20, step=1), _f("offset_y", "Offset Y", -500, 500, 20, step=1),
        _f("blur", "Blur", 0, 100, 12, step=0.25), _f("opacity", "Opacity", 0, 1, 0.6),
        _c("color", "Colour", "#000000")),
        inputs=(IMAGE_IN, SocketSpec("mask", "Mask", SocketType.MASK, False))),
    _image_node("stroke", "Stroke", "Composite", (
        _i("width", "Width", 0, 100, 4), _c("color", "Colour", "#ffffff")),
        inputs=(IMAGE_IN, SocketSpec("mask", "Mask", SocketType.MASK, False))),
    _image_node("texture_overlay", "Texture Overlay", "Composite", (
        _e("mode", "Mode", ("Overlay", "Multiply", "Screen", "Soft Light")), _f("factor", "Factor", 0, 1, 1)),
        inputs=(IMAGE_IN, SocketSpec("texture", "Texture", SocketType.IMAGE),
                SocketSpec("mask", "Mask", SocketType.MASK, False))),
    _image_node("premultiplied_merge", "Premultiplied Merge", "Composite", (_f("factor", "Factor", 0, 1, 1),),
                inputs=(SocketSpec("fg", "Foreground", SocketType.IMAGE),
                        SocketSpec("bg", "Background", SocketType.IMAGE))),

    # --- masks ------------------------------------------------------------------------------------------------
    NodeKind("rectangle_mask", "Rectangle Mask", "Mask", (
        _f("width", "Width", 0, 2, 1), _f("height", "Height", 0, 2, 1),
        _f("center_x", "Center X", 0, 1, 0.5), _f("center_y", "Center Y", 0, 1, 0.5),
        _f("feather", "Feather", 0, 200, 0)), inputs=(), outputs=(MASK_OUT,), description="A rectangular matte"),
    NodeKind("ellipse_mask", "Ellipse Mask", "Mask", (
        _f("width", "Width", 0, 2, 1), _f("height", "Height", 0, 2, 1),
        _f("center_x", "Center X", 0, 1, 0.5), _f("center_y", "Center Y", 0, 1, 0.5),
        _f("feather", "Feather", 0, 200, 0)), inputs=(), outputs=(MASK_OUT,), description="An elliptical matte"),
    NodeKind("mask_combine", "Mask Combine", "Mask", (
        _e("operation", "Operation", ("Union", "Intersect", "Subtract", "Difference")),),
        inputs=(SocketSpec("a", "A", SocketType.MASK), SocketSpec("b", "B", SocketType.MASK)),
        outputs=(MASK_OUT,), description="Boolean mattes"),
    NodeKind("mask_blur", "Mask Blur", "Mask", (_f("radius", "Radius", 0, 200, 8, step=0.25),),
             inputs=(MASK_IN,), outputs=(MASK_OUT,), description="Feather a matte"),
    NodeKind("mask_levels", "Mask Levels", "Mask", (
        _f("black", "Black", 0, 1, 0), _f("white", "White", 0, 1, 1), _f("gamma", "Gamma", 0.1, 4, 1),
        _b("invert", "Invert", False)), inputs=(MASK_IN,), outputs=(MASK_OUT,)),
    NodeKind("luma_key", "Luma Key", "Mask", (
        _f("low", "Low", 0, 1, 0.2), _f("high", "High", 0, 1, 0.8), _f("softness", "Softness", 0, 1, 0.1)),
        inputs=(IMAGE_IN,), outputs=(IMAGE_OUT, MATTE_OUT), description="Key by luminance"),
    NodeKind("chroma_key", "Chroma Key", "Mask", (
        _c("key", "Key colour", "#00ff00"), _f("tolerance", "Tolerance", 0, 1, 0.15),
        _f("softness", "Softness", 0, 1, 0.05), _f("despill", "Despill", 0, 1, 0.5)),
        inputs=(IMAGE_IN, SocketSpec("clean", "Clean plate", SocketType.IMAGE, False)),
        outputs=(IMAGE_OUT, MATTE_OUT), keywords=("green screen", "blue screen", "keying")),
    NodeKind("difference_key", "Difference Key", "Mask", (
        _f("tolerance", "Tolerance", 0, 1, 0.1),),
        inputs=(IMAGE_IN, SocketSpec("clean", "Clean plate", SocketType.IMAGE)),
        outputs=(MASK_OUT,), description="Matte from a clean plate"),
    _image_node("despill", "Despill", "Mask", (_f("strength", "Strength", 0, 1, 0.5),),
                inputs=(IMAGE_IN, MASK_IN)),
    _image_node("spill_suppress", "Spill Suppress", "Mask", (_f("strength", "Strength", 0, 1, 0.5),)),
    NodeKind("matte_cleanup", "Matte Cleanup", "Mask", (
        _i("erode", "Erode", 0, 50, 0), _i("dilate", "Dilate", 0, 50, 0),
        _f("blur", "Blur", 0, 100, 0, step=0.25)), inputs=(MASK_IN,), outputs=(MASK_OUT,)),
    _image_node("edge_extend", "Edge Extend", "Mask", (
        _f("radius", "Radius", 0, 100, 4, step=0.25),),
        inputs=(IMAGE_IN, MASK_IN), keywords=("edge blur",)),
    _image_node("holdout", "Holdout", "Mask", (), inputs=(IMAGE_IN, MASK_IN)),
    NodeKind("alpha_matte", "Alpha Matte", "Mask", (), inputs=(IMAGE_IN,), outputs=(MASK_OUT,)),
    _image_node("mask_mix", "Mask Mix", "Mask", (), inputs=(IMAGE_IN, MASK_IN)),
    NodeKind("matte_from_depth", "Matte from Depth", "Mask", (
        _f("near", "Near", 0, 100, 5), _f("far", "Far", 0, 100, 20)),
        inputs=(SocketSpec("depth", "Depth", SocketType.DEPTH),), outputs=(MASK_OUT,)),

    # --- utility ----------------------------------------------------------------------------------------------
    NodeKind("math", "Math", "Utility", (
        _e("operation", "Operation", ("Add", "Subtract", "Multiply", "Divide", "Power", "Min", "Max", "Absolute")),
        _f("value", "Value", -10, 10, 1)), inputs=(VALUE_IN, SocketSpec("b", "B", SocketType.SCALAR, False)),
        outputs=(VALUE_OUT,), description="Arithmetic on values"),
    NodeKind("map_range", "Map Range", "Utility", (
        _f("from_min", "From min", -10, 10, 0), _f("from_max", "From max", -10, 10, 1),
        _f("to_min", "To min", -10, 10, 0), _f("to_max", "To max", -10, 10, 1)),
        inputs=(VALUE_IN,), outputs=(VALUE_OUT,)),
    NodeKind("scalar_clamp", "Value Clamp", "Utility", (
        _f("minimum", "Minimum", -10, 10, 0), _f("maximum", "Maximum", -10, 10, 1)),
        inputs=(VALUE_IN,), outputs=(VALUE_OUT,)),
    NodeKind("scalar_mix", "Value Mix", "Utility", (
        _f("factor", "Factor", 0, 1, 0.5),),
        inputs=(VALUE_IN, SocketSpec("b", "B", SocketType.SCALAR),
                SocketSpec("mask", "Mask", SocketType.MASK, False)), outputs=(VALUE_OUT,)),
    NodeKind("compare", "Compare", "Utility", (
        _e("operator", "Operator", ("Greater", "Less", "Equal", "Not Equal")),
        _f("threshold", "Threshold", -10, 10, 0)),
        inputs=(VALUE_IN, SocketSpec("b", "B", SocketType.SCALAR)), outputs=(VALUE_OUT,)),
    NodeKind("switch_data", "Switch Value", "Utility", (_i("index", "Index", 1, 4, 1),),
             inputs=tuple(SocketSpec(f"input{i}", f"Input {i}", SocketType.SCALAR) for i in range(1, 5)),
             outputs=(VALUE_OUT,)),
    NodeKind("value", "Value", "Utility", (_f("value", "Value", -10, 10, 0),), inputs=(),
             outputs=(VALUE_OUT,), description="A constant value"),
)


def _normalise_colour(value: Any, fallback: str) -> str:
    """A ``#rrggbb`` / ``#rrggbbaa`` string, accepting a sequence too."""
    if isinstance(value, (tuple, list)) and len(value) >= 3:
        parts = [max(0, min(255, int(round(float(c) * 255)))) if float(c) <= 1.0 else max(0, min(255, int(c)))
                 for c in value[:4]]
        if len(parts) == 3:
            return "#" + "".join(f"{p:02x}" for p in parts)
        return "#" + "".join(f"{p:02x}" for p in parts)
    text = str(value or "").strip()
    if text.startswith("#") and len(text) in (4, 5, 7, 9):
        try:
            int(text[1:], 16)
        except ValueError:
            return fallback
        if len(text) in (4, 5):                     # expand #rgb / #rgba
            return "#" + "".join(ch * 2 for ch in text[1:])
        return text.lower()
    return fallback


def parse_colour(value: Any, fallback: str = "#000000") -> str:
    """A colour as a normalised ``#rrggbb`` / ``#rrggbbaa`` string."""
    return _normalise_colour(value, fallback)


def _colour(value: Any, fallback: str = "#000000") -> np.ndarray:
    """A display-coded hex / sequence colour decoded once to a linear float32 RGBA vector.

    Colour parameters stay stored and displayed as ``#rrggbb`` / ``#rrggbbaa`` sRGB hex; every pixel
    processor consumes them through this helper, which delegates to the shared `decode_colour_param`
    (RGB gets the sRGB EOTF, alpha is left untouched).  A colour value arriving on a socket is already
    linear and must go through `to_colour` instead, never through this decoder.
    """
    return decode_colour_param(value, fallback)


NODE_KINDS: dict[str, NodeKind] = {kind.key: kind for kind in _DEFINITIONS}
ADDABLE_KINDS: tuple[NodeKind, ...] = tuple(kind for kind in _DEFINITIONS if kind.key not in ("input", "viewer"))


def required_inputs(kind: str, params: Mapping[str, Any] | None = None) -> tuple[str, ...]:
    """The input socket keys evaluation and validation require for `kind` in declaration order.

    Most kinds require their declared required sockets; ``switch`` / ``switch_data`` require only the
    clamped selected ``input{index}`` socket, so unselected branches stay optional and are never pulled.
    An unknown kind raises :class:`KeyError` rather than falling back silently.
    """
    spec = NODE_KINDS[kind]
    if kind in ("switch", "switch_data"):
        return (f"input{_switch_index(params if params is not None else {})}",)
    return tuple(socket.key for socket in spec.inputs if socket.required)


def is_spliceable(kind: str) -> bool:
    """Whether `kind` is a single-image-in / single-image-out node that can bypass inline.

    Derived from the declared socket specs rather than a name list: an unknown kind, the protected
    ``input`` / ``viewer`` kinds, generators, multi-socket combines/separators and scalar utilities
    are not spliceable.
    """
    spec = NODE_KINDS.get(kind)
    if spec is None or kind in ("input", "viewer"):
        return False
    return (len(spec.inputs) == 1 and len(spec.outputs) == 1
            and spec.inputs[0].type is SocketType.IMAGE and spec.outputs[0].type is SocketType.IMAGE)


GRADING_KINDS = ADDABLE_KINDS                     # backwards-compatible name

# --- WP2 alpha classifications ----------------------------------------------------------------------------------
# Every node kind is audited into one of five alpha families.  The lists are deliberately explicit: adding a new
# kind to `_DEFINITIONS` without adding it here leaves `ALPHA_CLASSIFICATIONS` short of `set(NODE_KINDS)`, which the
# coverage guard (`alpha_coverage_problems`) and its test report instead of silently defaulting it to pointwise.
_ALPHA_FAMILIES: dict[str, frozenset[str]] = {
    # Values that carry no image alpha semantics: pure data/control inputs and scalar utilities.
    "raw": frozenset({
        "input", "viewer", "time", "value", "math", "map_range", "scalar_clamp", "scalar_mix", "compare",
        "switch_data",
    }),
    # Neighbourhood / morphological filters; they must run premultiplied or keep plain 2-D matte planes.
    "spatial": frozenset({
        "blur", "box_blur", "median", "bilateral", "defocus", "motion_blur", "directional_blur", "zoom_blur",
        "radial_blur", "glow", "fog_glow", "streaks", "high_pass", "low_pass", "sharpen", "diffusion", "denoise",
        "pixelate", "erode", "dilate", "open", "close", "edge_detect", "emboss", "mask_blur", "matte_cleanup",
        "edge_extend",
    }),
    # Multi-input blend / compositing nodes using the shared straight-alpha source-over maths.
    "composite": frozenset({
        "mix", "merge", "alpha_over", "alpha_under", "porter_duff", "key_mix", "drop_shadow", "stroke",
        "texture_overlay", "difference", "dissolve", "light_wrap", "premultiplied_merge", "z_combine",
        "depth_merge",
    }),
    # Geometry / resampling nodes that explicitly sample or reformat an image (lossless flips still stay per-channel).
    "explicit": frozenset({
        "transform", "crop", "resize", "reformat", "corner_pin", "mirror", "rotate90", "offset_wrap", "tile",
        "border_extend", "shear", "polar", "kaleidoscope", "twirl", "ripple", "displace", "stmap",
        "lens_distortion",
    }),
    # Pointwise generators, grades, channel/mask/key/utility operations and the explicit premultiply wrappers.
    "pointwise": frozenset({
        "color", "gradient", "checker", "grid", "noise", "voronoi", "wave", "bricks", "shape", "read_image",
        "constant_mask", "noise_mask", "color_ramp", "exposure", "gamma", "contrast", "saturation", "brightness",
        "levels", "curves", "hue_saturation", "hue_shift", "color_balance", "white_balance", "cdl", "channel_mixer",
        "invert", "posterize", "threshold", "solarize", "tint", "vibrance", "split_toning", "desaturate",
        "gradient_map", "clamp", "tonemap", "color_space", "false_color", "bleach_bypass", "color_suppress",
        "separate_rgba", "combine_rgba", "separate_rgb", "combine_rgb", "separate_hsva", "combine_hsva", "shuffle",
        "set_alpha", "alpha_from_luma", "invert_alpha", "premultiply", "unpremultiply", "copy_alpha", "copy_rgb",
        "channel_boolean", "set_channel", "extract_pass", "combine_pass", "alpha_threshold", "switch",
        "rectangle_mask", "ellipse_mask", "mask_combine", "mask_levels", "luma_key", "chroma_key", "difference_key",
        "despill", "spill_suppress", "holdout", "alpha_matte", "mask_mix", "matte_from_depth",
    }),
}
ALPHA_CATEGORIES = frozenset({"pointwise", "spatial", "composite", "explicit", "raw"})
ALPHA_CLASSIFICATIONS: dict[str, str] = {
    kind: category for category, kinds in _ALPHA_FAMILIES.items() for kind in kinds
}


def alpha_category(kind: str) -> str:
    """The audited alpha family of `kind`; an unknown kind raises `KeyError` (no silent default)."""
    return ALPHA_CLASSIFICATIONS[kind]


def alpha_coverage_problems(kinds) -> list[str]:
    """Every kind in `kinds` that lacks a classification or maps to an unknown category."""
    problems: list[str] = []
    for kind in kinds:
        category = ALPHA_CLASSIFICATIONS.get(kind)
        if category is None:
            problems.append(f"{kind}: unclassified")
        elif category not in ALPHA_CATEGORIES:
            problems.append(f"{kind}: unknown category {category!r}")
    return problems


# --- WP3 domain policies ------------------------------------------------------------------------------------------
# Every node kind declares which raster domain its outputs live on, so WP3-2..WP3-7 can stop coercing values to the
# source canvas.  The sets are deliberately explicit with no "everything else" fallback at build time: adding a kind
# to `_DEFINITIONS` without a declaration here leaves `DOMAIN_POLICIES` short of `set(NODE_KINDS)`, which the
# coverage guard (`domain_coverage_problems`) and its test report instead of silently defaulting it to inherit.
@dataclass(frozen=True)
class DomainPolicy:
    """Which raster domain a node kind owns or produces (the WP3 domain contract).

    Attributes:
        policy: One of ``inherit`` (keep the primary input's domain), ``generator`` (the reference / context
            domain), ``explicit`` (the processor chooses its output dimensions), ``combine`` (a declared input
            socket owns the domain) or ``data`` (boundary-only, no spatial image output).
        domain_input: For ``combine``, the key of the input socket whose array shape owns the output domain.
        fit_aux_inputs: Whether the combine resamples its other spatial inputs to the resolved domain.
    """
    policy: str
    domain_input: str | None = None
    fit_aux_inputs: bool = False


DOMAIN_POLICY_KINDS = frozenset({"inherit", "generator", "explicit", "combine", "data"})

# Generators render at the reference (source / project) domain no matter what they are wired to.
_DOMAIN_GENERATORS = frozenset({
    "input", "color", "gradient", "checker", "grid", "noise", "voronoi", "wave", "bricks", "shape", "read_image",
    "constant_mask", "noise_mask", "time", "rectangle_mask", "ellipse_mask", "value",
})
# Explicit geometry picks its output dimensions from its own parameters.
_DOMAIN_EXPLICIT = frozenset({"crop", "resize", "reformat", "rotate90", "tile", "border_extend"})
# Boundary-only kinds with no spatial image output.
_DOMAIN_DATA = frozenset({"viewer"})
# Multi-input kinds: kind -> the input socket whose array shape owns the output domain.
_DOMAIN_COMBINE_INPUTS: dict[str, str] = {
    "copy_alpha": "input", "copy_rgb": "input", "set_alpha": "input", "displace": "input", "stmap": "input",
    "defocus": "input", "channel_boolean": "input", "combine_rgba": "r", "combine_rgb": "r", "combine_hsva": "h",
    "combine_pass": "r", "mix": "bg", "merge": "b", "alpha_over": "bg", "alpha_under": "bg", "porter_duff": "bg",
    "key_mix": "bg", "z_combine": "image_a", "depth_merge": "image_a", "dissolve": "b", "difference": "b",
    "light_wrap": "bg", "drop_shadow": "input", "stroke": "input", "texture_overlay": "input",
    "premultiplied_merge": "bg", "mask_combine": "a", "chroma_key": "input", "difference_key": "input",
    "despill": "input", "edge_extend": "input", "holdout": "input", "mask_mix": "input", "switch": "input1",
    "math": "input", "scalar_mix": "input", "compare": "input", "switch_data": "input1",
}
# Combine kinds whose auxiliary spatial inputs are resampled to the resolved domain.  The scalar-only utilities
# (`math`, `scalar_mix`, `compare`) and the index switches (`switch`, `switch_data`) never fit auxiliary inputs.
_DOMAIN_FIT_AUX = frozenset({
    "mix", "merge", "alpha_over", "alpha_under", "porter_duff", "key_mix", "z_combine", "depth_merge", "dissolve",
    "difference", "light_wrap", "drop_shadow", "stroke", "texture_overlay", "premultiplied_merge", "mask_combine",
    "chroma_key", "difference_key", "despill", "mask_mix", "holdout", "edge_extend", "displace", "stmap", "defocus",
    "channel_boolean", "combine_rgba", "combine_rgb", "combine_hsva", "combine_pass", "copy_alpha", "copy_rgb",
    "set_alpha",
})
# Everything else keeps the domain of its primary input.
_DOMAIN_INHERIT = frozenset({
    "color_ramp",
    "exposure", "gamma", "contrast", "saturation", "brightness", "levels", "curves", "hue_saturation", "hue_shift",
    "color_balance", "white_balance", "cdl", "channel_mixer", "invert", "posterize", "threshold", "solarize", "tint",
    "vibrance", "split_toning", "desaturate", "gradient_map", "clamp", "tonemap", "color_space", "false_color",
    "bleach_bypass", "color_suppress",
    "separate_rgba", "separate_rgb", "separate_hsva", "shuffle", "alpha_from_luma", "invert_alpha", "premultiply",
    "unpremultiply", "set_channel", "extract_pass", "alpha_threshold",
    "transform", "corner_pin", "mirror", "offset_wrap", "shear", "polar", "kaleidoscope", "twirl", "ripple",
    "lens_distortion",
    "blur", "box_blur", "median", "bilateral", "motion_blur", "directional_blur", "zoom_blur", "radial_blur", "glow",
    "fog_glow", "streaks", "high_pass", "low_pass", "sharpen", "edge_detect", "emboss", "erode", "dilate", "open",
    "close", "denoise", "pixelate", "diffusion",
    "mask_blur", "mask_levels", "luma_key", "spill_suppress", "matte_cleanup", "alpha_matte", "matte_from_depth",
    "map_range", "scalar_clamp",
})

DOMAIN_POLICIES: dict[str, DomainPolicy] = {
    **{kind: DomainPolicy("generator") for kind in _DOMAIN_GENERATORS},
    **{kind: DomainPolicy("explicit") for kind in _DOMAIN_EXPLICIT},
    **{kind: DomainPolicy("data") for kind in _DOMAIN_DATA},
    **{kind: DomainPolicy("combine", socket, kind in _DOMAIN_FIT_AUX)
       for kind, socket in _DOMAIN_COMBINE_INPUTS.items()},
    **{kind: DomainPolicy("inherit") for kind in _DOMAIN_INHERIT},
}


def domain_policy(kind: str) -> DomainPolicy:
    """The domain declaration of `kind`; an unknown kind raises `KeyError` (no silent default)."""
    return DOMAIN_POLICIES[kind]


def domain_coverage_problems(kinds) -> list[str]:
    """Every kind in `kinds` that lacks a policy, names an unknown policy, or (for combine) a bad domain socket."""
    problems: list[str] = []
    for kind in kinds:
        declaration = DOMAIN_POLICIES.get(kind)
        if declaration is None:
            problems.append(f"{kind}: unclassified")
            continue
        if declaration.policy not in DOMAIN_POLICY_KINDS:
            problems.append(f"{kind}: unknown policy {declaration.policy!r}")
        elif declaration.policy == "combine":
            spec = NODE_KINDS.get(kind)
            if spec is not None and declaration.domain_input not in {socket.key for socket in spec.inputs}:
                problems.append(f"{kind}: unknown domain_input {declaration.domain_input!r}")
    return problems


def default_params(kind: str) -> dict[str, Any]:
    """The parameters of a fresh node of `kind` (an empty dict for input / viewer)."""
    spec = NODE_KINDS.get(kind)
    return {param.name: param.default for param in spec.params} if spec is not None else {}


# --- values / evaluation context ------------------------------------------------------------------------------
@dataclass
class Value:
    """One typed value on a wire."""
    type: SocketType
    array: np.ndarray


@dataclass
class EvalContext:
    """What processors know about the evaluation: the working resolution and the source.

    ``diagnostics`` keeps the lightweight string sink used by direct processor calls, while
    ``on_diagnostic`` is the structured hook the evaluator attaches: conversion / domain helpers and
    ``process_node`` record here (a missing primary input, a missing combine domain socket, …) without
    raising, and the evaluator turns those records into ``EvaluationDiagnostic`` entries.  ``node_id`` /
    ``node_title`` identify the node currently running so hooks can stamp each record with its identity.
    """
    width: int
    height: int
    source_path: str = ""
    frame: int = 0
    images: dict[str, np.ndarray] | None = None
    diagnostics: list[str] | None = None
    on_diagnostic: Callable[[EvaluationDiagnostic], None] | None = None
    node_id: str = ""
    node_title: str = ""
    cancel: Callable[[], bool] | None = None

    def image_cache(self) -> dict[str, np.ndarray]:
        if self.images is None:
            self.images = {}
        return self.images

    def cancelled(self) -> bool:
        """Whether the owning evaluation job's cancellation callable currently reports cancellation."""
        return self.cancel is not None and bool(self.cancel())

    def check_cancel(self) -> None:
        """Abort the current evaluation when the cancellation callable reports cancellation."""
        if self.cancelled():
            raise EvaluationCancelled()

    def record_diagnostic(self, message: str, *, kind: str = "domain", severity: str = "warning",
                          detail: str = "", fatal: bool = False, node_id: str | None = None,
                          title: str | None = None) -> None:
        """Record one non-fatal diagnostic message and notify the structured hook when attached."""
        if self.diagnostics is None:
            self.diagnostics = []
        self.diagnostics.append(message)
        if self.on_diagnostic is not None:
            self.on_diagnostic(EvaluationDiagnostic(
                severity=severity,
                node_id=self.node_id if node_id is None else node_id,
                kind=kind,
                title=self.node_title if title is None else title,
                message=str(message),
                detail=str(detail),
                fatal=fatal,
            ))


def image_value(array: np.ndarray) -> Value:
    """An image-typed value (float32, C-contiguous)."""
    return Value(SocketType.IMAGE, np.ascontiguousarray(array, dtype=np.float32))


def mask_value(array: np.ndarray) -> Value:
    """A mask-typed value."""
    return Value(SocketType.MASK, np.ascontiguousarray(array, dtype=np.float32))


def scalar_value(array: np.ndarray) -> Value:
    """A scalar-typed value."""
    return Value(SocketType.SCALAR, np.ascontiguousarray(array, dtype=np.float32))


def depth_value(array: np.ndarray) -> Value:
    """A depth-typed value."""
    return Value(SocketType.DEPTH, np.ascontiguousarray(array, dtype=np.float32))


def vector_value(array: np.ndarray) -> Value:
    """A vector-typed value."""
    return Value(SocketType.VECTOR, np.ascontiguousarray(array, dtype=np.float32))


def colour_value(rgba: np.ndarray) -> Value:
    """A constant-colour value."""
    return Value(SocketType.COLOR, np.asarray(rgba, dtype=np.float32))


def to_colour(value: Value | None, default: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)) -> np.ndarray:
    """Coerce a colour value into a linear float32 RGBA vector without re-applying any transfer.

    A colour-typed socket already carries linear RGBA components.  Unlike `_colour`, which decodes a
    stored display-coded parameter, this conversion leaves the components untouched so a socket value
    is never double-decoded; a raw length-4 sequence is likewise treated as already-linear components.
    """
    if value is None:
        return np.asarray(default, dtype=np.float32).copy()
    array = np.asarray(value.array if isinstance(value, Value) else value, dtype=np.float32)
    if array.shape != (4,):
        array = np.asarray(default, dtype=np.float32) if array.size != 4 else array.reshape(4)
    return array.astype(np.float32, copy=True)


Processor = Callable[[dict[str, Any], dict[str, Any], EvalContext], dict[str, Value]]
_PROCESSORS: dict[str, Processor] = {}


def _processor(*keys: str):
    def register(function: Processor) -> Processor:
        for key in keys:
            _PROCESSORS[key] = function
        return function
    return register


# --- conversion helpers ---------------------------------------------------------------------------------------
def _fit_shape(plane: np.ndarray, height: int, width: int) -> np.ndarray:
    """Resize / crop / pad a 2-D plane to exactly (height, width)."""
    plane = np.asarray(plane, dtype=np.float32)
    if plane.shape == (height, width):
        return plane
    if plane.ndim != 2:
        if plane.ndim > 1:
            plane = plane.reshape(plane.shape[0], plane.shape[1])
        else:
            # A size-1 constant (0-d or `(1,)`) fills the target; `float()` rejects ndim>0 arrays.
            constant = float(plane.item()) if plane.size == 1 else float(plane)
            plane = np.full((height, width), constant)
    zoom_y = height / max(1, plane.shape[0])
    zoom_x = width / max(1, plane.shape[1])
    if abs(zoom_y - 1.0) > 1e-6 or abs(zoom_x - 1.0) > 1e-6:
        plane = ndimage.zoom(plane, (zoom_y, zoom_x), order=1, mode="nearest")
    out = np.zeros((height, width), dtype=np.float32)
    h = min(height, plane.shape[0])
    w = min(width, plane.shape[1])
    out[:h, :w] = plane[:h, :w]
    return out


def _fit_channels(array: np.ndarray, height: int, width: int, channels: int) -> np.ndarray:
    """Resize an image-like array to (H, W, channels)."""
    array = np.asarray(array, dtype=np.float32)
    if array.ndim == 2:
        array = array[..., None]
    out = np.zeros((height, width, channels), dtype=np.float32)
    for index in range(min(channels, array.shape[2])):
        out[..., index] = _fit_shape(array[..., index], height, width)
    if channels > array.shape[2]:
        for index in range(array.shape[2], channels):
            out[..., index] = out[..., min(array.shape[2] - 1, index - 1)] if array.shape[2] else 0.0
    return out


def _spatial_shape(value: Value | None) -> tuple[int, int] | None:
    """The ``(height, width)`` of a value when it carries a non-empty spatial array, else ``None``."""
    if value is None:
        return None
    array = np.asarray(value.array)
    if array.ndim >= 2 and array.shape[0] > 0 and array.shape[1] > 0:
        return (int(array.shape[0]), int(array.shape[1]))
    return None


def _conversion_target(value: Value | None, context: EvalContext, domain: tuple[int, int] | None,
                       fit: bool) -> tuple[int, int]:
    """Resolve the ``(height, width)`` target of one conversion (the WP3-2 pinned semantics).

    * An existing spatial value (any non-empty 2-D / 3-D array) keeps its own shape unless ``fit=True``
      asks for an explicit resample; with ``fit=True`` it resamples to ``domain`` (or to the context when
      no domain is supplied).  This removes the implicit stretching to the source canvas.
    * Constants — ``None``, scalars and colours without a spatial array — broadcast to ``domain`` when one
      is supplied, otherwise to the context (source / reference) resolution.
    """
    if domain is not None:
        target = (int(domain[0]), int(domain[1]))
    else:
        target = (context.height, context.width)
    shape = _spatial_shape(value)
    if shape is not None and not fit:
        return shape
    return target


def to_image(value: Value | None, context: EvalContext, domain: tuple[int, int] | None = None, *,
             fit: bool = False) -> np.ndarray:
    """Coerce any value into a ``(H, W, 4)`` image.

    Without ``fit`` an existing image keeps its own shape (no implicit stretching to the source canvas);
    ``fit=True`` resamples it to ``domain`` (the context when no domain is supplied).  ``None`` and colour /
    scalar constants broadcast to ``domain`` or the context resolution.
    """
    height, width = _conversion_target(value, context, domain, fit)
    if value is None:
        return np.zeros((height, width, 4), dtype=np.float32)
    if value.type is SocketType.IMAGE:
        array = np.asarray(value.array, dtype=np.float32)
        if array.ndim == 3 and array.shape == (height, width, 4):
            return array
        # Auxiliary image resampling goes through the shared alpha-safe sampler (WP3-5); straight
        # per-channel resizing would let hidden RGB under alpha 0 bleed into visible pixels.
        if fit and array.ndim == 3 and array.shape[2] == 4:
            return _resample_image(array, width, height)
        return _fit_channels(array, height, width, 4)
    if value.type is SocketType.COLOR:
        return np.broadcast_to(np.asarray(value.array, np.float32).reshape(1, 1, 4), (height, width, 4)).copy()
    plane = np.asarray(value.array, dtype=np.float32)
    if value.type is SocketType.VECTOR:
        plane = np.sqrt(np.sum(plane[..., :3] ** 2, axis=-1)) if plane.ndim == 3 else plane
    elif plane.ndim == 3:
        plane = plane[..., 0]
    plane = _fit_shape(plane, height, width)
    return np.stack([plane, plane, plane, np.ones_like(plane)], axis=-1)


def to_mask(value: Value | None, context: EvalContext, domain: tuple[int, int] | None = None, *,
            fit: bool = False) -> np.ndarray:
    """Coerce a value into a ``(H, W)`` matte.

    From an image the matte is its alpha channel — a single plane, no premultiply — at the resolved domain.
    Masks and other spatial fields keep their own shape unless ``fit=True`` resamples them to ``domain``;
    constants broadcast to ``domain`` or the context.
    """
    height, width = _conversion_target(value, context, domain, fit)
    if value is None:
        return np.zeros((height, width), dtype=np.float32)
    if value.type is SocketType.IMAGE:
        return _fit_shape(np.asarray(value.array)[..., 3], height, width)
    if value.type is SocketType.COLOR:
        return np.full((height, width), float(np.asarray(value.array)[3]), dtype=np.float32)
    return to_scalar(value, context, domain, fit=fit)


def to_scalar(value: Value | None, context: EvalContext, domain: tuple[int, int] | None = None, *,
              fit: bool = False) -> np.ndarray:
    """Coerce a value into a ``(H, W)`` scalar field.

    Images reduce to Rec.709 luma, colours to their luma and vectors to their magnitude.  Spatial fields
    keep their own shape unless ``fit=True`` resamples them to ``domain``; constants broadcast to ``domain``
    or the context.
    """
    height, width = _conversion_target(value, context, domain, fit)
    if value is None:
        return np.zeros((height, width), dtype=np.float32)
    array = np.asarray(value.array, dtype=np.float32)
    if value.type is SocketType.IMAGE:
        if fit and array.ndim == 3 and array.shape[2] >= 4 and array.shape[:2] != (height, width):
            # Resample the image alpha-safely before taking luma so hidden RGB never bleeds into a scalar.
            array = _resample_image(array[..., :4], width, height)
            return np.sum(array[..., :3] * REC709, axis=-1).astype(np.float32)
        return _fit_shape(np.sum(array[..., :3] * REC709, axis=-1), height, width)
    if value.type is SocketType.COLOR:
        return np.full((height, width), float(np.dot(array[:3], REC709)), dtype=np.float32)
    if value.type is SocketType.VECTOR and array.ndim == 3:
        return _fit_shape(np.sqrt(np.sum(array[..., :3] ** 2, axis=-1)), height, width)
    if array.ndim == 3:
        array = array[..., 0]
    return _fit_shape(array, height, width)


def to_vector(value: Value | None, context: EvalContext, channels: int = 3,
              domain: tuple[int, int] | None = None, *, fit: bool = False) -> np.ndarray:
    """Coerce a value into a ``(H, W, channels)`` vector field.

    Vector and image values keep their spatial shape unless ``fit=True`` resamples them to ``domain``; the
    channel count is always normalised to ``channels``.  Scalars broadcast to ``domain`` or the context.
    """
    height, width = _conversion_target(value, context, domain, fit)
    if value is None:
        return np.zeros((height, width, channels), dtype=np.float32)
    if value.type is SocketType.VECTOR or value.type is SocketType.IMAGE:
        return _fit_channels(value.array, height, width, channels)
    plane = to_scalar(value, context, domain, fit=fit)
    return np.repeat(plane[..., None], channels, axis=-1)


def _resized(plane: np.ndarray, height: int, width: int) -> np.ndarray:
    """Bilinear resize of one plane (exported for tests)."""
    return _fit_shape(plane, height, width)


# --- processor migration checklist (WP3-2; the families are migrated in WP3-3..WP3-5) ---------------------------
# Every processor reaches pixels only through the conversions above.  How each family uses the new API:
#
# * source / generators (`input`, `color`, `gradient`, `checker`, `grid`, `noise`, `voronoi`, `wave`,
#   `bricks`, `shape`, `read_image`, `constant_mask`, `noise_mask`, `time`, `rectangle_mask`,
#   `ellipse_mask`, `value`): build arrays at the context (reference) resolution from `context.height` /
#   `context.width`; they never read an upstream shape.  `_read_image` caches the raw source pixels by
#   resolved path and resamples them into the context domain through the alpha-safe `_resample_image`
#   helper (WP3-4); relative paths resolve against the source directory and load failures become
#   structured `read_image` diagnostics (WP4-2).
# * pointwise grades (`exposure`, `gamma`, `brightness`, `contrast`, `saturation`, ...): call
#   `to_image(inputs["input"], context)` — under the WP3-2 default (`fit=False`) the value keeps its own
#   shape, so a grade no longer stretches a resized input back to the source canvas.  No further change.
# * spatial filters (`blur`, `mask_blur`, `sharpen`, `emboss`, ...): same as pointwise for the primary
#   image; optional matte / mask sockets pass through `to_mask`, and align them with
#   `to_mask(socket, context, domain=(image.shape[0], image.shape[1]), fit=True)` when they must match a
#   differently sized primary (WP3-3 audit; masks stay 2-D).
# * explicit geometry (`crop`, `resize`, `reformat`, `rotate90`, `tile`, `border_extend`): resolve the
#   input at its own shape, validate and compute the output shape explicitly (`MAX_IMAGE_DIMENSION` guard),
#   and resample through the alpha-safe `_resample_image` / `_sample` helpers (WP3-3).
# * combine / multi-input (`mix`, `merge`, `alpha_over`, `porter_duff`, `mask_combine`, `combine_*`,
#   `switch`, `math`, ...): resolve the output domain with `resolve_domain(domain_policy(kind), inputs,
#   context)`, resample auxiliary image sockets with `to_image(aux, context, domain, fit=True)` when the
#   policy sets `fit_aux_inputs`, and broadcast masks / scalars / colours to the resolved domain (WP3-5).
# * mask / channel utilities (`copy_alpha`, `copy_rgb`, `set_alpha`, `separate_*`, `combine_pass`, ...):
#   convert with `to_mask` / `to_scalar` / `to_vector` at the resolved domain; a mask never gains a
#   trailing channel axis (WP3-5).
# * data-only (`viewer`): no processor runs at evaluation; the display edge converts in
#   `evaluate.viewer_image` (WP3-6 makes viewers / save honour the actual output dimensions).


def _ordered_input_keys(kind: str | None, inputs: dict[str, Value]) -> list[str]:
    """Input socket keys in declaration order, followed by any extra keys in insertion order."""
    spec = NODE_KINDS.get(kind) if kind is not None else None
    keys = [socket.key for socket in spec.inputs] if spec is not None else []
    keys.extend(key for key in inputs if key not in keys)
    return keys


def resolve_domain(policy: DomainPolicy | str, inputs: dict[str, Value], context: EvalContext,
                   supplied: tuple[int, int] | None = None) -> tuple[int, int]:
    """Resolve the ``(height, width)`` raster domain a node owns or produces.

    ``policy`` is either a node-kind string or its :class:`DomainPolicy` declaration.  Pinned precedence:

    * ``generator`` / ``data``: the context (source / reference) resolution — generators never read
      upstream shapes.
    * ``explicit``: the ``supplied`` domain (the processor chooses its own output shape); the context is
      the fallback when nothing is supplied.
    * ``combine``: the spatial shape of the declared ``domain_input`` socket; when that socket is absent
      or carries no spatial array, the context is used and a diagnostic is recorded on ``context``.
    * ``inherit``: the primary / declared input's own spatial shape (the first input with a spatial value,
      in socket-declaration order), then the declared combine socket, then the context.
    """
    kind = policy if isinstance(policy, str) else None
    declaration = domain_policy(kind) if kind is not None else policy
    name = kind if kind is not None else "node"

    if declaration.policy in ("generator", "data"):
        return (context.height, context.width)

    if declaration.policy == "explicit":
        if supplied is not None:
            return (int(supplied[0]), int(supplied[1]))
        return (context.height, context.width)

    if declaration.policy == "combine":
        shape = _spatial_shape(inputs.get(declaration.domain_input)) if declaration.domain_input else None
        if shape is not None:
            return shape
        context.record_diagnostic(f"node '{name}': combine domain input '{declaration.domain_input}' is "
                                  f"missing; falling back to the context domain "
                                  f"({context.height}, {context.width})")
        return (context.height, context.width)

    for key in _ordered_input_keys(kind, inputs):
        shape = _spatial_shape(inputs.get(key))
        if shape is not None:
            return shape
    if declaration.domain_input is not None:
        shape = _spatial_shape(inputs.get(declaration.domain_input))
        if shape is not None:
            return shape
    return (context.height, context.width)


def _smoothstep(edge0: float, edge1: float, values: np.ndarray) -> np.ndarray:
    """Hermite interpolation from 0 at `edge0` to 1 at `edge1` (safe for equal edges)."""
    if abs(edge1 - edge0) < ALPHA_EPSILON:
        return (values >= edge1).astype(np.float32)
    x = np.clip((values - edge0) / (edge1 - edge0), 0.0, 1.0)
    return (x * x * (3.0 - 2.0 * x)).astype(np.float32)


def _luma(image: np.ndarray) -> np.ndarray:
    """Rec.709 luminance of an image."""
    return np.sum(image[..., :3] * REC709, axis=-1).astype(np.float32)


def _rgb_to_hsv(rgb: np.ndarray) -> np.ndarray:
    """RGB 0..n → HSV with H in 0..1."""
    rgb = np.asarray(rgb, dtype=np.float32)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    maxc = np.max(rgb[..., :3], axis=-1)
    minc = np.min(rgb[..., :3], axis=-1)
    delta = maxc - minc
    safe = np.where(delta > ALPHA_EPSILON, delta, 1.0)
    rc, gc, bc = (maxc - r) / safe, (maxc - g) / safe, (maxc - b) / safe
    hue = np.where(maxc == r, bc - gc, np.where(maxc == g, 2.0 + rc - bc, 4.0 + gc - rc))
    hue = (hue / 6.0) % 1.0
    sat = np.where(maxc > ALPHA_EPSILON, delta / np.where(maxc > ALPHA_EPSILON, maxc, 1.0), 0.0)
    return np.stack([hue, sat, maxc], axis=-1).astype(np.float32)


def _hsv_to_rgb(hsv: np.ndarray) -> np.ndarray:
    """HSV with H in 0..1 → RGB."""
    hsv = np.asarray(hsv, dtype=np.float32)
    hue = np.mod(hsv[..., 0], 1.0)
    sat = np.clip(hsv[..., 1], 0.0, None)
    val = np.clip(hsv[..., 2], 0.0, None)
    sector = np.floor(hue * 6.0).astype(np.int32) % 6
    frac = hue * 6.0 - np.floor(hue * 6.0)
    p, q, t = val * (1.0 - sat), val * (1.0 - frac * sat), val * (1.0 - (1.0 - frac) * sat)
    conditions = [sector == i for i in range(6)]
    red = np.select(conditions, [val, q, p, p, t, val])
    green = np.select(conditions, [t, val, val, q, p, p])
    blue = np.select(conditions, [p, p, t, val, val, q])
    return np.stack([red, green, blue], axis=-1).astype(np.float32)


def _blur_plane(plane: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur a single plane (returns it unchanged when sigma ≤ 0).

    Mattes are single-plane values, so they never pass through the premultiplied-alpha image helpers.
    """
    if sigma <= 0.0:
        return plane
    return ndimage.gaussian_filter(plane, sigma=sigma, mode="nearest").astype(np.float32)


def _blur_image(image: np.ndarray, sigma: float) -> np.ndarray:
    """Blur a straight-alpha image in premultiplied space (alpha filtered with the RGB, no dark fringe).

    The shared `alpha.run_gaussian` contract: premultiply, Gaussian over the image axes, then unpremultiply
    safely — RGB under an unsafe (zero / negative / NaN / Inf) alpha comes back exactly 0 instead of bleeding
    or dividing.  Returns the image unchanged when sigma ≤ 0.
    """
    if sigma <= 0.0:
        return image
    return run_gaussian(image, sigma)


def _zero_unsafe_rgb(image: np.ndarray) -> np.ndarray:
    """Zero the RGB of every pixel whose alpha is unsafe (zero, negative, NaN or infinite).

    The straight-alpha hygiene every filter output keeps: a pixel that cannot be seen carries no colour, so
    hidden bright RGB never survives a filter only to reappear after a later node changes the alpha.  Opaque
    pixels (alpha 1) are untouched.
    """
    out = np.array(image, dtype=np.float32)
    out[..., :3] = np.where(safe_alpha(out[..., 3])[..., None], out[..., :3], 0.0)
    return out


def _blend_rgb(fg: np.ndarray, bg: np.ndarray, mode: str) -> np.ndarray:
    """The straight-colour blend `B(Cb, Cs)` with `Cs = fg`, `Cb = bg` (no alpha, no pre-clamp).

    The W3C-style separable formulas are applied to the un-premultiplied colours only; `_composite_images`
    supplies the coverage and background terms of the source-over equation.  Divide / Colour Dodge /
    Colour Burn use pinned guarded denominators so zero or negative HDR values can never divide by zero,
    and an unknown mode falls back to `Over` (`Cs`).
    """
    fg_array, bg_array = np.asarray(fg), np.asarray(bg)
    dtype = np.float64 if (fg_array.dtype == np.float64 or bg_array.dtype == np.float64) else np.float32
    fg = fg_array.astype(dtype, copy=False)
    bg = bg_array.astype(dtype, copy=False)
    mode = mode.lower()
    if mode == "over":
        return fg
    if mode == "add":
        return fg + bg
    if mode == "subtract":
        return bg - fg
    if mode == "multiply":
        return fg * bg
    if mode == "screen":
        return 1.0 - (1.0 - fg) * (1.0 - bg)
    if mode == "overlay":
        return np.where(bg <= 0.5, 2.0 * fg * bg, 1.0 - 2.0 * (1.0 - fg) * (1.0 - bg))
    if mode == "soft light":
        return np.where(fg <= 0.5, bg - (1.0 - 2.0 * fg) * bg * (1.0 - bg),
                        bg + (2.0 * fg - 1.0) * (np.sqrt(np.clip(bg, 0.0, None)) - bg))
    if mode == "hard light":
        return np.where(fg <= 0.5, 2.0 * fg * bg, 1.0 - 2.0 * (1.0 - fg) * (1.0 - bg))
    if mode == "difference":
        return np.abs(fg - bg)
    if mode == "exclusion":
        return fg + bg - 2.0 * fg * bg
    if mode == "min":
        return np.minimum(fg, bg)
    if mode == "max":
        return np.maximum(fg, bg)
    if mode == "divide":
        return fg / np.where(np.abs(bg) > ALPHA_EPSILON, bg, ALPHA_EPSILON)
    if mode == "colour dodge":
        return np.where(fg >= 1.0, 1.0, np.minimum(1.0, bg / np.where(1.0 - fg > ALPHA_EPSILON, 1.0 - fg, ALPHA_EPSILON)))
    if mode == "colour burn":
        return np.where(fg <= 0.0, 0.0, 1.0 - np.minimum(1.0, (1.0 - bg) / np.where(fg > ALPHA_EPSILON, fg, ALPHA_EPSILON)))
    return fg


def _composite_images(fg: np.ndarray, bg: np.ndarray, factor: float, mode: str,
                      mask: np.ndarray | None) -> np.ndarray:
    """Premultiplied source-over compositing of straight-alpha `(H, W, 4)` images.

    With `Cs` / `Cb` the straight colours, `as = fg.a * factor * clip(mask, 0, 1)` the effective source
    alpha (mask only when supplied) and `ab = bg.a`::

        co     = as * (1 - ab) * Cs + as * ab * B(Cb, Cs) + (1 - as) * ab * Cb
        ao_raw = as + ab * (1 - as)

    No input colour or alpha is pre-clamped.  `co` and `ao_raw` are computed in float64 and passed through
    the shared `unpremultiply` helper, so RGB is straight where `ao_raw` is finite and above the alpha
    epsilon and exactly 0 otherwise (including hidden RGB under transparent output).  Output alpha alone
    is clipped to 0..1.
    """
    fg = np.asarray(fg, np.float32)
    bg = np.asarray(bg, np.float32)
    source_rgb = fg[..., :3].astype(np.float64)
    backdrop_rgb = bg[..., :3].astype(np.float64)
    source_alpha = fg[..., 3].astype(np.float64) * float(factor)
    if mask is not None:
        source_alpha = source_alpha * np.clip(np.asarray(mask, dtype=np.float64), 0.0, 1.0)
    backdrop_alpha = bg[..., 3].astype(np.float64)
    blend = _blend_rgb(fg[..., :3], bg[..., :3], mode).astype(np.float64)
    co = (source_alpha[..., None] * (1.0 - backdrop_alpha)[..., None] * source_rgb
          + (source_alpha * backdrop_alpha)[..., None] * blend
          + ((1.0 - source_alpha) * backdrop_alpha)[..., None] * backdrop_rgb)
    ao_raw = source_alpha + backdrop_alpha * (1.0 - source_alpha)
    premultiplied = np.empty(fg.shape, dtype=np.float32)
    premultiplied[..., :3] = co
    premultiplied[..., 3] = ao_raw
    out = unpremultiply(premultiplied)
    safe = safe_alpha(ao_raw)
    out[..., :3] = np.where(safe[..., None], out[..., :3], np.float32(0.0))
    out[..., 3] = np.clip(ao_raw, 0.0, 1.0).astype(np.float32)
    return out.astype(np.float32, copy=False)


def _over(fg: np.ndarray, bg: np.ndarray) -> np.ndarray:
    """Premultiplied source-over of two straight-alpha images (`fg` over `bg`, no factor or mask)."""
    return _composite_images(fg, bg, 1.0, "Over", None)


def _mix_images(fg: np.ndarray, bg: np.ndarray, factor: float, mode: str = "Over",
                mask: np.ndarray | None = None) -> np.ndarray:
    """Composite `fg` over `bg` with the W3C-style blend `mode`, factor and optional 2-D matte.

    `factor` and the clipped matte scale the foreground's source alpha only — the colours, backdrop alpha
    and factor are never pre-clamped — then `_composite_images` runs the premultiplied source-over
    equation and safely unpremultiplies once.
    """
    return _composite_images(fg, bg, factor, mode, mask)


def _shift(image: np.ndarray, dx: float, dy: float, order: int = 1) -> np.ndarray:
    """Translate a straight-alpha `(H, W, 4)` image or a single plane by (dx, dy) pixels.

    A thin dispatcher over the shared `alpha` helpers: images move premultiplied (so an edge fades towards
    transparent instead of dragging a straight colour, and what leaves the frame is transparent RGB 0),
    planes move as the plain 2-D samples they have always been.
    """
    array = np.asarray(image, np.float32)
    if array.ndim == 2:
        return shift_plane(array, dx, dy, order=order)
    return shift_premultiplied(array, dx, dy, order=order)


def _sample(image: np.ndarray, source_x: np.ndarray, source_y: np.ndarray, order: int = 1) -> np.ndarray:
    """Sample a straight-alpha `(H, W, 4)` image or a single plane at source coordinates (inverse mapping).

    The image counterpart of `_shift`: coordinates are destination-frame positions and the lookup runs
    premultiplied, so a warped transparent neighbour contributes no colour and samples that fall outside
    the frame come back transparent with RGB exactly 0.  Planes (mattes, displacement maps) keep the plain
    2-D behaviour.
    """
    image = np.asarray(image, np.float32)
    if image.ndim == 2:
        return sample_plane(image, source_x, source_y, order=order)
    return sample_premultiplied(image, source_x, source_y, order=order)


def _grid(height: int, width: int) -> tuple[np.ndarray, np.ndarray]:
    """Normalised (0..1) x / y coordinate planes."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    return xx / max(1.0, width - 1.0), yy / max(1.0, height - 1.0)


def _shape_mask(context: EvalContext, width: float, height: float, cx: float, cy: float,
                feather: float, ellipse: bool) -> np.ndarray:
    """A rectangle / ellipse matte at the working resolution."""
    x, y = _grid(context.height, context.width)
    if ellipse:
        dx = (x - cx) / max(1e-6, width / 2.0)
        dy = (y - cy) / max(1e-6, height / 2.0)
        distance = np.sqrt(dx * dx + dy * dy)
        inner, outer = 1.0, 1.0 + max(1e-6, feather / max(1.0, max(context.width, context.height)))
        return np.clip((outer - distance) / max(1e-6, outer - inner), 0.0, 1.0).astype(np.float32)
    half_w, half_h = max(1e-6, width / 2.0), max(1e-6, height / 2.0)
    fx = max(1e-6, feather / max(1.0, context.width))
    fy = max(1e-6, feather / max(1.0, context.height))
    inside_x = _smoothstep(half_w + fx, half_w, np.abs(x - cx)) if feather else (np.abs(x - cx) <= half_w)
    inside_y = _smoothstep(half_h + fy, half_h, np.abs(y - cy)) if feather else (np.abs(y - cy) <= half_h)
    return (np.asarray(inside_x, np.float32) * np.asarray(inside_y, np.float32)).astype(np.float32)


def _apply_gamma(image: np.ndarray, exponent: float) -> np.ndarray:
    out = image.copy()
    out[..., :3] = np.power(np.clip(out[..., :3], 0.0, None), 1.0 / max(1e-6, exponent))
    return out


def _push_brightness(image: np.ndarray, amount: float) -> np.ndarray:
    out = image.copy()
    out[..., :3] += float(amount)
    return out


def _rand_field(context: EvalContext, seed: int) -> np.ndarray:
    rng = np.random.default_rng(int(seed))
    return rng.random((context.height, context.width), dtype=np.float32)


def _fractal_noise(context: EvalContext, scale: float, detail: float, seed: int, turbulence: bool) -> np.ndarray:
    """A cheap gaussian-random fractal field in 0..1."""
    base = _rand_field(context, seed)
    sigma = max(0.3, float(scale) / 8.0)
    total = np.zeros_like(base)
    weight = 1.0
    for octave in range(max(1, int(round(detail)) + 1)):
        layer = _blur_plane(base, sigma / (2 ** octave))
        if turbulence:
            layer = np.abs(layer - 0.5) * 2.0
        total += layer * weight
        weight *= 0.5
    low, high = float(total.min()), float(total.max())
    return ((total - low) / max(1e-6, high - low)).astype(np.float32)


# --- colour processors ----------------------------------------------------------------------------------------
@_processor("exposure")
def _exposure(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    out = image.copy()
    out[..., :3] *= float(params.get("gain", 1.0))
    return {"output": image_value(out)}


@_processor("gamma")
def _gamma(inputs, params, context):
    return {"output": image_value(_apply_gamma(to_image(inputs.get("input"), context),
                                               float(params.get("exponent", 1.0))))}


@_processor("contrast")
def _contrast(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    amount, pivot = float(params.get("amount", 1.0)), float(params.get("pivot", 0.5))
    out = image.copy()
    out[..., :3] = pivot + (out[..., :3] - pivot) * amount
    return {"output": image_value(out)}


@_processor("saturation")
def _saturation(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    amount = float(params.get("amount", 1.0))
    out = image.copy()
    lum = _luma(out)[..., None]
    out[..., :3] = lum + (out[..., :3] - lum) * amount
    return {"output": image_value(out)}


@_processor("brightness")
def _brightness(inputs, params, context):
    return {"output": image_value(_push_brightness(to_image(inputs.get("input"), context),
                                                   float(params.get("offset", 0.0))))}


@_processor("levels")
def _levels(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    black, white = float(params.get("black", 0.0)), float(params.get("white", 1.0))
    gamma = float(params.get("gamma", 1.0))
    channel = int(params.get("channel", 0))
    out = image.copy()
    span = max(1e-6, white - black)
    values = np.clip((out[..., :3] - black) / span, 0.0, None) ** (1.0 / max(1e-6, gamma))
    if channel in (1, 2, 3):
        out[..., channel - 1] = values[..., channel - 1]
    else:
        out[..., :3] = values
    return {"output": image_value(out)}


@_processor("curves")
def _curves(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    xs = np.array([0.0, 0.25, 0.5, 0.75, 1.0], dtype=np.float32)
    ys = np.array([params.get("black", 0.0), params.get("shadows", 0.25), params.get("midtones", 0.5),
                   params.get("highlights", 0.75), params.get("white", 1.0)], dtype=np.float32)
    out = image.copy()
    out[..., :3] = np.interp(np.clip(out[..., :3], 0.0, 1.0), xs, ys).astype(np.float32)
    return {"output": image_value(out)}


@_processor("hue_saturation")
def _hue_saturation(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    hsv = _rgb_to_hsv(image[..., :3])
    hsv[..., 0] = (hsv[..., 0] + float(params.get("hue", 0.0)) / 360.0) % 1.0
    hsv[..., 1] *= float(params.get("saturation", 1.0))
    hsv[..., 2] *= float(params.get("value", 1.0))
    out = image.copy()
    out[..., :3] = _hsv_to_rgb(hsv)
    return {"output": image_value(out)}


@_processor("hue_shift")
def _hue_shift(inputs, params, context):
    return _hue_saturation(inputs, {"hue": params.get("degrees", 0.0)}, context)


@_processor("color_balance")
def _color_balance(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    out = image.copy()
    for index, channel in enumerate("rgb"):
        lift = float(params.get(f"lift_{channel}", 0.0))
        slope = float(params.get(f"slope_{channel}", 1.0))
        out[..., index] = out[..., index] * slope + lift
    return {"output": image_value(out)}


@_processor("white_balance")
def _white_balance(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    temperature = float(params.get("temperature", 0.0))
    tint = float(params.get("tint", 0.0))
    out = image.copy()
    out[..., 0] *= 1.0 + 0.25 * temperature
    out[..., 2] *= 1.0 - 0.25 * temperature
    out[..., 1] *= 1.0 + 0.15 * tint
    return {"output": image_value(out)}


@_processor("cdl")
def _cdl(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    slope, offset = float(params.get("slope", 1.0)), float(params.get("offset", 0.0))
    power, saturation = float(params.get("power", 1.0)), float(params.get("saturation", 1.0))
    out = image.copy()
    values = np.power(np.clip(out[..., :3] * slope + offset, 0.0, None), power)
    lum = np.sum(values * REC709, axis=-1, keepdims=True)
    out[..., :3] = lum + (values - lum) * saturation
    return {"output": image_value(out)}


@_processor("channel_mixer")
def _channel_mixer(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    rgb = image[..., :3]
    matrix = np.array([[params.get("rr", 1.0), params.get("rg", 0.0), params.get("rb", 0.0)],
                       [params.get("gr", 0.0), params.get("gg", 1.0), params.get("gb", 0.0)],
                       [params.get("br", 0.0), params.get("bg", 0.0), params.get("bb", 1.0)]], dtype=np.float32)
    out = image.copy()
    out[..., :3] = rgb @ matrix.T
    return {"output": image_value(out)}


@_processor("invert")
def _invert(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    channels = str(params.get("channels", "RGB"))
    out = image.copy()
    if "RGB" in channels:
        out[..., :3] = 1.0 - out[..., :3]
    if "Alpha" in channels:
        out[..., 3] = 1.0 - out[..., 3]
    return {"output": image_value(_zero_unsafe_rgb(out) if "Alpha" in channels else out)}


@_processor("posterize")
def _posterize(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    levels = max(2, int(params.get("levels", 8)))
    out = image.copy()
    out[..., :3] = np.round(np.clip(out[..., :3], 0.0, 1.0) * (levels - 1)) / (levels - 1)
    return {"output": image_value(out)}


@_processor("threshold")
def _threshold(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    threshold = float(params.get("threshold", 0.5))
    softness = float(params.get("softness", 0.0))
    matte = _smoothstep(threshold - softness, threshold + softness, _luma(image))
    out = image.copy()
    out[..., :3] = matte[..., None]
    return {"output": image_value(out)}


@_processor("solarize")
def _solarize(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    threshold = float(params.get("threshold", 0.5))
    lum = _luma(image)[..., None]
    out = image.copy()
    out[..., :3] = np.where(lum > threshold, 1.0 - out[..., :3], out[..., :3])
    return {"output": image_value(out)}


@_processor("tint")
def _tint(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    colour = _colour(params.get("color", "#c08060"))[:3]
    amount = float(params.get("amount", 0.5))
    out = image.copy()
    out[..., :3] = out[..., :3] * (1.0 - amount) + colour * amount
    return {"output": image_value(out)}


@_processor("vibrance")
def _vibrance(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    amount = float(params.get("amount", 0.5))
    lum = _luma(image)[..., None]
    maximum = np.max(image[..., :3], axis=-1, keepdims=True)
    out = image.copy()
    out[..., :3] = lum + (out[..., :3] - lum) * (1.0 + amount * (1.0 - maximum))
    return {"output": image_value(out)}


@_processor("split_toning")
def _split_toning(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    shadow = _colour(params.get("shadow", "#304060"))[:3]
    highlight = _colour(params.get("highlight", "#e0b080"))[:3]
    balance = float(params.get("balance", 0.5))
    amount = float(params.get("amount", 1.0))
    lum = _luma(image)[..., None]
    shadow_weight = np.clip((balance - lum) / max(1e-6, balance), 0.0, 1.0)
    highlight_weight = np.clip((lum - balance) / max(1e-6, 1.0 - balance), 0.0, 1.0)
    out = image.copy()
    out[..., :3] += (shadow - 0.5) * shadow_weight * amount + (highlight - 0.5) * highlight_weight * amount
    return {"output": image_value(out)}


@_processor("desaturate")
def _desaturate(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    rgb = image[..., :3]
    mode = str(params.get("mode", "Luma (Rec.709)"))
    if mode == "Average":
        grey = np.mean(rgb, axis=-1, keepdims=True)
    elif mode == "Max":
        grey = np.max(rgb, axis=-1, keepdims=True)
    elif mode == "Min":
        grey = np.min(rgb, axis=-1, keepdims=True)
    else:
        grey = _luma(image)[..., None]
    amount = float(params.get("amount", 1.0))
    out = image.copy()
    out[..., :3] = out[..., :3] * (1.0 - amount) + grey * amount
    return {"output": image_value(out)}


@_processor("gradient_map")
def _gradient_map(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    low, high = _colour(params.get("color1", "#000000"))[:3], _colour(params.get("color2", "#ffffff"))[:3]
    amount = float(params.get("amount", 1.0))
    lum = np.clip(_luma(image), 0.0, 1.0)[..., None]
    mapped = low + (high - low) * lum
    out = image.copy()
    out[..., :3] = out[..., :3] * (1.0 - amount) + mapped * amount
    return {"output": image_value(out)}


@_processor("clamp")
def _clamp(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    minimum, maximum = float(params.get("minimum", 0.0)), float(params.get("maximum", 1.0))
    softness = float(params.get("softness", 0.0))
    out = image.copy()
    if softness > 0.0:
        out[..., :3] = _soft_clip(out[..., :3], minimum, maximum, softness)
    else:
        out[..., :3] = np.clip(out[..., :3], minimum, maximum)
    return {"output": image_value(out)}


def _soft_clip(values: np.ndarray, minimum: float, maximum: float, softness: float) -> np.ndarray:
    """A smooth shoulder approaching min / max instead of a hard clip."""
    span = max(1e-6, softness)
    below = minimum + span * np.log1p(np.exp((values - minimum) / span))
    above = maximum - span * np.log1p(np.exp((maximum - values) / span))
    return np.where(values < minimum, below, np.where(values > maximum, above, values)).astype(np.float32)


@_processor("tonemap")
def _tonemap(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    mode = str(params.get("mode", "Reinhard"))
    exposure = float(params.get("exposure", 0.0))
    values = np.clip(image[..., :3] * (2.0 ** exposure), 0.0, None)
    if mode == "Filmic":
        mapped = (values * (2.51 * values + 0.03)) / (values * (2.43 * values + 0.59) + 0.14)
    elif mode == "Exponential":
        mapped = 1.0 - np.exp(-values)
    else:
        mapped = values / (1.0 + values)
    out = image.copy()
    out[..., :3] = np.clip(mapped, 0.0, 1.0)
    return {"output": image_value(out)}


@_processor("color_space")
def _color_space(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    mode = str(params.get("mode", "sRGB → linear"))
    out = image.copy()
    out[..., :3] = _srgb_to_linear(out[..., :3]) if mode.startswith("sRGB") else _linear_to_srgb(out[..., :3])
    return {"output": image_value(out)}


@_processor("false_color")
def _false_color(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    lum = _luma(image)
    colours = np.array([[0.0, 0.0, 0.2], [0.0, 0.2, 1.0], [0.0, 0.8, 0.8], [0.0, 0.8, 0.0],
                        [0.8, 0.8, 0.0], [1.0, 0.4, 0.0], [1.0, 0.0, 0.0]], dtype=np.float32)
    indices = np.clip((lum * len(colours)).astype(np.int32), 0, len(colours) - 1)
    out = image.copy()
    out[..., :3] = colours[indices]
    return {"output": image_value(out)}


@_processor("bleach_bypass")
def _bleach_bypass(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    amount = float(params.get("amount", 1.0))
    lum = _luma(image)[..., None]
    out = image.copy()
    out[..., :3] = (lum + (out[..., :3] - lum) * (1.0 - 0.7 * amount)) * (1.0 + 0.25 * amount)
    return {"output": image_value(out)}


@_processor("color_suppress")
def _color_suppress(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    target = float(params.get("hue", 120.0)) / 360.0
    amount = float(params.get("amount", 1.0))
    hsv = _rgb_to_hsv(image[..., :3])
    distance = np.abs(((hsv[..., 0] - target + 0.5) % 1.0) - 0.5) * 2.0
    weight = np.clip(1.0 - distance, 0.0, 1.0) ** 2 * amount
    hsv[..., 1] *= (1.0 - weight)
    out = image.copy()
    out[..., :3] = _hsv_to_rgb(hsv)
    return {"output": image_value(out)}


# --- channel processors ---------------------------------------------------------------------------------------
@_processor("separate_rgba")
def _separate_rgba(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    return {key: scalar_value(image[..., index]) for index, key in enumerate(("r", "g", "b", "a"))}


@_processor("separate_rgb")
def _separate_rgb(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    return {key: scalar_value(image[..., index]) for index, key in enumerate(("r", "g", "b"))}


@_processor("combine_rgba")
def _combine_rgba(inputs, params, context):
    """Pack channel planes into RGBA at the declared `r` domain, fitting auxiliary planes to it."""
    domain = resolve_domain("combine_rgba", inputs, context)
    channels = [to_scalar(inputs.get(key), context, domain, fit=True) for key in ("r", "g", "b")]
    if inputs.get("a") is not None:
        alpha = to_scalar(inputs.get("a"), context, domain, fit=True)
    else:
        alpha = np.ones(domain, np.float32)
    return {"output": image_value(_zero_unsafe_rgb(np.stack([*channels, alpha], axis=-1)))}


@_processor("combine_rgb")
def _combine_rgb(inputs, params, context):
    """Pack RGB channel planes at the declared `r` domain with opaque alpha."""
    domain = resolve_domain("combine_rgb", inputs, context)
    channels = [to_scalar(inputs.get(key), context, domain, fit=True) for key in ("r", "g", "b")]
    alpha = np.ones(domain, np.float32)
    return {"output": image_value(_zero_unsafe_rgb(np.stack([*channels, alpha], axis=-1)))}


@_processor("separate_hsva")
def _separate_hsva(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    hsv = _rgb_to_hsv(image[..., :3])
    return {"h": scalar_value(hsv[..., 0]), "s": scalar_value(hsv[..., 1]), "v": scalar_value(hsv[..., 2]),
            "a": scalar_value(image[..., 3])}


@_processor("combine_hsva")
def _combine_hsva(inputs, params, context):
    """Pack HSV channel planes at the declared `h` domain, fitting auxiliaries to it."""
    domain = resolve_domain("combine_hsva", inputs, context)
    hsv = np.stack([to_scalar(inputs.get(key), context, domain, fit=True) for key in ("h", "s", "v")], axis=-1)
    if inputs.get("a") is not None:
        alpha = to_scalar(inputs.get("a"), context, domain, fit=True)
    else:
        alpha = np.ones(domain, np.float32)
    return {"output": image_value(_zero_unsafe_rgb(
        np.concatenate([_hsv_to_rgb(hsv), alpha[..., None]], axis=-1)))}


@_processor("shuffle")
def _shuffle(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    lum = _luma(image)
    sources = {"R": image[..., 0], "G": image[..., 1], "B": image[..., 2], "A": image[..., 3],
               "Luma": lum, "0": np.zeros_like(lum), "1": np.ones_like(lum)}
    channels = [sources.get(str(params.get(key, key.upper())), image[..., index])
                for index, key in enumerate(("r", "g", "b", "a"))]
    return {"output": image_value(_zero_unsafe_rgb(np.stack(channels, axis=-1)))}


@_processor("set_alpha")
def _set_alpha(inputs, params, context):
    domain = resolve_domain("set_alpha", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    alpha = to_mask(inputs.get("mask"), context, domain, fit=True)
    out = image.copy()
    out[..., 3] = alpha
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("alpha_from_luma")
def _alpha_from_luma(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    matte = np.clip(_luma(image), 0.0, 1.0)
    out = image.copy()
    out[..., 3] = matte
    return {"output": image_value(_zero_unsafe_rgb(out)), "matte": mask_value(matte)}


@_processor("invert_alpha")
def _invert_alpha(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    out = image.copy()
    out[..., 3] = 1.0 - out[..., 3]
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("premultiply")
def _premultiply(inputs, params, context):
    """Explicit pointwise premultiply node: straight RGB × alpha, alpha copied through untouched."""
    image = to_image(inputs.get("input"), context)
    return {"output": image_value(premultiply(image))}


@_processor("unpremultiply")
def _unpremultiply(inputs, params, context):
    """Explicit pointwise unpremultiply node: safe-alpha division or RGB 0, alpha bit-identical."""
    image = to_image(inputs.get("input"), context)
    return {"output": image_value(unpremultiply(image))}


@_processor("copy_alpha")
def _copy_alpha(inputs, params, context):
    """Copy the source alpha plane onto the primary image at the declared `input` domain."""
    domain = resolve_domain("copy_alpha", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    source = to_image(inputs.get("source"), context, domain, fit=True)
    out = image.copy()
    out[..., 3] = source[..., 3]
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("copy_rgb")
def _copy_rgb(inputs, params, context):
    """Copy the source RGB channels onto the primary image at the declared `input` domain."""
    domain = resolve_domain("copy_rgb", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    source = to_image(inputs.get("source"), context, domain, fit=True)
    out = image.copy()
    out[..., :3] = source[..., :3]
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("channel_boolean")
def _channel_boolean(inputs, params, context):
    domain = resolve_domain("channel_boolean", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    other = to_image(inputs.get("b"), context, domain, fit=True)
    operation = str(params.get("operation", "Add"))
    value = float(params.get("value", 1.0))
    a = image[..., :3]
    b = other[..., :3] * value
    if operation == "Subtract":
        out = a - b
    elif operation == "Multiply":
        out = a * b
    elif operation == "Divide":
        out = a / np.where(np.abs(b) > ALPHA_EPSILON, b, ALPHA_EPSILON)
    elif operation == "Min":
        out = np.minimum(a, b)
    elif operation == "Max":
        out = np.maximum(a, b)
    elif operation == "Difference":
        out = np.abs(a - b)
    else:
        out = a + b
    result = image.copy()
    result[..., :3] = out
    return {"output": image_value(_zero_unsafe_rgb(result))}


@_processor("set_channel")
def _set_channel(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    index = {"R": 0, "G": 1, "B": 2, "A": 3}.get(str(params.get("channel", "R")), 0)
    out = image.copy()
    out[..., index] = float(params.get("value", 1.0))
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("extract_pass")
def _extract_pass(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    channel = str(params.get("channel", "R"))
    if channel == "Luma":
        return {"value": scalar_value(_luma(image))}
    index = {"R": 0, "G": 1, "B": 2, "A": 3}.get(channel, 0)
    return {"value": scalar_value(image[..., index])}


@_processor("combine_pass")
def _combine_pass(inputs, params, context):
    domain = resolve_domain("combine_pass", inputs, context)
    channels = [to_scalar(inputs.get(key), context, domain, fit=True) for key in ("r", "g", "b")]
    return {"output": image_value(np.stack([*channels, np.ones(domain, np.float32)], axis=-1))}


@_processor("alpha_threshold")
def _alpha_threshold(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    threshold = float(params.get("threshold", 0.5))
    softness = float(params.get("softness", 0.0))
    out = image.copy()
    out[..., 3] = _smoothstep(threshold - softness, threshold + softness, out[..., 3])
    return {"output": image_value(_zero_unsafe_rgb(out))}


# --- transform processors -------------------------------------------------------------------------------------
def _require_dimension(kind: str, name: str, value: Any) -> int:
    """Validate one explicit output dimension before any allocation (1 .. MAX_IMAGE_DIMENSION)."""
    try:
        dimension = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"node '{kind}': {name} must be an integer, got {value!r}") from error
    if dimension <= 0:
        raise ValueError(f"node '{kind}': {name} must be positive, got {dimension}")
    if dimension > MAX_IMAGE_DIMENSION:
        raise ValueError(f"node '{kind}': {name} {dimension} exceeds MAX_IMAGE_DIMENSION "
                         f"({MAX_IMAGE_DIMENSION})")
    return dimension


def _require_output_shape(kind: str, height: int, width: int) -> tuple[int, int]:
    """Validate an explicit output `(height, width)` (checks width first so messages stay stable)."""
    width = _require_dimension(kind, "width", width)
    height = _require_dimension(kind, "height", height)
    return height, width


def _resample_image(image: np.ndarray, width: int, height: int, order: int = 1) -> np.ndarray:
    """Resize a straight-alpha `(H, W, 4)` image to exact `(height, width)` through the alpha-safe sampler.

    Coordinates map the source's first and last pixel centres onto the target's first and last pixel
    centres (the same endpoint convention as `ndimage.zoom`) and the shared `sample_premultiplied` helper
    interpolates premultiplied RGBA, so hidden RGB under alpha 0 never contributes to a visible pixel and
    transparent samples return RGB exactly 0.  Dimensions are validated by the caller before this runs.
    """
    image = np.asarray(image, dtype=np.float32)
    if image.shape[0] == height and image.shape[1] == width:
        # A same-size resample is an identity for visible colour, but still passes through the shared
        # premultiplied contract so hidden RGB under unsafe alpha is cleared instead of copied out.
        return run_premultiplied(image, lambda premultiplied: premultiplied)
    source_y = np.linspace(0.0, image.shape[0] - 1.0, height, dtype=np.float32)
    source_x = np.linspace(0.0, image.shape[1] - 1.0, width, dtype=np.float32)
    grid_x, grid_y = np.meshgrid(source_x, source_y)
    return _sample(image, grid_x.astype(np.float32), grid_y.astype(np.float32), order)


def _crop_feather_matte(height: int, width: int, feather: float) -> np.ndarray:
    """A cropped-shape smoothstep matte: 0 at the crop border, 1 once `feather` pixels inside."""
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    distance = np.minimum(np.minimum(x, (width - 1) - x), np.minimum(y, (height - 1) - y))
    # Keep at least one fully opaque centre pixel for small crops so a large feather never turns the
    # whole crop transparent (the feather radius itself is the number of pixels available inward).
    span = max(1.0, min(height, width) / 2.0 - 1.0)
    fade = min(float(feather), span)
    if fade <= 0.0:
        return np.ones((height, width), dtype=np.float32)
    t = np.clip(distance / fade, 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _inverse_transform(image: np.ndarray, translate_x: float, translate_y: float, rotate: float, scale: float,
                       center_x: float, center_y: float, order: int) -> np.ndarray:
    """Resample `image` through the inverse of a translate / rotate / scale transform."""
    height, width = image.shape[:2]
    cx, cy = center_x * (width - 1), center_y * (height - 1)
    angle = np.radians(-rotate)
    cos_a, sin_a = np.cos(angle), np.sin(angle)
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    px = x - cx - translate_x
    py = y - cy - translate_y
    sx = (cos_a * px - sin_a * py) / max(1e-6, scale) + cx
    sy = (sin_a * px + cos_a * py) / max(1e-6, scale) + cy
    return _sample(image, sx, sy, order)


@_processor("transform")
def _transform(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    order = {"Nearest": 0, "Bilinear": 1, "Bicubic": 3}.get(str(params.get("filter", "Bilinear")), 1)
    out = _inverse_transform(image, float(params.get("translate_x", 0.0)), float(params.get("translate_y", 0.0)),
                             float(params.get("rotate", 0.0)), float(params.get("scale", 1.0)),
                             float(params.get("center_x", 0.5)), float(params.get("center_y", 0.5)), order)
    return {"output": image_value(out)}


@_processor("crop")
def _crop(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    height, width = image.shape[:2]
    x, y = float(params.get("x", 0.0)), float(params.get("y", 0.0))
    crop_w, crop_h = float(params.get("width", 1.0)), float(params.get("height", 1.0))
    # The pinned half-to-even Python `round` formula: clamped bounds, always at least one pixel.
    x0 = min(width - 1, max(0, int(round(x * (width - 1)))))
    y0 = min(height - 1, max(0, int(round(y * (height - 1)))))
    x1 = min(width, max(x0 + 1, int(round((x + crop_w) * width))))
    y1 = min(height, max(y0 + 1, int(round((y + crop_h) * height))))
    _require_output_shape("crop", y1 - y0, x1 - x0)
    out = image[y0:y1, x0:x1].copy()
    feather = float(params.get("feather", 0.0))
    if feather > 0.0 and out.size:
        matte = _crop_feather_matte(out.shape[0], out.shape[1], feather)
        out[..., 3] *= matte
        out = _zero_unsafe_rgb(out)
    return {"output": image_value(out)}


@_processor("resize")
def _resize(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    width = _require_dimension("resize", "width", params.get("width", image.shape[1]))
    height = _require_dimension("resize", "height", params.get("height", image.shape[0]))
    order = {"Nearest": 0, "Bilinear": 1, "Bicubic": 3}.get(str(params.get("filter", "Bilinear")), 1)
    return {"output": image_value(_resample_image(image, width, height, order))}


@_processor("reformat")
def _reformat(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    width = _require_dimension("reformat", "width", params.get("width", image.shape[1]))
    height = _require_dimension("reformat", "height", params.get("height", image.shape[0]))
    mode = str(params.get("fit", "Stretch"))
    if mode == "Stretch" or image.shape[0] <= 0 or image.shape[1] <= 0:
        return {"output": image_value(_resample_image(image, width, height, 1))}
    scale = max(width / image.shape[1], height / image.shape[0]) if mode == "Fill" else min(
        width / image.shape[1], height / image.shape[0])
    new_w = max(1, int(image.shape[1] * scale))
    new_h = max(1, int(image.shape[0] * scale))
    # Guard the intermediate scaled raster before it is allocated (a very wide source in Fill mode can
    # produce a stretched dimension much larger than the requested canvas).
    _require_output_shape("reformat", new_h, new_w)
    scaled = _resample_image(image, new_w, new_h, 1)
    canvas = np.zeros((height, width, 4), np.float32)
    x0, y0 = (width - new_w) // 2, (height - new_h) // 2
    destination_x0, destination_y0 = max(0, x0), max(0, y0)
    destination_x1, destination_y1 = min(width, x0 + new_w), min(height, y0 + new_h)
    if destination_x1 > destination_x0 and destination_y1 > destination_y0:
        source_x0, source_y0 = destination_x0 - x0, destination_y0 - y0
        canvas[destination_y0:destination_y1, destination_x0:destination_x1] = scaled[
            source_y0:source_y0 + (destination_y1 - destination_y0),
            source_x0:source_x0 + (destination_x1 - destination_x0)]
    return {"output": image_value(canvas)}


def _homography(source_points: np.ndarray, destination_points: np.ndarray) -> np.ndarray:
    """The 3x3 homography mapping `source_points` to `destination_points`."""
    matrix = []
    for (sx, sy), (dx, dy) in zip(source_points, destination_points):
        matrix.append([sx, sy, 1, 0, 0, 0, -dx * sx, -dx * sy, -dx])
        matrix.append([0, 0, 0, sx, sy, 1, -dy * sx, -dy * sy, -dy])
    _, _, vh = np.linalg.svd(np.asarray(matrix, np.float64))
    return (vh[-1] / vh[-1, -1]).reshape(3, 3)


@_processor("corner_pin")
def _corner_pin(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    height, width = image.shape[:2]
    destination = np.array([[params.get("x0", 0), params.get("y0", 0)],
                            [params.get("x1", 1), params.get("y1", 0)],
                            [params.get("x2", 1), params.get("y2", 1)],
                            [params.get("x3", 0), params.get("y3", 1)]], dtype=np.float64)
    source = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float64)
    inverse = _homography(destination, source)                     # destination → source for sampling
    if np.allclose(inverse, np.eye(3), atol=1e-12, rtol=0.0):
        inverse = np.eye(3)                                        # exact identity, no SVD rounding
    y, x = np.mgrid[0:height, 0:width].astype(np.float64)
    u = x / max(1.0, width - 1.0)
    v = y / max(1.0, height - 1.0)
    denom = inverse[2, 0] * u + inverse[2, 1] * v + inverse[2, 2]
    denom = np.where(np.abs(denom) > 1e-12, denom, 1e-12)
    sx = (inverse[0, 0] * u + inverse[0, 1] * v + inverse[0, 2]) / denom * (width - 1.0)
    sy = (inverse[1, 0] * u + inverse[1, 1] * v + inverse[1, 2]) / denom * (height - 1.0)
    # Sampling exactly on the frame edge must not turn into a transparent sliver because a rounded
    # coordinate landed a few ULPs outside; only snap sub-epsilon overshoot, never an intentional warp.
    sx = np.where((sx < 0.0) & (sx > -1e-6), 0.0, np.where((sx > width - 1.0) & (sx < width - 1.0 + 1e-6),
                                                          width - 1.0, sx))
    sy = np.where((sy < 0.0) & (sy > -1e-6), 0.0, np.where((sy > height - 1.0) & (sy < height - 1.0 + 1e-6),
                                                          height - 1.0, sy))
    return {"output": image_value(_sample(image, sx.astype(np.float32), sy.astype(np.float32), 1))}


@_processor("mirror")
def _mirror(inputs, params, context):
    """Flip an image.  A pure permutation of pixels, so it stays per-channel: straight RGBA *and* the hidden
    RGB under a transparent pixel travel with it, bit for bit — nothing is interpolated."""
    image = to_image(inputs.get("input"), context)
    axis = str(params.get("axis", "Horizontal"))
    out = image
    if axis in ("Horizontal", "Both"):
        out = np.flip(out, axis=1)
    if axis in ("Vertical", "Both"):
        out = np.flip(out, axis=0)
    return {"output": image_value(np.ascontiguousarray(out))}


@_processor("rotate90")
def _rotate90(inputs, params, context):
    """Quarter turns.  As with `mirror`, a lossless permutation that carries straight RGBA and hidden RGB."""
    image = to_image(inputs.get("input"), context)
    turns = {"0°": 0, "90°": 1, "180°": 2, "270°": 3}.get(str(params.get("turns", "0°")), 0)
    height, width = image.shape[:2]
    if turns % 2:
        height, width = width, height
    _require_output_shape("rotate90", height, width)
    return {"output": image_value(np.ascontiguousarray(np.rot90(image, turns)))}


@_processor("offset_wrap")
def _offset_wrap(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    dx, dy = int(round(params.get("x", 0))), int(round(params.get("y", 0)))
    if params.get("wrap", True):
        out = np.roll(image, (dy, dx), axis=(0, 1))          # a roll is a permutation: lossless, per channel
    else:
        out = _shift(image, dx, dy, order=0)                 # nearest neighbour, through the alpha helpers
    return {"output": image_value(np.ascontiguousarray(out.astype(np.float32)))}


@_processor("tile")
def _tile(inputs, params, context):
    """Replicate (optionally mirror-replicated) the image.  Copies only — straight RGBA and hidden RGB intact."""
    image = to_image(inputs.get("input"), context)
    x, y = int(params.get("x", 2)), int(params.get("y", 2))
    if x < 1 or y < 1:
        raise ValueError(f"node 'tile': tile counts x and y must be at least 1, got x={x}, y={y}")
    height, width = image.shape[:2]
    if params.get("mirror", False):
        height, width = height * 2, width * 2
    height, width = _require_output_shape("tile", height * y, width * x)
    if params.get("mirror", False):
        block = np.concatenate([image, np.flip(image, axis=1)], axis=1)
        image = np.concatenate([block, np.flip(block, axis=0)], axis=0)
    out = np.tile(image, (y, x, 1))
    return {"output": image_value(out)}


@_processor("border_extend")
def _border_extend(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    left, right = int(params.get("left", 0)), int(params.get("right", 0))
    top, bottom = int(params.get("top", 0)), int(params.get("bottom", 0))
    if min(left, right, top, bottom) < 0:
        raise ValueError(f"node 'border_extend': border values must be non-negative, got left={left}, "
                         f"right={right}, top={top}, bottom={bottom}")
    height, width = image.shape[:2]
    _require_output_shape("border_extend", height + top + bottom, width + left + right)
    mode = str(params.get("mode", "Edge"))
    padding = ((top, bottom), (left, right), (0, 0))
    if mode == "Transparent":
        out = np.pad(image, padding, mode="constant", constant_values=0.0)
    elif mode == "Wrap":
        out = np.pad(image, padding, mode="wrap")
    else:
        out = np.pad(image, padding, mode="edge")
    # Integer padding is a lossless copy (no interpolation): straight RGBA — including hidden RGB under
    # alpha 0 — travels unchanged, so an alpha-0 edge can never become opaque.
    return {"output": image_value(np.ascontiguousarray(out, dtype=np.float32))}


@_processor("shear")
def _shear(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    height, width = image.shape[:2]
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    sx = x - float(params.get("x", 0.0)) * (y - height / 2.0)
    sy = y - float(params.get("y", 0.0)) * (x - width / 2.0)
    return {"output": image_value(_sample(image, sx, sy, 1))}


@_processor("polar")
def _polar(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    height, width = image.shape[:2]
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = (x / max(1.0, width - 1.0)) * 2.0 - 1.0
    ny = (y / max(1.0, height - 1.0)) * 2.0 - 1.0
    radius = np.sqrt(nx * nx + ny * ny)
    angle = np.arctan2(ny, nx) / (2.0 * np.pi) + 0.5
    if str(params.get("mode", "Linear → Polar")).startswith("Linear"):
        sx, sy = angle * (width - 1.0), np.clip(radius, 0.0, 1.0) * (height - 1.0)
    else:
        sx, sy = np.clip(radius, 0.0, 1.0) * (width - 1.0), angle * (height - 1.0)
    return {"output": image_value(_sample(image, sx.astype(np.float32), sy.astype(np.float32), 1))}


@_processor("kaleidoscope")
def _kaleidoscope(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    height, width = image.shape[:2]
    segments = max(2, int(params.get("segments", 6)))
    offset = float(params.get("angle", 0.0)) / 360.0
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = x / max(1.0, width - 1.0) - 0.5
    ny = y / max(1.0, height - 1.0) - 0.5
    angle = np.arctan2(ny, nx) / (2.0 * np.pi) + offset
    radius = np.sqrt(nx * nx + ny * ny)
    sector = np.mod(angle * segments, 1.0)
    sector = np.where(sector > 0.5, 1.0 - sector, sector)
    sx = (sector * 2.0) * (width - 1.0)
    sy = np.clip(radius * 2.0, 0.0, 1.0) * (height - 1.0)
    return {"output": image_value(_sample(image, sx.astype(np.float32), sy.astype(np.float32), 1))}


@_processor("twirl")
def _twirl(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    height, width = image.shape[:2]
    cx, cy = (width - 1) / 2.0, (height - 1) / 2.0
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    dx, dy = x - cx, y - cy
    radius = np.sqrt(dx * dx + dy * dy) / max(1.0, min(width, height) / 2.0)
    falloff = np.clip(1.0 - radius / max(1e-6, float(params.get("radius", 0.5))), 0.0, 1.0)
    angle = float(params.get("amount", 2.0)) * falloff
    cos_a, sin_a = np.cos(angle), np.sin(angle)
    sx = cos_a * dx - sin_a * dy + cx
    sy = sin_a * dx + cos_a * dy + cy
    return {"output": image_value(_sample(image, sx, sy, 1))}


@_processor("ripple")
def _ripple(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    height, width = image.shape[:2]
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    amplitude = float(params.get("amplitude", 20.0))
    wavelength = max(1.0, float(params.get("wavelength", 100.0)))
    phase = np.radians(float(params.get("phase", 0.0)))
    direction = str(params.get("direction", "Horizontal"))
    if direction == "Vertical":
        wave = np.sin(2.0 * np.pi * y / wavelength + phase)
        sx, sy = x + amplitude * wave, y
    elif direction == "Radial":
        cx, cy = (width - 1) / 2.0, (height - 1) / 2.0
        radius = np.sqrt((x - cx) ** 2 + (y - cy) ** 2)
        wave = np.sin(2.0 * np.pi * radius / wavelength + phase)
        sx, sy = x + amplitude * wave, y + amplitude * wave
    else:
        wave = np.sin(2.0 * np.pi * x / wavelength + phase)
        sx, sy = x, y + amplitude * wave
    return {"output": image_value(_sample(image, sx, sy, 1))}


@_processor("displace")
def _displace(inputs, params, context):
    domain = resolve_domain("displace", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    height, width = image.shape[:2]
    vectors = to_vector(inputs.get("vector"), context, 2, domain, fit=True)
    amount = float(params.get("amount", 20.0))
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    sx = x + vectors[..., 0] * amount
    sy = y + vectors[..., 1] * amount
    return {"output": image_value(_sample(image, sx, sy, 1))}


@_processor("stmap")
def _stmap(inputs, params, context):
    domain = resolve_domain("stmap", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    height, width = image.shape[:2]
    uv = to_vector(inputs.get("vector"), context, 2, domain, fit=True)
    sx = np.clip(uv[..., 0], 0.0, 1.0) * (width - 1.0)
    sy = np.clip(uv[..., 1], 0.0, 1.0) * (height - 1.0)
    return {"output": image_value(_sample(image, sx.astype(np.float32), sy.astype(np.float32), 1))}


@_processor("lens_distortion")
def _lens_distortion(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    height, width = image.shape[:2]
    cx, cy = float(params.get("center_x", 0.5)) * (width - 1), float(params.get("center_y", 0.5)) * (height - 1)
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = (x - cx) / max(1.0, width / 2.0)
    ny = (y - cy) / max(1.0, height / 2.0)
    radius2 = nx * nx + ny * ny
    factor = 1.0 + float(params.get("k1", 0.2)) * radius2 + float(params.get("k2", 0.0)) * radius2 * radius2
    sx = nx * factor * (width / 2.0) + cx
    sy = ny * factor * (height / 2.0) + cy
    return {"output": image_value(_sample(image, sx, sy, 1))}


# --- filter processors ----------------------------------------------------------------------------------------
@_processor("blur")
def _blur(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    radius = float(params.get("radius", 0.0))
    if radius <= 0.0:
        return {"output": image_value(image)}
    return {"output": image_value(_blur_image(image, max(1e-4, radius / 3.0)))}


@_processor("box_blur")
def _box_blur(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    radius = int(round(float(params.get("radius", 4.0))))
    if radius <= 0:
        return {"output": image_value(image)}
    size = 2 * radius + 1

    # `size` is spatial only: axis 2 would otherwise mix the four channels into one another.
    def _box(premultiplied: np.ndarray) -> np.ndarray:
        return ndimage.uniform_filter(premultiplied, size=(size, size, 1), mode="nearest")

    return {"output": image_value(run_premultiplied(image, _box))}


@_processor("median")
def _median(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    size = max(1, int(params.get("size", 3)))
    if size <= 1:
        return {"output": image_value(image)}

    def _median_filter(premultiplied: np.ndarray) -> np.ndarray:
        return ndimage.median_filter(premultiplied, size=(size, size, 1), mode="nearest")

    return {"output": image_value(run_premultiplied(image, _median_filter))}


@_processor("bilateral")
def _bilateral(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    sigma_color = max(1e-4, float(params.get("sigma_color", 0.1)))
    sigma_space = max(0.1, float(params.get("sigma_space", 5.0)))
    spatial = (sigma_space / 3.0, sigma_space / 3.0, 0.0)

    def _bilateral_filter(premultiplied: np.ndarray) -> np.ndarray:
        # Range distance and colour blend both read the premultiplied image: hidden RGB (alpha 0) is
        # already 0, so it cannot pull a transparent neighbour towards itself or leak into the output.
        base = ndimage.gaussian_filter(premultiplied, sigma=spatial, mode="nearest")
        difference = np.mean((premultiplied[..., :3] - base[..., :3]) ** 2, axis=-1)
        weight = np.exp(-difference / (2.0 * sigma_color * sigma_color))[..., None]
        return base * (1.0 - weight) + premultiplied * weight

    return {"output": image_value(run_premultiplied(image, _bilateral_filter))}


@_processor("defocus")
def _defocus(inputs, params, context):
    domain = resolve_domain("defocus", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    radius = float(params.get("radius", 8.0))
    if radius <= 0.0:
        return {"output": image_value(image)}
    sigma = max(1e-4, radius / 3.0)
    depth_input = inputs.get("depth")
    if depth_input is None:
        return {"output": image_value(_blur_image(image, sigma))}
    depth = to_scalar(depth_input, context, domain, fit=True)
    focus = float(params.get("focus", 10.0))
    depth_range = max(1e-4, float(params.get("range", 5.0)))
    weight = np.clip(1.0 - np.abs(depth - focus) / depth_range, 0.0, 1.0)[..., None]
    spatial = (sigma, sigma, 0.0)

    def _focus(premultiplied: np.ndarray) -> np.ndarray:
        blurred = ndimage.gaussian_filter(premultiplied, sigma=spatial, mode="nearest")
        return blurred * weight + premultiplied * (1.0 - weight)

    return {"output": image_value(run_premultiplied(image, _focus))}


def _average_shifts(image: np.ndarray, dx: float, dy: float, steps: int) -> np.ndarray:
    """Average shifted copies along a direction (a cheap motion blur), premultiplied end to end.

    The copies are translated and summed in premultiplied space and unpremultiplied once at the end, so a
    semi-transparent source smears as the light it actually carries and what leaves the frame stays
    transparent instead of dragging a straight colour behind it.
    """
    def _average(premultiplied: np.ndarray) -> np.ndarray:
        total = np.zeros_like(premultiplied)
        for step in range(steps):
            offset = (step - (steps - 1) / 2.0) / max(1, steps - 1)
            shift = (dy * offset, dx * offset) + (0.0,) * (premultiplied.ndim - 2)
            total += ndimage.shift(premultiplied, shift=shift, order=1, mode="constant", cval=0.0)
        return total / steps

    return run_premultiplied(image, _average)


@_processor("motion_blur", "directional_blur")
def _motion_blur(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    length = float(params.get("length", 20.0))
    if length <= 0.0:
        return {"output": image_value(image)}
    angle = np.radians(float(params.get("angle", 0.0)))
    steps = max(2, min(64, int(abs(length)) + 2))
    out = _average_shifts(image, np.cos(angle) * length, np.sin(angle) * length, steps)
    return {"output": image_value(out)}


@_processor("zoom_blur")
def _zoom_blur(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    amount = float(params.get("amount", 0.2))
    if amount <= 0.0:
        return {"output": image_value(image)}
    cx, cy = float(params.get("center_x", 0.5)), float(params.get("center_y", 0.5))
    total = np.zeros_like(image)
    steps = 12
    for step in range(steps):
        scale = 1.0 + amount * (step / (steps - 1))
        # Each copy is resampled premultiplied by `_inverse_transform`, then summed premultiplied and
        # divided once at the end: averaging straight copies would re-darken partially covered pixels.
        total += premultiply(_inverse_transform(image, 0.0, 0.0, 0.0, scale, cx, cy, 1))
    return {"output": image_value(unpremultiply(total / steps))}


@_processor("radial_blur")
def _radial_blur(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    amount = float(params.get("amount", 20.0))
    if amount <= 0.0:
        return {"output": image_value(image)}
    cx, cy = float(params.get("center_x", 0.5)), float(params.get("center_y", 0.5))
    total = np.zeros_like(image)
    steps = 12
    for step in range(steps):
        angle = amount * (step / (steps - 1) - 0.5)
        total += premultiply(_inverse_transform(image, 0.0, 0.0, angle, 1.0, cx, cy, 1))
    return {"output": image_value(unpremultiply(total / steps))}


def _bright_pass(image: np.ndarray, threshold: float) -> np.ndarray:
    """The **straight-alpha** bright pass: the RGB above the threshold, the alpha untouched.

    Callers put it through the premultiplied helpers (`_blur_image` for glow, `_average_shifts` for the
    streaks), so the threshold never double-applies alpha and hidden RGB (alpha ≤ 0) contributes nothing to
    the halo.
    """
    rgb = np.maximum(image[..., :3] - threshold, 0.0)
    return np.concatenate([rgb, image[..., 3:4]], axis=-1).astype(np.float32)


@_processor("glow", "fog_glow")
def _glow(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    threshold = float(params.get("threshold", 1.0))
    radius = float(params.get("radius", 20.0))
    intensity = float(params.get("intensity", 1.0))
    halo = _blur_image(_bright_pass(image, threshold), max(1e-4, radius / 3.0))
    # The halo may raise a pixel's alpha above zero, so the base is cleaned first: hidden RGB must never
    # become visible just because the glow spread alpha onto it.
    out = _zero_unsafe_rgb(image)
    out[..., :3] += halo[..., :3] * intensity
    out[..., 3] = np.maximum(out[..., 3], halo[..., 3] * intensity)
    return {"output": image_value(out)}


@_processor("streaks")
def _streaks(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    length = float(params.get("length", 100.0))
    if length <= 0.0:
        return {"output": image_value(image)}
    bright = _bright_pass(image, float(params.get("threshold", 1.0)))
    angle = np.radians(float(params.get("angle", 0.0)))
    # The smear is averaged premultiplied and comes back straight, exactly like the glow halo: an edge fades
    # to transparent instead of dragging a straight colour, and hidden RGB (alpha zero) contributes nothing.
    streaks = _average_shifts(bright, np.cos(angle) * length, np.sin(angle) * length, 24)
    out = image.copy()
    out[..., :3] += streaks[..., :3]
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("high_pass")
def _high_pass(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    blurred = _blur_image(image, max(1e-4, float(params.get("radius", 5.0)) / 3.0))
    out = image.copy()
    out[..., :3] = image[..., :3] - blurred[..., :3] + 0.5
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("low_pass")
def _low_pass(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    return {"output": image_value(_blur_image(image, max(1e-4, float(params.get("radius", 5.0)) / 3.0)))}


@_processor("sharpen")
def _sharpen(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    blurred = _blur_image(image, max(1e-4, float(params.get("radius", 2.0)) / 3.0))
    amount = float(params.get("amount", 1.0))
    out = image.copy()
    out[..., :3] = image[..., :3] + (image[..., :3] - blurred[..., :3]) * amount
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("edge_detect")
def _edge_detect(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    grey = _luma(image)
    mode = str(params.get("mode", "Sobel"))
    if mode == "Laplacian":
        edge = np.abs(ndimage.laplace(grey))
    elif mode == "Prewitt":
        edge = np.hypot(ndimage.prewitt(grey, axis=0), ndimage.prewitt(grey, axis=1))
    else:
        edge = np.hypot(ndimage.sobel(grey, axis=0), ndimage.sobel(grey, axis=1))
    edge = np.clip(edge, 0.0, 1.0)
    out = image.copy()
    out[..., :3] = edge[..., None]
    return {"output": image_value(out)}


@_processor("emboss")
def _emboss(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    grey = _luma(image)
    angle = np.radians(float(params.get("angle", 45.0)))
    dx, dy = np.cos(angle), np.sin(angle)
    embossed = ndimage.sobel(grey, axis=1) * dx + ndimage.sobel(grey, axis=0) * dy
    out = image.copy()
    out[..., :3] = 0.5 + embossed[..., None] * float(params.get("strength", 1.0)) * 0.5
    return {"output": image_value(out)}


def _morph_alpha(image: np.ndarray, size: int, operation: str) -> np.ndarray:
    """Morphological erode / dilate / open / close of the four premultiplied RGBA channels.

    The whole premultiplied pixel is filtered (not just alpha) and the result is safely unpremultiplied.
    That intentionally lets the structuring element clip colour as well as coverage at transparent and
    semi-transparent edges, and keeps hidden RGB under alpha 0 at zero so it cannot bleed into the result.
    """
    if size <= 0:
        return image
    kernel = (int(size), int(size), 1)                    # spatial only: never mix the channel axis

    def _morph(premultiplied: np.ndarray) -> np.ndarray:
        out = premultiplied
        if operation in ("erode", "open"):
            out = ndimage.minimum_filter(out, size=kernel, mode="nearest")
        if operation == "open":
            out = ndimage.maximum_filter(out, size=kernel, mode="nearest")
        if operation in ("dilate", "close"):
            out = ndimage.maximum_filter(out, size=kernel, mode="nearest")
        if operation == "close":
            out = ndimage.minimum_filter(out, size=kernel, mode="nearest")
        return out

    return run_premultiplied(image, _morph)


@_processor("erode")
def _erode(inputs, params, context):
    return {"output": image_value(_morph_alpha(to_image(inputs.get("input"), context),
                                               int(params.get("size", 2)), "erode"))}


@_processor("dilate")
def _dilate(inputs, params, context):
    return {"output": image_value(_morph_alpha(to_image(inputs.get("input"), context),
                                               int(params.get("size", 2)), "dilate"))}


@_processor("open")
def _open(inputs, params, context):
    return {"output": image_value(_morph_alpha(to_image(inputs.get("input"), context),
                                               int(params.get("size", 2)), "open"))}


@_processor("close")
def _close(inputs, params, context):
    return {"output": image_value(_morph_alpha(to_image(inputs.get("input"), context),
                                               int(params.get("size", 2)), "close"))}


@_processor("denoise")
def _denoise(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    size = max(1, int(params.get("size", 3)))
    strength = float(params.get("strength", 0.5))
    if size <= 1 or strength <= 0.0:
        return {"output": image_value(image)}
    kernel = (size, size, 1)

    def _clean(premultiplied: np.ndarray) -> np.ndarray:
        smoothed = ndimage.median_filter(premultiplied, size=kernel, mode="nearest")
        return premultiplied * (1.0 - strength) + smoothed * strength

    return {"output": image_value(run_premultiplied(image, _clean))}


@_processor("pixelate")
def _pixelate(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    size = max(1, int(params.get("size", 8)))
    if size <= 1:
        return {"output": image_value(image)}
    height, width = image.shape[:2]

    def _mosaic(premultiplied: np.ndarray) -> np.ndarray:
        # Many premultiplied cells into one (nearest downsample), fit them, then fit back up to the full
        # frame; the cells carry colour and coverage together and are unpremultiplied once at the end.
        small = ndimage.zoom(premultiplied, (1.0 / size, 1.0 / size, 1.0), order=0)
        small = _fit_channels(small, max(1, height // size), max(1, width // size), 4)
        return _fit_channels(small, height, width, 4)

    return {"output": image_value(run_premultiplied(image, _mosaic))}


@_processor("diffusion")
def _diffusion(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    blurred = _blur_image(image, max(1e-4, float(params.get("radius", 20.0)) / 3.0))
    intensity = float(params.get("intensity", 0.5))
    # The clean base matters here: mixing straight RGB would carry a hidden bright pixel's colour into the
    # diffuse layer even where its alpha is zero.
    out = _zero_unsafe_rgb(image) * (1.0 - intensity) + blurred * intensity
    return {"output": image_value(out)}


# --- composite processors -------------------------------------------------------------------------------------
def _composite_inputs(kind: str, inputs: dict, context: EvalContext, fg_key: str, bg_key: str):
    """Resolve a composite kind's domain and fit both images (and the optional mask) to it.

    The declared `domain_input` socket always owns the output shape; the other image socket is
    resampled through `to_image(..., fit=True)` (the shared alpha-safe sampler) and masks through
    `to_mask(..., fit=True)` so mismatched graphs never resize the output or let hidden RGB bleed.
    """
    domain = resolve_domain(kind, inputs, context)
    fg = to_image(inputs.get(fg_key), context, domain, fit=True)
    bg = to_image(inputs.get(bg_key), context, domain, fit=True)
    mask = to_mask(inputs.get("mask"), context, domain, fit=True) if inputs.get("mask") is not None else None
    return fg, bg, mask


@_processor("mix")
def _mix(inputs, params, context):
    return _mix_impl("mix", inputs, params, context)


@_processor("merge")
def _merge(inputs, params, context):
    return _mix_impl("merge", inputs, params, context)


def _mix_impl(kind: str, inputs, params, context):
    # Both the canonical sockets (`fg`/`bg` for mix, `a`/`b` for merge) and the legacy aliases remain valid;
    # the effective declared domain socket (bg / b) wins once either spelling is supplied.
    effective = dict(inputs)
    if kind == "mix":
        if effective.get("fg") is None and effective.get("a") is not None:
            effective["fg"] = effective.pop("a")
        if effective.get("bg") is None and effective.get("b") is not None:
            effective["bg"] = effective.pop("b")
        fg_key, bg_key = "fg", "bg"
    else:
        if effective.get("a") is None and effective.get("fg") is not None:
            effective["a"] = effective.pop("fg")
        if effective.get("b") is None and effective.get("bg") is not None:
            effective["b"] = effective.pop("bg")
        fg_key, bg_key = "a", "b"
    fg, bg, mask = _composite_inputs(kind, effective, context, fg_key, bg_key)
    mode = str(params.get("blend", params.get("operation", "Over")))
    factor = float(params.get("factor", params.get("mix", 1.0)))
    return {"output": image_value(_mix_images(fg, bg, factor, mode, mask))}


@_processor("alpha_over")
def _alpha_over(inputs, params, context):
    fg, bg, mask = _composite_inputs("alpha_over", inputs, context, "fg", "bg")
    return {"output": image_value(_mix_images(fg, bg, float(params.get("factor", 1.0)), "Over", mask))}


@_processor("alpha_under")
def _alpha_under(inputs, params, context):
    fg, bg, mask = _composite_inputs("alpha_under", inputs, context, "fg", "bg")
    return {"output": image_value(_mix_images(bg, fg, float(params.get("factor", 1.0)), "Over", mask))}


@_processor("porter_duff")
def _porter_duff(inputs, params, context):
    """Explicit straight-alpha Porter-Duff compositing for the six declared modes.

    `Over` and `Under` delegate to the shared premultiplied source-over helper (`Under` composites the
    background as source over the foreground backdrop); `In`, `Out`, `Atop` and `Xor` compute their
    reference `co` / `ao` equations in float64, then return straight float32 RGB via the shared
    `unpremultiply` helper and `safe_alpha` (RGB exactly 0 where the output alpha is unsafe).  Output
    alpha alone is clipped to 0..1.  Unknown modes are rejected rather than silently falling back.
    """
    fg, bg, _ = _composite_inputs("porter_duff", inputs, context, "fg", "bg")
    mode = str(params.get("mode", "Over"))
    if mode == "Over":
        return {"output": image_value(_over(fg, bg))}
    if mode == "Under":
        return {"output": image_value(_over(bg, fg))}
    if mode not in ("In", "Out", "Atop", "Xor"):
        raise ValueError(f"Unknown Porter-Duff mode: {mode!r}")
    source_rgb = fg[..., :3].astype(np.float64)
    backdrop_rgb = bg[..., :3].astype(np.float64)
    source_alpha = fg[..., 3].astype(np.float64)
    backdrop_alpha = bg[..., 3].astype(np.float64)
    if mode == "In":
        ao_raw = source_alpha * backdrop_alpha
        co = ao_raw[..., None] * source_rgb
    elif mode == "Out":
        ao_raw = source_alpha * (1.0 - backdrop_alpha)
        co = ao_raw[..., None] * source_rgb
    elif mode == "Atop":
        ao_raw = backdrop_alpha
        co = ((source_alpha * backdrop_alpha)[..., None] * source_rgb
              + ((1.0 - source_alpha) * backdrop_alpha)[..., None] * backdrop_rgb)
    else:  # Xor
        source_coverage = source_alpha * (1.0 - backdrop_alpha)
        backdrop_coverage = backdrop_alpha * (1.0 - source_alpha)
        ao_raw = source_coverage + backdrop_coverage
        co = source_coverage[..., None] * source_rgb + backdrop_coverage[..., None] * backdrop_rgb
    premultiplied = np.empty(fg.shape, dtype=np.float32)
    premultiplied[..., :3] = co
    premultiplied[..., 3] = ao_raw
    out = unpremultiply(premultiplied)
    safe = safe_alpha(ao_raw)
    out[..., :3] = np.where(safe[..., None], out[..., :3], np.float32(0.0))
    out[..., 3] = np.clip(ao_raw, 0.0, 1.0).astype(np.float32)
    return {"output": image_value(out)}


def _switch_index(params: Mapping[str, Any]) -> int:
    """The clamped 1..4 socket index of a switch node."""
    try:
        index = int(params.get("index", 1))
    except (TypeError, ValueError):
        index = 1
    return min(4, max(1, index))


def _missing_switch_diagnostic(kind: str, index: int, context: EvalContext) -> None:
    context.record_diagnostic(f"node '{kind}': selected input 'input{index}' is missing; no other branch is "
                              "used and the output defaults to the context domain")


@_processor("switch")
def _switch(inputs, params, context):
    """Output only the clamped selected socket; a missing selection is transparent at the context domain."""
    index = _switch_index(params)
    chosen = inputs.get(f"input{index}")
    if chosen is None:
        _missing_switch_diagnostic("switch", index, context)
        return {"output": image_value(np.zeros((context.height, context.width, 4), dtype=np.float32))}
    return {"output": image_value(to_image(chosen, context))}


@_processor("key_mix")
def _key_mix(inputs, params, context):
    domain = resolve_domain("key_mix", inputs, context)
    fg = to_image(inputs.get("fg"), context, domain, fit=True)
    bg = to_image(inputs.get("bg"), context, domain, fit=True)
    mask = to_mask(inputs.get("mask"), context, domain, fit=True)
    return {"output": image_value(_mix_images(fg, bg, 1.0, "Over", mask))}


def _z_combine_impl(kind: str, inputs, params, context):
    domain = resolve_domain(kind, inputs, context)
    image_a = to_image(inputs.get("image_a"), context, domain, fit=True)
    image_b = to_image(inputs.get("image_b"), context, domain, fit=True)
    depth_a = to_scalar(inputs.get("depth_a"), context, domain, fit=True)
    depth_b = to_scalar(inputs.get("depth_b"), context, domain, fit=True)
    choose_a = depth_a <= depth_b
    weight = np.where(choose_a, 1.0, 0.0)[..., None]
    image = _zero_unsafe_rgb(image_a * weight + image_b * (1.0 - weight))
    return {"output": image_value(image), "depth": depth_value(np.minimum(depth_a, depth_b))}


@_processor("z_combine")
def _z_combine(inputs, params, context):
    return _z_combine_impl("z_combine", inputs, params, context)


@_processor("depth_merge")
def _depth_merge(inputs, params, context):
    return _z_combine_impl("depth_merge", inputs, params, context)


@_processor("dissolve")
def _dissolve(inputs, params, context):
    """Interpolate two straight-alpha images in premultiplied space, then safely unpremultiply once."""
    a, b, _ = _composite_inputs("dissolve", inputs, context, "a", "b")
    factor = float(params.get("factor", 0.5))
    premultiplied = premultiply(a) * (1.0 - factor) + premultiply(b) * factor
    return {"output": image_value(unpremultiply(premultiplied))}


@_processor("difference")
def _difference(inputs, params, context):
    """Absolute RGB channel difference × gain using the first input's alpha (hidden RGB zeroed)."""
    a, b, _ = _composite_inputs("difference", inputs, context, "a", "b")
    gain = float(params.get("gain", 1.0))
    out = a.copy()
    out[..., :3] = np.abs(a[..., :3] - b[..., :3]) * gain
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("light_wrap")
def _light_wrap(inputs, params, context):
    """Add safely blurred background light to foreground edges in proportion to inverse foreground alpha.

    `wrap` is the shared premultiplied Gaussian of `bg` (hidden RGB cannot bleed), weighted by
    `(1 - fg.a) * (1 - mask) * intensity`; the result keeps the foreground alpha and zeroes RGB wherever
    that alpha is unsafe.
    """
    fg, bg, mask = _composite_inputs("light_wrap", inputs, context, "fg", "bg")
    radius = max(0.1, float(params.get("radius", 30.0)) / 3.0)
    intensity = float(params.get("intensity", 0.6))
    wrap = _blur_image(bg, radius)
    edge = (1.0 - np.clip(fg[..., 3], 0.0, 1.0))[..., None]
    if mask is not None:
        edge = edge * (1.0 - mask[..., None])
    out = fg.copy()
    out[..., :3] += wrap[..., :3] * edge * intensity
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("drop_shadow")
def _drop_shadow(inputs, params, context):
    """Composite the image over a shadow filled with the linearised shadow colour (default black)."""
    domain = resolve_domain("drop_shadow", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    if inputs.get("mask") is not None:
        matte = to_mask(inputs.get("mask"), context, domain, fit=True)
    else:
        matte = image[..., 3]
    dx, dy = float(params.get("offset_x", 20.0)), float(params.get("offset_y", 20.0))
    shadow_alpha = _blur_plane(_shift(matte, dx, dy, order=1), max(1e-4, float(params.get("blur", 12.0)) / 3.0))
    shadow_alpha = np.clip(shadow_alpha, 0.0, 1.0) * float(params.get("opacity", 0.6))
    shadow = np.empty_like(image)
    shadow[..., :3] = _colour(params.get("color", "#000000"))[:3]
    shadow[..., 3] = shadow_alpha
    return {"output": image_value(_over(image, shadow))}


@_processor("stroke")
def _stroke(inputs, params, context):
    """Composite a solid ring of the display-coded colour over the image with shared straight-alpha maths.

    The colour parameter is decoded once to linear (sRGB EOTF via `colour.decode_colour_param`); the ring
    matte is the growth of the input alpha/mask beyond its edge, and it is composited as the source of a
    source-over operation so hidden RGB under transparent pixels cannot fringe through the ring.
    """
    domain = resolve_domain("stroke", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    if inputs.get("mask") is not None:
        matte = to_mask(inputs.get("mask"), context, domain, fit=True)
    else:
        matte = image[..., 3]
    width = max(1, int(params.get("width", 4)))
    ring = np.clip(ndimage.maximum_filter(matte, size=2 * width + 1, mode="nearest") - matte, 0.0, 1.0)
    colour = _colour(params.get("color", "#ffffff"))[:3]
    ring_image = np.empty_like(image)
    ring_image[..., :3] = colour
    ring_image[..., 3] = ring
    return {"output": image_value(_over(ring_image, image))}


@_processor("texture_overlay")
def _texture_overlay(inputs, params, context):
    texture, image, mask = _composite_inputs("texture_overlay", inputs, context, "texture", "input")
    mode = str(params.get("mode", "Overlay"))
    return {"output": image_value(_mix_images(texture, image, float(params.get("factor", 1.0)), mode, mask))}


@_processor("premultiplied_merge")
def _premultiplied_merge(inputs, params, context):
    """Explicit pointwise premultiply node: RGB × alpha with alpha unchanged (no composite double step).

    The foreground (or legacy `input`, falling back to `bg` when only the backdrop socket is wired) is
    fitted to the declared `bg` domain through the shared alpha-safe sampler and passed through the shared
    `premultiply` helper; `factor` remains for graph compatibility and does not rescale again.
    """
    domain = resolve_domain("premultiplied_merge", inputs, context)
    value = inputs.get("fg")
    if value is None:
        value = inputs.get("input")
    if value is None:
        value = inputs.get("bg")
    return {"output": image_value(premultiply(to_image(value, context, domain, fit=True)))}


# --- mask / keying processors ---------------------------------------------------------------------------------
@_processor("rectangle_mask")
def _rectangle_mask(inputs, params, context):
    matte = _shape_mask(context, float(params.get("width", 1.0)), float(params.get("height", 1.0)),
                        float(params.get("center_x", 0.5)), float(params.get("center_y", 0.5)),
                        float(params.get("feather", 0.0)), False)
    return {"output": mask_value(matte)}


@_processor("ellipse_mask")
def _ellipse_mask(inputs, params, context):
    matte = _shape_mask(context, float(params.get("width", 1.0)), float(params.get("height", 1.0)),
                        float(params.get("center_x", 0.5)), float(params.get("center_y", 0.5)),
                        float(params.get("feather", 0.0)), True)
    return {"output": mask_value(matte)}


@_processor("mask_combine")
def _mask_combine(inputs, params, context):
    """Union / Intersect / Subtract / Difference two mattes on the declared `a` domain."""
    domain = resolve_domain("mask_combine", inputs, context)
    a = to_mask(inputs.get("a"), context, domain, fit=True)
    b = to_mask(inputs.get("b"), context, domain, fit=True)
    operation = str(params.get("operation", "Union"))
    if operation == "Intersect":
        out = np.minimum(a, b)
    elif operation == "Subtract":
        out = np.clip(a - b, 0.0, 1.0)
    elif operation == "Difference":
        out = np.abs(a - b)
    else:
        out = np.maximum(a, b)
    return {"output": mask_value(out)}


@_processor("mask_blur")
def _mask_blur(inputs, params, context):
    matte = to_mask(inputs.get("mask"), context)
    radius = float(params.get("radius", 8.0))
    return {"output": mask_value(_blur_plane(matte, max(0.0, radius / 3.0)))}


@_processor("mask_levels")
def _mask_levels(inputs, params, context):
    matte = to_mask(inputs.get("mask"), context)
    black, white = float(params.get("black", 0.0)), float(params.get("white", 1.0))
    gamma = float(params.get("gamma", 1.0))
    out = np.clip((matte - black) / max(1e-6, white - black), 0.0, None) ** (1.0 / max(1e-6, gamma))
    if params.get("invert", False):
        out = 1.0 - out
    return {"output": mask_value(np.clip(out, 0.0, 1.0))}


@_processor("luma_key")
def _luma_key(inputs, params, context):
    image = to_image(inputs.get("input"), context)
    low, high = float(params.get("low", 0.2)), float(params.get("high", 0.8))
    softness = float(params.get("softness", 0.1))
    matte = _smoothstep(low - softness, high + softness, _luma(image))
    out = image.copy()
    out[..., 3] *= matte
    return {"output": image_value(_zero_unsafe_rgb(out)), "matte": mask_value(matte)}


@_processor("chroma_key")
def _chroma_key(inputs, params, context):
    domain = resolve_domain("chroma_key", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    key = _colour(params.get("key", "#00ff00"))[:3]
    tolerance = max(1e-4, float(params.get("tolerance", 0.15)))
    softness = max(1e-4, float(params.get("softness", 0.05)))
    distance = np.sqrt(np.sum((image[..., :3] - key) ** 2, axis=-1))
    matte = _smoothstep(tolerance, tolerance + softness, distance)
    out = image.copy()
    strength = float(params.get("despill", 0.5))
    if strength > 0.0:
        spill = np.argmax(key)
        if spill in (1, 2):
            other = np.max(np.delete(out[..., :3], spill, axis=-1), axis=-1)
            out[..., spill] = np.where(out[..., spill] > other,
                                       out[..., spill] * (1.0 - strength) + other * strength, out[..., spill])
    out[..., 3] *= matte
    return {"output": image_value(_zero_unsafe_rgb(out)), "matte": mask_value(matte)}


@_processor("difference_key")
def _difference_key(inputs, params, context):
    domain = resolve_domain("difference_key", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    clean = to_image(inputs.get("clean"), context, domain, fit=True)
    difference = np.abs(_luma(image) - _luma(clean))
    tolerance = max(1e-4, float(params.get("tolerance", 0.1)))
    matte = _smoothstep(tolerance, 1.0, difference)
    return {"output": mask_value(matte)}


def _despill_impl(kind: str, inputs, params, context):
    domain = resolve_domain(kind, inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    strength = float(params.get("strength", 0.5))
    if inputs.get("mask") is not None:
        mask = to_mask(inputs.get("mask"), context, domain, fit=True)
    else:
        mask = np.ones(domain, np.float32)
    out = image.copy()
    green_dominance = out[..., 1] - np.maximum(out[..., 0], out[..., 2])
    reduction = np.clip(green_dominance, 0.0, None) * strength * mask
    out[..., 1] -= reduction
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("despill")
def _despill(inputs, params, context):
    return _despill_impl("despill", inputs, params, context)


@_processor("spill_suppress")
def _spill_suppress(inputs, params, context):
    return _despill_impl("spill_suppress", inputs, params, context)


@_processor("matte_cleanup")
def _matte_cleanup(inputs, params, context):
    matte = to_mask(inputs.get("mask"), context)
    erode = int(params.get("erode", 0))
    dilate = int(params.get("dilate", 0))
    if erode > 0:
        matte = ndimage.minimum_filter(matte, size=2 * erode + 1, mode="nearest")
    if dilate > 0:
        matte = ndimage.maximum_filter(matte, size=2 * dilate + 1, mode="nearest")
    matte = _blur_plane(matte, max(0.0, float(params.get("blur", 0.0)) / 3.0))
    return {"output": mask_value(np.clip(matte, 0.0, 1.0))}


@_processor("edge_extend")
def _edge_extend(inputs, params, context):
    domain = resolve_domain("edge_extend", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    matte = to_mask(inputs.get("mask"), context, domain, fit=True)
    blurred = _blur_image(image, max(0.1, float(params.get("radius", 4.0)) / 3.0))
    blend = np.clip(matte, 0.0, 1.0)[..., None]
    out = image * blend + blurred * (1.0 - blend)
    out[..., 3] = image[..., 3]
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("holdout")
def _holdout(inputs, params, context):
    domain = resolve_domain("holdout", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    matte = to_mask(inputs.get("mask"), context, domain, fit=True)
    out = image.copy()
    out[..., 3] *= (1.0 - matte)
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("alpha_matte")
def _alpha_matte(inputs, params, context):
    return {"output": mask_value(to_mask(inputs.get("input"), context))}


@_processor("mask_mix")
def _mask_mix(inputs, params, context):
    domain = resolve_domain("mask_mix", inputs, context)
    image = to_image(inputs.get("input"), context, domain, fit=True)
    matte = to_mask(inputs.get("mask"), context, domain, fit=True)
    out = image.copy()
    out[..., 3] *= matte
    return {"output": image_value(_zero_unsafe_rgb(out))}


@_processor("matte_from_depth")
def _matte_from_depth(inputs, params, context):
    depth = to_scalar(inputs.get("depth"), context)
    near, far = float(params.get("near", 5.0)), float(params.get("far", 20.0))
    matte = 1.0 - _smoothstep(near, far, depth)
    return {"output": mask_value(matte)}


# --- source / generator processors ----------------------------------------------------------------------------
def _solid(context: EvalContext, colour: np.ndarray) -> np.ndarray:
    image = np.empty((context.height, context.width, 4), dtype=np.float32)
    image[...] = colour
    return image


@_processor("color")
def _color(inputs, params, context):
    """A constant linear colour; an explicit ``#rrggbbaa`` alpha overrides the separate alpha parameter."""
    raw = params.get("color", "#808080")
    colour = _colour(raw)
    if len(_normalise_colour(raw, "#808080")) == 7:
        colour[3] = float(params.get("alpha", 1.0))
    return {"output": image_value(_solid(context, colour))}


@_processor("gradient")
def _gradient(inputs, params, context):
    x, y = _grid(context.height, context.width)
    cx, cy = float(params.get("center_x", 0.5)), float(params.get("center_y", 0.5))
    angle = np.radians(float(params.get("angle", 0.0)))
    kind = str(params.get("type", "Linear"))
    dx, dy = x - cx, y - cy
    if kind == "Radial":
        value = np.sqrt(dx * dx + dy * dy) / 0.7071
    elif kind == "Angular":
        value = np.arctan2(dy, dx) / (2.0 * np.pi) + 0.5
    elif kind == "Diamond":
        value = np.abs(dx) + np.abs(dy)
    else:
        value = 0.5 + dx * np.cos(angle) + dy * np.sin(angle)
    value = np.clip(value, 0.0, 1.0)[..., None]
    low, high = _colour(params.get("color1", "#000000"))[:3], _colour(params.get("color2", "#ffffff"))[:3]
    rgb = low + (high - low) * value
    image = np.ones((context.height, context.width, 4), dtype=np.float32)
    image[..., :3] = rgb
    return {"output": image_value(image)}


@_processor("checker")
def _checker(inputs, params, context):
    size = max(1, int(params.get("size", 32)))
    x, y = _grid(context.height, context.width)
    px, py = (x * max(1, context.width - 1)).astype(np.int32), (y * max(1, context.height - 1)).astype(np.int32)
    parity = ((px // size) + (py // size)) % 2
    low, high = _colour(params.get("color1", "#202020"))[:3], _colour(params.get("color2", "#d0d0d0"))[:3]
    image = np.ones((context.height, context.width, 4), dtype=np.float32)
    image[..., :3] = np.where(parity[..., None] == 0, low, high)
    return {"output": image_value(image)}


@_processor("grid")
def _grid_node(inputs, params, context):
    size = max(2, int(params.get("size", 40)))
    thickness = max(1, int(params.get("thickness", 1)))
    y, x = np.mgrid[0:context.height, 0:context.width]
    lines = ((x % size) < thickness) | ((y % size) < thickness)
    low, high = _colour(params.get("color1", "#101010"))[:3], _colour(params.get("color2", "#e0e0e0"))[:3]
    image = np.ones((context.height, context.width, 4), dtype=np.float32)
    image[..., :3] = np.where(lines[..., None], high, low)
    return {"output": image_value(image)}


@_processor("noise")
def _noise(inputs, params, context):
    kind = str(params.get("type", "Fractal"))
    field = _rand_field(context, int(params.get("seed", 0))) if kind == "White" else _fractal_noise(
        context, float(params.get("scale", 40.0)), float(params.get("detail", 2.0)),
        int(params.get("seed", 0)), kind == "Turbulence")
    field = np.clip((field - 0.5) * float(params.get("contrast", 1.0)) + 0.5, 0.0, 1.0)
    image = np.ones((context.height, context.width, 4), dtype=np.float32)
    image[..., :3] = field[..., None]
    return {"output": image_value(image), "value": scalar_value(field)}


@_processor("voronoi")
def _voronoi(inputs, params, context):
    count = max(2, int(params.get("scale", 12)))
    rng = np.random.default_rng(int(params.get("seed", 0)))
    jitter = float(params.get("jitter", 1.0))
    points = [(rng.random() * context.width, rng.random() * context.height) for _ in range(count)]
    y, x = np.mgrid[0:context.height, 0:context.width].astype(np.float32)
    distance = np.full((context.height, context.width), np.inf, dtype=np.float32)
    for px, py in points:
        d = np.hypot(x - px, y - py)
        distance = np.minimum(distance, d)
    distance = distance / max(1.0, distance.max())
    wave = np.sin(distance * np.pi * jitter)
    field = np.clip(0.5 + 0.5 * wave, 0.0, 1.0)
    image = np.ones((context.height, context.width, 4), dtype=np.float32)
    image[..., :3] = field[..., None]
    return {"output": image_value(image), "value": scalar_value(field)}


@_processor("wave")
def _wave_node(inputs, params, context):
    x, y = _grid(context.height, context.width)
    scale = max(1.0, float(params.get("scale", 60.0)))
    direction = str(params.get("direction", "Horizontal"))
    phase = np.radians(float(params.get("phase", 0.0)))
    if direction == "Vertical":
        argument = y * context.height / scale
    elif direction == "Radial":
        argument = np.hypot(x - 0.5, y - 0.5) * max(context.width, context.height) / scale
    else:
        argument = x * context.width / scale
    field = 0.5 + 0.5 * np.sin(2.0 * np.pi * argument + phase) * float(params.get("amplitude", 1.0))
    field = np.clip(field, 0.0, 1.0).astype(np.float32)
    image = np.ones((context.height, context.width, 4), dtype=np.float32)
    image[..., :3] = field[..., None]
    return {"output": image_value(image), "value": scalar_value(field)}


@_processor("bricks")
def _bricks(inputs, params, context):
    size = max(4, int(params.get("size", 60)))
    mortar = max(0, int(params.get("mortar", 4)))
    y, x = np.mgrid[0:context.height, 0:context.width]
    row = y // size
    shifted = x + (row % 2) * (size // 2)
    in_x = (shifted % size) >= mortar
    in_y = (y % size) >= mortar
    brick = in_x & in_y
    low, high = _colour(params.get("color1", "#8a4b3a"))[:3], _colour(params.get("color2", "#d8d0c0"))[:3]
    image = np.ones((context.height, context.width, 4), dtype=np.float32)
    image[..., :3] = np.where(brick[..., None], low, high)
    return {"output": image_value(image)}


@_processor("shape")
def _shape(inputs, params, context):
    ellipse = str(params.get("shape", "Rectangle")) == "Ellipse"
    matte = _shape_mask(context, float(params.get("width", 0.6)), float(params.get("height", 0.6)),
                        float(params.get("center_x", 0.5)), float(params.get("center_y", 0.5)),
                        float(params.get("feather", 0.0)), ellipse)
    colour = _colour(params.get("color", "#ffffff"))
    image = _solid(context, colour)
    image[..., 3] = matte
    return {"output": image_value(_zero_unsafe_rgb(image)), "matte": mask_value(matte)}


def _resolve_read_image_path(raw: str, context: EvalContext) -> Path:
    """Resolve a stored Read Image parameter against the source, without rewriting it.

    WP4-2: ``~`` expands to the home directory and an absolute path is used as-is; a relative path
    resolves against ``Path(context.source_path).parent`` when a source is loaded, otherwise against
    ``Path.cwd()``.  The stored parameter itself is never changed.
    """
    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        return candidate
    base = Path(context.source_path).parent if context.source_path else Path.cwd()
    return base / candidate


def _read_image_pixels_ok(pixels: Any) -> bool:
    """Whether a decoded Read Image raster is a non-empty ``(H, W, 4)`` array."""
    return (isinstance(pixels, np.ndarray) and pixels.ndim == 3 and pixels.shape[2] == 4
            and pixels.shape[0] > 0 and pixels.shape[1] > 0)


def _read_image_diagnostic(context: EvalContext, key: str, reason: str, detail: str = "") -> EvaluationDiagnostic:
    """One structured ``read_image`` failure record naming the node, the resolved path and the reason."""
    return EvaluationDiagnostic(severity="error", node_id=context.node_id, kind="read_image",
                                title=context.node_title, message=f"{key}: {reason}", detail=detail,
                                fatal=True)


@_processor("read_image")
def _read_image(inputs, params, context):
    """Load a source image at the reference domain, cached by resolved path and resampled alpha-safely.

    The stored path parameter is used exactly as written (WP4-2): ``~`` expands, absolute paths are
    taken as-is and relative paths resolve against the source image's directory — or the working
    directory when no source is loaded — and the parameter itself is never rewritten.  The cache holds
    the raw source pixels keyed by the resolved path, so the same file can be reused across contexts of
    different dimensions without returning a stale resampled raster; each call resamples to the current
    context through `_resample_image` (premultiplied, so hidden RGB under transparent pixels never
    bleeds).  An empty parameter is transparent zeros with no diagnostic and no file access.  A missing,
    unreadable or undecodable file records one ``read_image`` diagnostic and raises
    ``EvaluationError``: isolated evaluation substitutes transparent defaults at the context domain so
    other branches still render, strict evaluation stops.  Failures are never cached, so a file created
    after a failed load is picked up by the next evaluation.
    """
    raw = str(params.get("path", "")).strip()
    if not raw:
        return {"output": image_value(np.zeros((context.height, context.width, 4), np.float32))}
    key = str(_resolve_read_image_path(raw, context).resolve())
    cache = context.image_cache()
    pixels = cache.get(key)
    if pixels is None:
        from .images import ImageLoadError, load_image
        try:
            pixels = load_image(key).pixels
        except (ImageLoadError, OSError, ValueError) as exc:
            reason = "not found" if not Path(key).exists() else "could not be loaded"
            raise EvaluationError(_read_image_diagnostic(context, key, reason,
                                                         f"{type(exc).__name__}: {exc}")) from exc
        if not _read_image_pixels_ok(pixels):
            shape = tuple(getattr(pixels, "shape", ()))
            raise EvaluationError(_read_image_diagnostic(context, key, "decoded image has an unexpected shape",
                                                         f"shape {shape}"))
        cache[key] = pixels
    return {"output": image_value(_resample_image(pixels, context.width, context.height, 1))}


@_processor("constant_mask")
def _constant_mask(inputs, params, context):
    return {"output": mask_value(np.full((context.height, context.width), float(params.get("value", 1.0)),
                                         dtype=np.float32))}


@_processor("noise_mask")
def _noise_mask(inputs, params, context):
    field = _fractal_noise(context, float(params.get("scale", 40.0)), float(params.get("detail", 2.0)),
                           int(params.get("seed", 0)), False)
    return {"output": mask_value(field)}


@_processor("time")
def _time(inputs, params, context):
    # WP4-4: the stored "frame" parameter is an offset added to the evaluation frame (a missing
    # offset means 0); the sum, at the context domain, is the emitted value.
    frame = context.frame + float(params.get("frame", 0))
    return {"output": scalar_value(np.full((context.height, context.width), frame, dtype=np.float32))}


@_processor("color_ramp")
def _color_ramp(inputs, params, context):
    # Generators build at the context/reference resolution, so this scalar input is explicitly fitted there;
    # other processors keep the conversion's preserve-shape default.
    value = np.clip(to_scalar(inputs.get("input"), context, fit=True), 0.0, 1.0)[..., None]
    low, high = _colour(params.get("color1", "#000000"))[:3], _colour(params.get("color2", "#ffffff"))[:3]
    image = np.ones((context.height, context.width, 4), dtype=np.float32)
    image[..., :3] = low + (high - low) * value
    return {"output": image_value(image)}


@_processor("value")
def _value(inputs, params, context):
    return {"output": scalar_value(np.full((context.height, context.width), float(params.get("value", 0.0)),
                                           dtype=np.float32))}


# --- utility processors ---------------------------------------------------------------------------------------
def _scalar_input(inputs, key: str, context: EvalContext, default: float = 0.0,
                  domain: tuple[int, int] | None = None) -> np.ndarray:
    """One scalar utility input at `domain` (the context when no domain is supplied).

    A constant broadcasts to the target shape; a supplied spatial value keeps its own shape.  Inherit
    kinds (``map_range``, ``scalar_clamp``) use the value's own shape as before.
    """
    target = domain if domain is not None else (context.height, context.width)
    value = inputs.get(key)
    if value is None:
        return np.full(target, float(default), dtype=np.float32)
    return to_scalar(value, context, domain, fit=False)


def _utility_scalar_input(kind: str, inputs: dict, key: str, context: EvalContext,
                          domain: tuple[int, int], default: float = 0.0) -> np.ndarray:
    """A scalar-utility socket that broadcasts constants only and rejects mismatched spatial fields.

    ``fit_aux_inputs`` is false for ``math`` / ``scalar_mix`` / ``compare``: a spatial aux may only match
    the resolved domain exactly.  A mismatched field is never resampled — it is ignored with a diagnostic
    and the socket's default is used, keeping the output shape at the primary domain.
    """
    value = inputs.get(key)
    if value is None:
        return np.full(domain, float(default), dtype=np.float32)
    shape = _spatial_shape(value)
    if shape is not None and shape != domain:
        context.record_diagnostic(
            f"node '{kind}': spatial input '{key}' shape {shape[0]}x{shape[1]} does not match the resolved "
            f"domain {domain[0]}x{domain[1]}; scalar utilities broadcast constants only and do not resample "
            f"mismatched spatial inputs, so '{key}' is ignored")
        return np.full(domain, float(default), dtype=np.float32)
    return to_scalar(value, context, domain, fit=False)


def _utility_mask_input(kind: str, inputs: dict, key: str, context: EvalContext,
                        domain: tuple[int, int], default: float) -> np.ndarray:
    """A 2-D utility matte that broadcasts constants / same-domain masks and rejects mismatched fields."""
    value = inputs.get(key)
    if value is None:
        return np.full(domain, float(default), dtype=np.float32)
    shape = _spatial_shape(value)
    if shape is not None and shape != domain:
        context.record_diagnostic(
            f"node '{kind}': spatial input '{key}' shape {shape[0]}x{shape[1]} does not match the resolved "
            f"domain {domain[0]}x{domain[1]}; scalar utilities broadcast constants only and do not resample "
            f"mismatched spatial inputs, so '{key}' is ignored")
        return np.full(domain, float(default), dtype=np.float32)
    return to_mask(value, context, domain, fit=False)


@_processor("math")
def _math(inputs, params, context):
    domain = resolve_domain("math", inputs, context)
    a = _utility_scalar_input("math", inputs, "input", context, domain)
    b = _utility_scalar_input("math", inputs, "b", context, domain, float(params.get("value", 1.0)))
    operation = str(params.get("operation", "Add"))
    if operation == "Subtract":
        out = a - b
    elif operation == "Multiply":
        out = a * b
    elif operation == "Divide":
        out = a / np.where(np.abs(b) > ALPHA_EPSILON, b, ALPHA_EPSILON)
    elif operation == "Power":
        out = np.power(np.clip(a, 0.0, None), b)
    elif operation == "Min":
        out = np.minimum(a, b)
    elif operation == "Max":
        out = np.maximum(a, b)
    elif operation == "Absolute":
        out = np.abs(a)
    else:
        out = a + b
    return {"output": scalar_value(out)}


@_processor("map_range")
def _map_range(inputs, params, context):
    value = _scalar_input(inputs, "input", context)
    fmin, fmax = float(params.get("from_min", 0.0)), float(params.get("from_max", 1.0))
    tmin, tmax = float(params.get("to_min", 0.0)), float(params.get("to_max", 1.0))
    fraction = (value - fmin) / max(1e-6, fmax - fmin)
    return {"output": scalar_value(tmin + fraction * (tmax - tmin))}


@_processor("scalar_clamp")
def _scalar_clamp(inputs, params, context):
    value = _scalar_input(inputs, "input", context)
    return {"output": scalar_value(np.clip(value, float(params.get("minimum", 0.0)),
                                           float(params.get("maximum", 1.0))))}


@_processor("scalar_mix")
def _scalar_mix(inputs, params, context):
    domain = resolve_domain("scalar_mix", inputs, context)
    a = _utility_scalar_input("scalar_mix", inputs, "input", context, domain)
    b = _utility_scalar_input("scalar_mix", inputs, "b", context, domain)
    factor = float(params.get("factor", 0.5))
    mask = _utility_mask_input("scalar_mix", inputs, "mask", context, domain, 1.0)
    weight = factor * np.clip(mask, 0.0, 1.0)
    return {"output": scalar_value(a * (1.0 - weight) + b * weight)}


@_processor("compare")
def _compare(inputs, params, context):
    domain = resolve_domain("compare", inputs, context)
    a = _utility_scalar_input("compare", inputs, "input", context, domain)
    b = _utility_scalar_input("compare", inputs, "b", context, domain)
    operation = str(params.get("operator", "Greater"))
    threshold = float(params.get("threshold", 0.0))
    if operation == "Less":
        out = (a - b) < threshold
    elif operation == "Equal":
        out = np.abs(a - b) <= abs(threshold) + 1e-6
    elif operation == "Not Equal":
        out = np.abs(a - b) > abs(threshold) + 1e-6
    else:
        out = (a - b) > threshold
    return {"output": scalar_value(out.astype(np.float32))}


@_processor("switch_data")
def _switch_data(inputs, params, context):
    index = _switch_index(params)
    chosen = inputs.get(f"input{index}")
    if chosen is None:
        _missing_switch_diagnostic("switch_data", index, context)
        return {"output": scalar_value(np.zeros((context.height, context.width), np.float32))}
    return {"output": scalar_value(to_scalar(chosen, context))}


# --- public entry points --------------------------------------------------------------------------------------
def process_node(kind: str, inputs: dict[str, Value], params: dict[str, Any],
                 context: EvalContext) -> dict[str, Value]:
    """Run one node's processor on typed inputs and return its typed outputs.

    WP3-2 domain contract:

    * A missing *required* primary input is recorded as a diagnostic on ``context`` (naming the kind); the
      processor still runs and the absent socket converts to transparent zeros at the context domain.
    * Outputs are never coerced back to the context resolution: a processor that changes resolution
      (``crop``, ``resize``, ...) keeps its own output shape.
    * Every IMAGE output must be a non-empty ``(H, W, 4)`` array, mask / scalar / depth outputs non-empty
      2-D arrays, vector outputs non-empty ``(H, W, C)`` arrays and colour outputs ``(4,)``; anything else
      raises ``ValueError`` naming the kind, socket and bad shape.  The strict evaluator wraps failures in
      the structured ``EvaluationError`` diagnostic model.
    """
    function = _PROCESSORS.get(kind)
    if function is None:
        return {}
    _record_missing_primary(kind, inputs, context)
    outputs = function(inputs, params, context)
    if not isinstance(outputs, dict):
        raise ValueError(f"node '{kind}': processor must return a dict of typed outputs, "
                         f"got {type(outputs).__name__}")
    _validate_outputs(kind, outputs)
    return outputs


def _record_missing_primary(kind: str, inputs: dict[str, Value], context: EvalContext) -> None:
    """Record a non-fatal diagnostic when a kind's required first input socket was not supplied."""
    # Switch nodes only require/pull the selected branch; their processor records the selected-missing
    # diagnostic itself (never a generic primary-socket message, and never a fallback to another branch).
    if kind in ("switch", "switch_data"):
        return
    spec = NODE_KINDS.get(kind)
    if spec is None or not spec.inputs:
        return
    primary = spec.inputs[0]
    if primary.required and primary.key not in inputs:
        context.record_diagnostic(f"node '{kind}': primary input '{primary.key}' is missing; "
                                  "converting it to transparent zeros at the context domain")


def _validate_outputs(kind: str, outputs: dict[str, Value]) -> None:
    """Reject non-Value outputs and empty / wrong-rank / wrong-channel / wrong-type shapes; never coerce."""
    spec = NODE_KINDS.get(kind)
    if spec is not None:
        missing = [socket.key for socket in spec.outputs if socket.key not in outputs]
        if missing:
            raise ValueError(f"node '{kind}': processor did not return declared output(s) {', '.join(missing)}")
    declared = {socket.key: socket.type for socket in spec.outputs} if spec is not None else {}
    for key, value in outputs.items():
        if not isinstance(value, Value):
            raise ValueError(f"node '{kind}' socket '{key}': processor returned {type(value).__name__}, "
                             "expected a typed Value output")
        expected_type = declared.get(key)
        if expected_type is not None and value.type is not expected_type:
            raise ValueError(f"node '{kind}' socket '{key}': expected {expected_type.value} output, "
                             f"got {value.type.value}")
        array = np.asarray(value.array)
        if value.type is SocketType.IMAGE:
            if array.ndim != 3 or array.shape[2] != 4 or not array.shape[0] or not array.shape[1]:
                raise ValueError(f"node '{kind}' socket '{key}': image outputs must be non-empty (H, W, 4) "
                                 f"arrays (4 channels), got shape {tuple(array.shape)}")
        elif value.type in (SocketType.MASK, SocketType.SCALAR, SocketType.DEPTH):
            label = value.type.value
            if array.ndim != 2 or not array.shape[0] or not array.shape[1]:
                raise ValueError(f"node '{kind}' socket '{key}': {label} outputs must be non-empty single-channel "
                                 f"2-D arrays, got shape {tuple(array.shape)}")
        elif value.type is SocketType.VECTOR:
            if array.ndim != 3 or array.shape[2] < 1 or not array.shape[0] or not array.shape[1]:
                raise ValueError(f"node '{kind}' socket '{key}': vector outputs must be non-empty (H, W, C) "
                                 f"arrays (at least 1 channel), got shape {tuple(array.shape)}")
        elif value.type is SocketType.COLOR:
            if array.shape != (4,):
                raise ValueError(f"node '{kind}' socket '{key}': colour outputs must have shape (4,) "
                                 f"(4 channels), got shape {tuple(array.shape)}")


def process(kind: str, pixels: np.ndarray, params: dict[str, Any]) -> np.ndarray:
    """Apply node `kind` to a `(H, W, 4)` linear straight-alpha image (the legacy convenience API)."""
    spec = NODE_KINDS.get(kind)
    if spec is None or not spec.outputs:
        return pixels
    context = EvalContext(pixels.shape[1], pixels.shape[0])
    outputs = process_node(kind, {"input": image_value(pixels)}, params, context)
    value = outputs.get(spec.outputs[0].key)
    return value.array if value is not None else pixels


__all__ = ["NODE_KINDS", "ADDABLE_KINDS", "GRADING_KINDS", "MAX_IMAGE_DIMENSION", "ALPHA_CATEGORIES",
           "ALPHA_CLASSIFICATIONS",
           "alpha_category", "alpha_coverage_problems", "DOMAIN_POLICIES", "DOMAIN_POLICY_KINDS", "DomainPolicy",
           "domain_policy", "domain_coverage_problems", "NodeKind", "ParamSpec", "SocketSpec", "SocketType",
           "Value", "EvalContext", "default_params", "process", "process_node", "resolve_domain", "required_inputs",
           "is_spliceable", "image_value", "mask_value",
           "scalar_value", "depth_value", "vector_value", "colour_value", "to_colour", "to_image", "to_mask",
           "to_scalar", "to_vector", "parse_colour", "REC709", "BLEND_MODES"]
