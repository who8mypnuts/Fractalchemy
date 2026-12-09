"""The node kinds and their pure-numpy processors.

Phase 1 ships one input, five point-wise (or one kernel) grading nodes and one viewer:

===========  ==========================================================  ==============================
kind         parameters                                                  operation (linear float32)
===========  ==========================================================  ==============================
`exposure`   `gain` 0.05–8, default 1 (log-scaled slider)                 RGB × gain
`gamma`      `exponent` 0.2–5, default 1                                  RGB ** (1 / exponent)
`contrast`   `amount` 0–3, default 1 (pivot 0.5, linear light)           0.5 + (RGB − 0.5) × amount
`saturation` `amount` 0–3, default 1 (Rec.709 luma)                      lum + (RGB − lum) × amount
`blur`       `radius` 0–25 px, default 0 (Gaussian)                       Gaussian blur in premultiplied space
===========  ==========================================================  ==============================

`input` and `viewer` carry no parameters.  Every processor takes and returns a `(H, W, 4)` float32
straight-alpha image; alpha is left alone (blur handles it explicitly so transparent edges do not
darken).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
from scipy import ndimage

REC709 = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


@dataclass(frozen=True)
class ParamSpec:
    """One editable parameter of a node kind.

    Attributes:
        name: The parameter key stored in the graph.
        label: The text painted in the node.
        minimum: Lowest accepted value.
        maximum: Highest accepted value.
        default: Value of a fresh node.
        log: Whether the slider is logarithmic (exposure).
        step: A single arrow-key / fine step.
        suffix: Text after the value (` px`).
    """
    name: str
    label: str
    minimum: float
    maximum: float
    default: float
    log: bool = False
    step: float = 0.01
    suffix: str = ""

    def clamp(self, value: float) -> float:
        """`value` inside this parameter's range."""
        return float(min(self.maximum, max(self.minimum, value)))

    def fraction(self, value: float) -> float:
        """Where `value` sits on the slider, 0..1 (logarithmic for `log`)."""
        v = self.clamp(value)
        if self.log:
            return float((np.log(v) - np.log(self.minimum)) / (np.log(self.maximum) - np.log(self.minimum)))
        return float((v - self.minimum) / (self.maximum - self.minimum))

    def value_at(self, fraction: float) -> float:
        """The value at slider `fraction`, 0..1."""
        f = min(1.0, max(0.0, float(fraction)))
        if self.log:
            return float(np.exp(np.log(self.minimum) + f * (np.log(self.maximum) - np.log(self.minimum))))
        return float(self.minimum + f * (self.maximum - self.minimum))


@dataclass(frozen=True)
class NodeKind:
    """A kind of node: its title, parameters and whether it can be removed.

    Attributes:
        key: Identifier stored in the graph.
        title: Text shown in the node header.
        params: Editable parameters, in display order.
        removable: False for the single input and viewer.
    """
    key: str
    title: str
    params: tuple[ParamSpec, ...] = ()
    removable: bool = True


GRADING_KINDS: tuple[NodeKind, ...] = (
    NodeKind("exposure", "Exposure", (ParamSpec("gain", "Gain", 0.05, 8.0, 1.0, log=True, step=0.02),)),
    NodeKind("gamma", "Gamma", (ParamSpec("exponent", "Exponent", 0.2, 5.0, 1.0, step=0.01),)),
    NodeKind("contrast", "Contrast", (ParamSpec("amount", "Amount", 0.0, 3.0, 1.0, step=0.01),)),
    NodeKind("saturation", "Saturation", (ParamSpec("amount", "Amount", 0.0, 3.0, 1.0, step=0.01),)),
    NodeKind("blur", "Blur", (ParamSpec("radius", "Radius", 0.0, 25.0, 0.0, step=0.25, suffix=" px"),)),
)
NODE_KINDS: dict[str, NodeKind] = {
    "input": NodeKind("input", "Input", removable=False),
    "viewer": NodeKind("viewer", "Output", removable=False),
    **{kind.key: kind for kind in GRADING_KINDS},
}


def default_params(kind: str) -> dict[str, float]:
    """The parameters of a fresh node of `kind` (an empty dict for input / viewer)."""
    return {spec.name: spec.default for spec in NODE_KINDS[kind].params}


# --- processors -----------------------------------------------------------------------------------------------
def process(kind: str, pixels: np.ndarray, params: dict[str, float]) -> np.ndarray:
    """Apply node `kind` to a `(H, W, 4)` linear straight-alpha image."""
    processor = _PROCESSORS.get(kind)
    if processor is None:
        return pixels
    return processor(pixels, params)


def _exposure(pixels: np.ndarray, params: dict[str, float]) -> np.ndarray:
    out = pixels.copy()
    out[..., :3] *= float(params.get("gain", 1.0))
    return out


def _gamma(pixels: np.ndarray, params: dict[str, float]) -> np.ndarray:
    exponent = max(1e-6, float(params.get("exponent", 1.0)))
    out = pixels.copy()
    out[..., :3] = np.power(np.clip(out[..., :3], 0.0, None), 1.0 / exponent)
    return out


def _contrast(pixels: np.ndarray, params: dict[str, float]) -> np.ndarray:
    amount = float(params.get("amount", 1.0))
    out = pixels.copy()
    out[..., :3] = 0.5 + (out[..., :3] - 0.5) * amount
    return out


def _saturation(pixels: np.ndarray, params: dict[str, float]) -> np.ndarray:
    amount = float(params.get("amount", 1.0))
    out = pixels.copy()
    lum = np.sum(out[..., :3] * REC709, axis=-1, keepdims=True)
    out[..., :3] = lum + (out[..., :3] - lum) * amount
    return out


def _blur(pixels: np.ndarray, params: dict[str, float]) -> np.ndarray:
    radius = float(params.get("radius", 0.0))
    if radius <= 0.0:
        return pixels
    sigma = max(1e-4, radius / 3.0)              # 3σ ≈ the requested radius
    alpha = pixels[..., 3]
    premultiplied = pixels[..., :3] * alpha[..., None]
    blurred_rgb = ndimage.gaussian_filter(premultiplied, sigma=(sigma, sigma, 0.0), mode="nearest")
    blurred_alpha = ndimage.gaussian_filter(alpha, sigma=sigma, mode="nearest")
    out = pixels.copy()
    out[..., 3] = blurred_alpha
    safe = blurred_alpha[..., None]
    out[..., :3] = np.where(safe > 1e-8, blurred_rgb / np.where(safe > 1e-8, safe, 1.0), 0.0)
    return out


_PROCESSORS: dict[str, Callable[[np.ndarray, dict[str, float]], np.ndarray]] = {
    "exposure": _exposure,
    "gamma": _gamma,
    "contrast": _contrast,
    "saturation": _saturation,
    "blur": _blur,
}


__all__ = ["NODE_KINDS", "GRADING_KINDS", "NodeKind", "ParamSpec", "default_params", "process", "REC709"]
