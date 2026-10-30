"""Common interface for the comparison methods.

A baseline turns the line images of one photo into preprocessed images; the
runner then applies the same fixed OCR engine to every method's output, so
methods differ only in preprocessing (contract C3). Baselines never receive
transcriptions. The Oracle is the one exception and lives in oracle.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

import numpy as np
import yaml

from ..tools import filters


class Baseline(Protocol):
    name: str

    def process(self, photo_id: str, images: list[np.ndarray]) -> list[np.ndarray]: ...

    def describe(self) -> dict[str, Any]: ...


class Unprocessed:
    """Images go to OCR exactly as loaded (same input as `run` without --plan)."""

    name = "none"

    def process(self, photo_id, images):
        return images

    def describe(self):
        return {"method": self.name}


class PlanBaseline:
    """Apply one fixed plan to every image, without the agent's step limit."""

    def __init__(self, name: str, plan: list[filters.Step], meta: dict | None = None):
        self.name = name
        self.plan = filters.validate_plan(plan, max_steps=None)
        self.meta = meta or {}

    def process(self, photo_id, images):
        if not self.plan:
            return images
        return [filters.apply_plan(im, self.plan, max_steps=None)[0] for im in images]

    def describe(self):
        return {"method": self.name, "plan": filters.format_plan(self.plan), **self.meta}


def save_yaml(path: str | Path, doc: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), "utf-8")


def load_yaml(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text("utf-8"))
