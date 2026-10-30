"""Bui et al. (ICDAR 2017) style selector, re-implemented.

A small CNN looks at an image and picks one preprocessing method from a fixed
list. Here the list is "none" plus every toolbox tool at level 2, and the
decision is made per photo (same unit as the agent): the CNN scores each line
and the photo takes the class with the highest mean probability.

Training labels come from validation photos only: for each photo, the plan
with the lowest CER among the candidates (ties -> earlier in the list).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import torch
from torch import nn

from ..tools import filters
from .base import PlanBaseline

CANDIDATES: tuple[str, ...] = ("none",) + tuple(f"{t}:2" for t in filters.TOOLS)
INPUT_H, INPUT_W = 32, 384


def best_plan_labels(photos: dict[str, dict[str, dict]]) -> dict[str, str]:
    """photo -> candidate with the lowest CER (records from calibrate.collect_records)."""
    labels = {}
    for photo, states in photos.items():
        avail = [p for p in CANDIDATES if p in states]
        if avail:
            labels[photo] = min(avail, key=lambda p: (_cer(states[p]), CANDIDATES.index(p)))
    return labels


def _cer(r: dict) -> float:
    return r["char_errors"] / r["n_chars"] if r["n_chars"] else 0.0


def to_tensor(images: list[np.ndarray]) -> torch.Tensor:
    arr = [cv2.resize(filters.to_gray(im), (INPUT_W, INPUT_H), interpolation=cv2.INTER_AREA) for im in images]
    x = torch.from_numpy(np.stack(arr)).float().div(255.0).unsqueeze(1)
    return (x - 0.5) / 0.5


class SelectorCNN(nn.Module):
    def __init__(self, n_classes: int = len(CANDIDATES)):
        super().__init__()

        def block(i, o):
            return nn.Sequential(nn.Conv2d(i, o, 3, padding=1), nn.BatchNorm2d(o), nn.ReLU(), nn.MaxPool2d(2))

        self.features = nn.Sequential(block(1, 32), block(32, 64), block(64, 128), block(128, 128))
        self.head = nn.Sequential(nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Dropout(0.3), nn.Linear(128, n_classes))

    def forward(self, x):
        return self.head(self.features(x))


def train(images_by_photo: dict[str, list[np.ndarray]], labels: dict[str, str],
          epochs: int = 15, seed: int = 0, device: str | None = None) -> tuple[SelectorCNN, dict]:
    torch.manual_seed(seed)
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    xs, ys = [], []
    for photo, label in labels.items():
        ims = images_by_photo.get(photo, [])
        xs.append(to_tensor(ims))
        ys += [CANDIDATES.index(label)] * len(ims)
    x, y = torch.cat(xs), torch.tensor(ys)
    counts = torch.bincount(y, minlength=len(CANDIDATES)).float()
    weight = torch.where(counts > 0, counts.sum() / (counts * (counts > 0).sum()), torch.zeros_like(counts))

    model = SelectorCNN().to(device)
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    loss_fn = nn.CrossEntropyLoss(weight=weight.to(device))
    gen = torch.Generator().manual_seed(seed)
    model.train()
    losses = []
    for _ in range(epochs):
        perm = torch.randperm(len(y), generator=gen)
        total = 0.0
        for i in range(0, len(y), 64):
            idx = perm[i : i + 64]
            opt.zero_grad()
            loss = loss_fn(model(x[idx].to(device)), y[idx].to(device))
            loss.backward()
            opt.step()
            total += loss.item() * len(idx)
        losses.append(total / len(y))
    model.eval()
    info = {"n_photos": len(labels), "n_lines": len(y), "epochs": epochs, "seed": seed,
            "label_counts": dict(Counter(labels.values())), "train_loss": losses}
    return model.cpu(), info


class BuiSelector:
    name = "bui"

    def __init__(self, model: SelectorCNN, meta: dict | None = None, device: str | None = None):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model = model.to(self.device).eval()
        self.meta = meta or {}
        self.last_choice: str | None = None

    @torch.no_grad()
    def choose(self, images: list[np.ndarray]) -> str:
        probs = torch.softmax(self.model(to_tensor(images).to(self.device)), dim=1).mean(0)
        return CANDIDATES[int(probs.argmax())]

    def process(self, photo_id, images):
        self.last_choice = self.choose(images)
        plan = [] if self.last_choice == "none" else filters.parse_plan(self.last_choice)
        return PlanBaseline("bui", plan).process(photo_id, images)

    def describe(self):
        return {"method": self.name, "candidates": list(CANDIDATES), **self.meta}

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        torch.save(self.model.state_dict(), path)

    @classmethod
    def load(cls, path: str | Path, meta: dict | None = None) -> "BuiSelector":
        model = SelectorCNN()
        model.load_state_dict(torch.load(path, map_location="cpu"))
        return cls(model, meta)
