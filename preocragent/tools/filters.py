"""Classical spatial filter toolbox for OCR preprocessing.

Every tool takes and returns a uint8 grayscale image (text dark on light).
Each tool exposes exactly three parameter levels (1 = mild, 2 = medium,
3 = strong); a plan is an ordered list of (tool, level) steps. Plans written
by the agent are limited to MAX_AGENT_STEPS; fixed baselines pass
max_steps=None. Dewarping and other non-rigid geometric corrections are out
of scope; deskew (a global rotation) is included as in the proposal.

Level values are first choices sized for 48 px B-MOD line crops and may be
re-tuned on a validation split, never on the test split.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable

import cv2
import numpy as np

MAX_AGENT_STEPS = 3
LEVELS = (1, 2, 3)


class PlanError(ValueError):
    """A plan uses an unknown tool or level, or is longer than allowed."""


def to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if image.dtype != np.uint8:
        image = np.clip(image, 0, 255).astype(np.uint8)
    return image


def _odd(n: float) -> int:
    n = max(1, int(round(n)))
    return n if n % 2 else n + 1


# --- tools ---------------------------------------------------------------

def resize(img, scale):
    interp = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
    return cv2.resize(img, None, fx=scale, fy=scale, interpolation=interp)


def gaussian(img, ksize):
    return cv2.GaussianBlur(img, (ksize, ksize), 0)


def median(img, ksize):
    return cv2.medianBlur(img, ksize)


def bilateral(img, d, sigma):
    return cv2.bilateralFilter(img, d, sigma, sigma)


def unsharp(img, sigma, amount):
    blur = cv2.GaussianBlur(img, (0, 0), sigma)
    return cv2.addWeighted(img, 1 + amount, blur, -amount, 0)


def laplacian(img, strength):
    lap = cv2.Laplacian(img.astype(np.float32), cv2.CV_32F, ksize=3)
    return np.clip(img.astype(np.float32) - strength * lap, 0, 255).astype(np.uint8)


def clahe(img, clip, tile):
    return cv2.createCLAHE(clipLimit=clip, tileGridSize=(tile, tile)).apply(img)


def otsu(img, offset):
    """Otsu threshold scaled by `offset` (<1 keeps fewer pixels as text)."""
    t, _ = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    _, out = cv2.threshold(img, min(255.0, t * offset), 255, cv2.THRESH_BINARY)
    return out


def adaptive(img, block, c):
    return cv2.adaptiveThreshold(
        img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, c
    )


def morph_open(img, ksize):
    """Grayscale opening: removes bright specks, thickens dark strokes."""
    return cv2.morphologyEx(img, cv2.MORPH_OPEN, np.ones((ksize, ksize), np.uint8))


def morph_close(img, ksize):
    """Grayscale closing: removes dark specks, thins dark strokes."""
    return cv2.morphologyEx(img, cv2.MORPH_CLOSE, np.ones((ksize, ksize), np.uint8))


def bg_normalize(img, ksize):
    """Shadow removal: divide by a background estimated with large filters."""
    bg = cv2.dilate(img, np.ones((7, 7), np.uint8))
    bg = cv2.medianBlur(bg, _odd(ksize))
    return cv2.divide(img, np.maximum(bg, 1), scale=255)


def _skew_score(binary: np.ndarray, angle: float) -> float:
    h, w = binary.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    rot = cv2.warpAffine(binary, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
    return float(np.var(rot.sum(axis=1)))


def estimate_skew(img: np.ndarray, max_angle: float, step: float = 0.5) -> float:
    """Angle (degrees) maximising horizontal projection-profile variance."""
    _, ink = cv2.threshold(img, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    angles = np.arange(-max_angle, max_angle + 1e-9, step)
    return float(max(angles, key=lambda a: _skew_score(ink, a)))


def deskew(img, max_angle):
    angle = estimate_skew(img, max_angle)
    if angle == 0:
        return img
    h, w = img.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


# --- catalog -------------------------------------------------------------

@dataclass(frozen=True)
class Tool:
    name: str
    category: str
    description: str
    fn: Callable[..., np.ndarray]
    levels: tuple[dict[str, Any], dict[str, Any], dict[str, Any]]

    def params(self, level: int) -> dict[str, Any]:
        if level not in LEVELS:
            raise PlanError(f"{self.name}: level must be one of {LEVELS}, got {level!r}")
        return dict(self.levels[level - 1])


TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("resize", "scale", "Upscale (cubic)", resize,
         ({"scale": 1.5}, {"scale": 2.0}, {"scale": 3.0})),
    Tool("gaussian", "denoise", "Gaussian blur", gaussian,
         ({"ksize": 3}, {"ksize": 5}, {"ksize": 7})),
    Tool("median", "denoise", "Median filter (salt-and-pepper noise)", median,
         ({"ksize": 3}, {"ksize": 5}, {"ksize": 7})),
    Tool("bilateral", "denoise", "Edge-preserving bilateral filter", bilateral,
         ({"d": 5, "sigma": 50}, {"d": 9, "sigma": 75}, {"d": 13, "sigma": 100})),
    Tool("unsharp", "sharpen", "Unsharp masking", unsharp,
         ({"sigma": 1.0, "amount": 0.5}, {"sigma": 1.0, "amount": 1.0}, {"sigma": 2.0, "amount": 1.5})),
    Tool("laplacian", "sharpen", "Laplacian sharpening", laplacian,
         ({"strength": 0.3}, {"strength": 0.6}, {"strength": 1.0})),
    Tool("clahe", "contrast", "Contrast-limited adaptive histogram equalisation", clahe,
         ({"clip": 1.0, "tile": 8}, {"clip": 2.0, "tile": 8}, {"clip": 4.0, "tile": 8})),
    Tool("otsu", "binarize", "Global Otsu binarisation with threshold offset", otsu,
         ({"offset": 0.9}, {"offset": 1.0}, {"offset": 1.1})),
    Tool("adaptive", "binarize", "Adaptive Gaussian binarisation", adaptive,
         ({"block": 41, "c": 10}, {"block": 21, "c": 10}, {"block": 11, "c": 5})),
    Tool("morph_open", "morphology", "Grayscale opening (thickens dark text)", morph_open,
         ({"ksize": 2}, {"ksize": 3}, {"ksize": 4})),
    Tool("morph_close", "morphology", "Grayscale closing (removes dark specks)", morph_close,
         ({"ksize": 2}, {"ksize": 3}, {"ksize": 4})),
    Tool("bg_normalize", "illumination", "Shadow removal by background division", bg_normalize,
         ({"ksize": 21}, {"ksize": 41}, {"ksize": 81})),
    Tool("deskew", "geometry", "Global rotation by projection profile (no dewarping)", deskew,
         ({"max_angle": 2.0}, {"max_angle": 5.0}, {"max_angle": 10.0})),
]}


def catalog() -> list[dict[str, Any]]:
    """Tool list with concrete level values, e.g. for the agent prompt."""
    return [
        {"tool": t.name, "category": t.category, "description": t.description,
         "levels": {lv: t.params(lv) for lv in LEVELS}}
        for t in TOOLS.values()
    ]


# --- plans ---------------------------------------------------------------

@dataclass(frozen=True)
class Step:
    tool: str
    level: int


@dataclass(frozen=True)
class AppliedStep:
    tool: str
    level: int
    params: dict[str, Any]


def validate_plan(plan: Iterable[Step], max_steps: int | None = MAX_AGENT_STEPS) -> list[Step]:
    plan = list(plan)
    if max_steps is not None and len(plan) > max_steps:
        raise PlanError(f"plan has {len(plan)} steps, at most {max_steps} allowed")
    for s in plan:
        if s.tool not in TOOLS:
            raise PlanError(f"unknown tool {s.tool!r}")
        TOOLS[s.tool].params(s.level)
    return plan


def apply_plan(
    image: np.ndarray, plan: Iterable[Step], max_steps: int | None = MAX_AGENT_STEPS
) -> tuple[np.ndarray, list[AppliedStep]]:
    """Validate the whole plan first, then apply steps in order."""
    plan = validate_plan(plan, max_steps)
    out = to_gray(image)
    history: list[AppliedStep] = []
    for s in plan:
        params = TOOLS[s.tool].params(s.level)
        out = to_gray(TOOLS[s.tool].fn(out, **params))
        history.append(AppliedStep(s.tool, s.level, params))
    return out, history


def parse_plan(spec: str | list) -> list[Step]:
    """Parse "resize:2,median:1" or [{"tool": "resize", "level": 2}, ...]."""
    if isinstance(spec, str):
        items = []
        for part in filter(None, (p.strip() for p in spec.split(","))):
            name, _, level = part.partition(":")
            items.append({"tool": name.strip(), "level": level.strip() or "2"})
    else:
        items = spec
    try:
        return [Step(str(it["tool"]), int(it["level"])) for it in items]
    except (KeyError, TypeError, ValueError) as e:
        raise PlanError(f"malformed plan {spec!r}: {e}") from None


def format_plan(plan: Iterable[Step]) -> str:
    return ",".join(f"{s.tool}:{s.level}" for s in plan) or "none"


# --- free parameters (OCR-ACI `discrete_levels: false`) --------------------

def param_ranges(name: str) -> dict[str, dict[str, Any]]:
    """Allowed range of each parameter: the span of its level 1-3 values.

    Integer-valued parameters stay integers, and parameters that are odd at
    every level (kernel and block sizes) must stay odd.
    """
    if name not in TOOLS:
        raise PlanError(f"unknown tool {name!r}")
    out: dict[str, dict[str, Any]] = {}
    for key in TOOLS[name].levels[0]:
        values = [lv[key] for lv in TOOLS[name].levels]
        is_int = all(isinstance(v, int) and not isinstance(v, bool) for v in values)
        out[key] = {"min": min(values), "max": max(values), "integer": is_int,
                    "odd": is_int and all(v % 2 == 1 for v in values)}
    return out


def check_params(name: str, params: dict[str, Any]) -> dict[str, Any]:
    """Validate free parameters; missing keys take the level-2 value."""
    ranges = param_ranges(name)
    if not isinstance(params, dict):
        raise PlanError(f"{name}: params must be an object, got {params!r}")
    unknown = set(params) - set(ranges)
    if unknown:
        raise PlanError(f"{name}: unknown parameter(s) {sorted(unknown)}; allowed {sorted(ranges)}")
    out = TOOLS[name].params(2)
    for key, value in params.items():
        r = ranges[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PlanError(f"{name}.{key}: must be a number, got {value!r}")
        if r["integer"]:
            if float(value) != int(value):
                raise PlanError(f"{name}.{key}: must be an integer, got {value!r}")
            value = int(value)
            if r["odd"] and value % 2 == 0:
                raise PlanError(f"{name}.{key}: must be odd, got {value!r}")
        else:
            value = float(value)
        if not r["min"] <= value <= r["max"]:
            raise PlanError(f"{name}.{key}: {value!r} outside [{r['min']}, {r['max']}]")
        out[key] = value
    return out


def apply_steps(image: np.ndarray, steps: Iterable[AppliedStep]) -> np.ndarray:
    """Apply already-resolved steps (tool + concrete params) in order."""
    out = to_gray(image)
    for s in steps:
        out = to_gray(TOOLS[s.tool].fn(out, **s.params))
    return out
