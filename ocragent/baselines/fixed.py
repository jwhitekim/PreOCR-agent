"""Fixed pipeline baseline (Tesseract "Improving the quality of the output").

Order is fixed: resize -> binarise -> denoise -> dilate/erode -> deskew.
Only the variant and level per stage are chosen, by corpus CER on a
validation split, using coordinate descent over the stages.
"""

from __future__ import annotations

from typing import Callable

from ..tools import filters
from .base import PlanBaseline

STAGES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("resize", ("resize:1", "resize:2", "resize:3")),
    ("binarize", ("otsu:1", "otsu:2", "otsu:3", "adaptive:1", "adaptive:2", "adaptive:3")),
    ("denoise", ("median:1", "median:2", "median:3")),
    ("morphology", ("morph_open:1", "morph_open:2", "morph_open:3",
                    "morph_close:1", "morph_close:2", "morph_close:3")),
    ("deskew", ("deskew:1", "deskew:2", "deskew:3")),
)
DEFAULT = ("resize:2", "otsu:2", "median:1", "morph_open:1", "deskew:1")


def to_plan(choice: tuple[str, ...]) -> list[filters.Step]:
    return filters.parse_plan(",".join(choice))


def fit(cer_of: Callable[[list[filters.Step]], float], passes: int = 2,
        start: tuple[str, ...] = DEFAULT) -> tuple[tuple[str, ...], list[dict]]:
    """Coordinate descent: per stage keep the option with the lowest CER.

    `cer_of(plan)` must evaluate on validation data only. Results are cached
    per plan; stops early when a full pass changes nothing.
    """
    cache: dict[str, float] = {}
    history: list[dict] = []

    def cer(choice: tuple[str, ...]) -> float:
        key = ",".join(choice)
        if key not in cache:
            cache[key] = cer_of(to_plan(choice))
            history.append({"plan": key, "cer": cache[key]})
        return cache[key]

    current = tuple(start)
    for _ in range(passes):
        changed = False
        for i, (_, options) in enumerate(STAGES):
            best = min(options, key=lambda o: (cer(current[:i] + (o,) + current[i + 1:]), options.index(o)))
            if best != current[i]:
                current = current[:i] + (best,) + current[i + 1:]
                changed = True
        if not changed:
            break
    cer(current)
    return current, history


def from_config(doc: dict) -> PlanBaseline:
    plan = filters.parse_plan(doc["plan"])
    return PlanBaseline("fixed", plan, {"fit": doc.get("fit", {})})
