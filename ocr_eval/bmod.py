"""Loader for the B-MOD line dataset (b-mod_lines.zip from Zenodo 15310981).

Layout after `prepare` (same as inside the zip):
    <root>/{train,valid,test}.{easy,medium,hard}   "filename transcription" per line
    <root>/lines/<photo_hash>.jpg_rec_l<NNNN>.jpg  48 px high rectified line crops

Test lists carry filenames only; their transcriptions are held by the
official evaluation server, so `valid` is the labelled split used for testing.
"""

from __future__ import annotations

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


def prepare(zip_path: str | Path, root: str | Path, splits: tuple[str, ...]) -> int:
    """Extract all list files and the line images of `splits` from the zip."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        wanted: set[str] = set()
        for s in SPLITS:
            for d in DIFFICULTIES:
                zf.extract(f"{s}.{d}", root)
                if s in splits:
                    raw = (root / f"{s}.{d}").read_text("utf-8")
                    wanted.update("lines/" + l.line_id for l in parse_list(raw, d))
        n = 0
        for name in wanted:
            if not (root / name).exists():
                zf.extract(name, root)
                n += 1
    return n


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Extract B-MOD lists and line images")
    ap.add_argument("--zip", default="data/b-mod/b-mod_lines.zip")
    ap.add_argument("--root", default="data/b-mod")
    ap.add_argument("--splits", nargs="+", default=["valid"], choices=SPLITS)
    a = ap.parse_args()
    print(f"extracted {prepare(a.zip, a.root, tuple(a.splits))} images")
