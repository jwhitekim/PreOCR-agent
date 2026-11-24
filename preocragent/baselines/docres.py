"""DocRes (Zhang et al., CVPR 2024) with the public code and weights.

Code: github.com/ZZZHANG-jx/DocRes (MIT), cloned to .tools/DocRes.
Weights: checkpoints/docres.pkl from the authors' Hugging Face Space
(qubvel-hf/documents-restoration). Only tasks inside the project scope are
offered: deshadowing, appearance and deblurring. Dewarping / end2end need the
MBD boundary model and are excluded with other geometric correction (C2).

The prompt construction and inference below follow DocRes inference.py but
take arrays instead of paths, so the MBD module is never imported. DocRes is
trained on pages, so the lines of one photo are stacked into a page-like
image (gaps filled with each line's border colour), restored once, and cut
back into lines.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import torch

DOCRES_DIR = Path(__file__).resolve().parents[2] / ".tools/DocRes"
WEIGHTS = DOCRES_DIR / "checkpoints/docres.pkl"
TASKS = ("deshadowing", "appearance", "deblurring")
MAX_SIZE = 1600
GAP = 8


def _import_docres():
    """Import only the model definition from the DocRes checkout.

    DocRes utils.py uses `np.bool` at import time, which NumPy >= 1.24 removed,
    so its two small helpers are re-implemented below instead of imported.
    """
    if not WEIGHTS.exists():
        raise FileNotFoundError(f"{WEIGHTS} missing; see docs/design.md 5 for the download source")
    if str(DOCRES_DIR) not in sys.path:
        sys.path.insert(0, str(DOCRES_DIR))
    from models import restormer_arch  # type: ignore

    return restormer_arch, convert_state_dict, stride_integral


@lru_cache(maxsize=1)
def provenance() -> dict:
    """Code commit of the .tools/DocRes checkout and the weights file used."""
    try:
        commit = subprocess.run(["git", "-C", str(DOCRES_DIR), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    info = {"code": "github.com/ZZZHANG-jx/DocRes", "code_commit": commit,
            "weights": str(WEIGHTS.relative_to(DOCRES_DIR.parent.parent)),
            "weights_source": "huggingface.co/spaces/qubvel-hf/documents-restoration checkpoints/docres.pkl"}
    if WEIGHTS.exists():
        h = hashlib.sha256()
        with open(WEIGHTS, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        info.update(weights_bytes=WEIGHTS.stat().st_size, weights_sha256=h.hexdigest())
    return info


def convert_state_dict(state_dict: dict) -> dict:
    """DocRes utils.convert_state_dict: drop the DataParallel `module.` prefix."""
    return {k[7:]: v for k, v in state_dict.items()}


def stride_integral(img: np.ndarray, stride: int = 32) -> tuple[np.ndarray, int, int]:
    """DocRes crop_merge_image.stride_integral: replicate-pad top/left to a stride multiple."""
    h, w = img.shape[:2]
    ph = (stride - h % stride) % stride
    pw = (stride - w % stride) % stride
    if ph:
        img = cv2.copyMakeBorder(img, ph, 0, 0, 0, borderType=cv2.BORDER_REPLICATE)
    if pw:
        img = cv2.copyMakeBorder(img, 0, 0, pw, 0, borderType=cv2.BORDER_REPLICATE)
    return img, ph, pw


def _background(img: np.ndarray, normalise: bool) -> np.ndarray:
    """deshadow_prompt (normalise=False) / appearance_prompt (normalise=True)."""
    h, w = img.shape[:2]
    big = cv2.resize(img, (1024, 1024))
    out = []
    for plane in cv2.split(big):
        bg = cv2.medianBlur(cv2.dilate(plane, np.ones((7, 7), np.uint8)), 21)
        if normalise:
            diff = 255 - cv2.absdiff(plane, bg)
            out.append(cv2.normalize(diff, None, alpha=0, beta=255, norm_type=cv2.NORM_MINMAX, dtype=cv2.CV_8UC1))
        else:
            out.append(bg)
    return cv2.resize(cv2.merge(out), (w, h))


def _high_frequency(img: np.ndarray) -> np.ndarray:
    x = cv2.convertScaleAbs(cv2.Sobel(img, cv2.CV_16S, 1, 0))
    y = cv2.convertScaleAbs(cv2.Sobel(img, cv2.CV_16S, 0, 1))
    hf = cv2.cvtColor(cv2.addWeighted(x, 0.5, y, 0.5, 0), cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(hf, cv2.COLOR_GRAY2BGR)


def _border_colour(im: np.ndarray) -> np.ndarray:
    edge = np.concatenate([im[0], im[-1], im[:, 0], im[:, -1]])
    return np.median(edge, axis=0).astype(np.uint8)


class DocResBaseline:
    name = "docres"

    def __init__(self, task: str = "appearance", device: str | None = None, meta: dict | None = None):
        if task not in TASKS:
            raise ValueError(f"task must be one of {TASKS}")
        restormer_arch, convert_state_dict, self._stride_integral = _import_docres()
        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        model = restormer_arch.Restormer(
            inp_channels=6, out_channels=3, dim=48, num_blocks=[2, 3, 3, 4], num_refinement_blocks=4,
            heads=[1, 2, 4, 8], ffn_expansion_factor=2.66, bias=False, LayerNorm_type="WithBias",
            dual_pixel_task=True,
        )
        # weights_only: refuse arbitrary pickled objects from the downloaded checkpoint
        state = torch.load(WEIGHTS, map_location="cpu", weights_only=True)["model_state"]
        model.load_state_dict(convert_state_dict(state))
        self.model = model.eval().to(self.device)
        if self.device.type == "cuda":
            self.model = self.model.half()
        self.task = task
        self.meta = meta or {}

    @torch.no_grad()
    def _predict(self, in_im: np.ndarray) -> np.ndarray:
        t = torch.from_numpy((in_im / 255.0).transpose(2, 0, 1)).unsqueeze(0).to(self.device)
        t = t.half() if self.device.type == "cuda" else t.float()
        pred = torch.clamp(self.model(t), 0, 1)[0].permute(1, 2, 0).float().cpu().numpy()
        return (pred * 255).astype(np.uint8)

    def restore(self, img: np.ndarray) -> np.ndarray:
        """Restore one BGR page image with the configured task."""
        h, w = img.shape[:2]
        if self.task == "deblurring":
            im, ph, pw = self._stride_integral(img, 8)
            pred = self._predict(np.concatenate((im, _high_frequency(im)), -1))
            return pred[ph:, pw:]
        prompt = _background(img, normalise=self.task == "appearance")
        in_im = np.concatenate((img, prompt), -1)
        if max(w, h) < MAX_SIZE:
            in_im, ph, pw = self._stride_integral(in_im, 8)
            return self._predict(in_im)[ph:, pw:]
        pred = self._predict(cv2.resize(in_im, (MAX_SIZE, MAX_SIZE)))
        pred[pred == 0] = 1
        shadow = cv2.resize(cv2.resize(img, (MAX_SIZE, MAX_SIZE)).astype(float) / pred.astype(float), (w, h))
        shadow[shadow == 0] = 1e-5
        return np.clip(img.astype(float) / shadow, 0, 255).astype(np.uint8)

    def process(self, photo_id, images):
        bgr = [im if im.ndim == 3 else cv2.cvtColor(im, cv2.COLOR_GRAY2BGR) for im in images]
        width = max(im.shape[1] for im in bgr)
        rows, spans, y = [], [], 0
        for im in bgr:
            # Fill gaps with the line's own border colour: white fill makes the
            # background prompt treat the paper as dark and darkens the output.
            fill = _border_colour(im)
            pad = np.empty((im.shape[0], width, 3), np.uint8)
            pad[:] = fill
            pad[:, : im.shape[1]] = im
            gap = np.empty((GAP, width, 3), np.uint8)
            gap[:] = fill
            rows += [pad, gap]
            spans.append((y, y + im.shape[0], im.shape[1]))
            y += im.shape[0] + GAP
        page = self.restore(np.vstack(rows))
        return [page[a:b, :w] for a, b, w in spans]

    def describe(self):
        return {"method": self.name, "task": self.task, **provenance(),
                "precision": "fp16" if self.device.type == "cuda" else "fp32",
                "input": f"lines stacked vertically, gap {GAP}px, border-colour fill", **self.meta}
