"""Line montage attached once to the task's first message (design 9, 줄 ID와 몽타주).

Up to `max_lines` lines are picked evenly from the photo's lines (sorted by
line ID): indices round(linspace(0, n-1, k)) without duplicates. The picked
lines are stacked top to bottom with an 8 px white gap; nothing else is drawn.
Preprocessing, OCR, scoring, submission and grading always use every line.
"""

from __future__ import annotations

import cv2
import numpy as np

GAP_PX = 8


def montage_indices(n: int, max_lines: int) -> list[int]:
    """Evenly spread line indices: round(linspace(0, n-1, k)), deduplicated."""
    k = min(n, max_lines)
    if k <= 0:
        return []
    picked = np.round(np.linspace(0, n - 1, k)).astype(int).tolist()
    return sorted(dict.fromkeys(picked))


def make_montage(images: list[np.ndarray], max_lines: int) -> tuple[bytes, list[int]]:
    """Stack the selected line images into one PNG.

    `images` are the photo's lines in line-ID order (grayscale or BGR uint8).
    Returns the PNG bytes and the selected indices into `images`.
    """
    idx = montage_indices(len(images), max_lines)
    if not idx:
        raise ValueError("make_montage needs at least one image")
    picked = [images[i] for i in idx]
    color = any(im.ndim == 3 for im in picked)
    rows = []
    for im in picked:
        if im.dtype != np.uint8:
            im = np.clip(im, 0, 255).astype(np.uint8)
        if color and im.ndim == 2:
            im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
        elif color and im.shape[2] == 4:
            im = cv2.cvtColor(im, cv2.COLOR_BGRA2BGR)
        rows.append(im)
    width = max(r.shape[1] for r in rows)
    shape_tail = (3,) if color else ()
    parts = []
    for i, r in enumerate(rows):
        if i:
            parts.append(np.full((GAP_PX, width, *shape_tail), 255, np.uint8))
        pad = np.full((r.shape[0], width, *shape_tail), 255, np.uint8)
        pad[:, : r.shape[1]] = r
        parts.append(pad)
    ok, buf = cv2.imencode(".png", np.vstack(parts))
    if not ok:
        raise RuntimeError("PNG encoding failed")
    return buf.tobytes(), idx
