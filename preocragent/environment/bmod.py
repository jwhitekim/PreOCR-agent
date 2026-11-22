"""Loader for the B-MOD line dataset (b-mod_lines.zip from Zenodo 15310981).

Layout after `python -m preocragent prepare` (same as inside the zip):
    <root>/{train,valid,test}.{easy,medium,hard}   "filename transcription" per line
    <root>/lines/<photo_hash>.jpg_rec_l<NNNN>.jpg  48 px high rectified line crops

Test lists carry filenames only; their transcriptions are held by the
official evaluation server, so `valid` is the labelled split used for testing.
"""

from __future__ import annotations

import random
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

SPLITS = ("train", "valid", "test")
DIFFICULTIES = ("easy", "medium", "hard")


@dataclass(frozen=True)
class Line:
    line_id: str  # image filename, also the key used in prediction files
    difficulty: str
    text: str | None  # None for the unlabelled test split

    @property
    def photo_id(self) -> str:
        return self.line_id.split(".jpg_rec_")[0]


def parse_list(raw: str, difficulty: str) -> list[Line]:
    lines = []
    for row in raw.splitlines():
        if not row.strip():
            continue
        name, sep, text = row.partition(" ")
        lines.append(Line(name, difficulty, text if sep else None))
    return lines


def load_split(
    root: str | Path, split: str, difficulties: tuple[str, ...] = DIFFICULTIES
) -> list[Line]:
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}")
    root = Path(root)
    out: list[Line] = []
    for d in difficulties:
        out.extend(parse_list((root / f"{split}.{d}").read_text("utf-8"), d))
    return out


def image_path(root: str | Path, line: Line) -> Path:
    return Path(root) / "lines" / line.line_id


def group_by_photo(lines: list[Line]) -> dict[str, list[Line]]:
    """Lines cropped from the same photograph share its degradations."""
    groups: dict[str, list[Line]] = defaultdict(list)
    for line in lines:
        groups[line.photo_id].append(line)
    return dict(groups)


def select_photos(lines: list[Line], max_photos: int | None, seed: int = 0) -> list[Line]:
    """Subsample whole photographs (seeded) so per-photo decisions stay comparable."""
    if not max_photos:
        return lines
    groups = group_by_photo(lines)
    photos = sorted(groups)
    random.Random(seed).shuffle(photos)
    return [l for p in sorted(photos[:max_photos]) for l in groups[p]]


def prepare(
    zip_path: str | Path,
    root: str | Path,
    splits: tuple[str, ...],
    max_photos: int | None = None,
    seed: int = 0,
) -> int:
    """Extract all list files and the line images of `splits` from the zip.

    With `max_photos`, only the photos `select_photos` would pick from each
    split are extracted, e.g. a train subset used for validation.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        wanted: set[str] = set()
        for s in SPLITS:
            for d in DIFFICULTIES:
                zf.extract(f"{s}.{d}", root)
        for s in splits:
            chosen = select_photos(load_split(root, s), max_photos, seed)
            wanted.update("lines/" + l.line_id for l in chosen)
        n = 0
        for name in wanted:
            if not (root / name).exists():
                zf.extract(name, root)
                n += 1
    return n
