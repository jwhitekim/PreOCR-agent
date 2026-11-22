"""Choose the judgement-signal combination on a validation split.

For each validation photo we OCR every line under a fixed set of candidate
plans, pool the ground-truth-free signals per (photo, plan) and compute the
true CER of that state. A ScoreConfig is good if, within a photo, the state
with the higher score is also the state with the lower CER, because that is
the comparison the agent makes when it keeps or rolls back a step.

    python -m preocragent prepare --splits train --max-photos 40
    python -m preocragent calibrate --engine easyocr --max-photos 40
    python -m preocragent calibrate --engine easyocr --from-records trajectories/calibration/easyocr/records.jsonl

The test split (B-MOD valid) and the unlabelled test list are refused, so
the chosen configuration cannot be tuned on test data (contract C4).
"""

from __future__ import annotations

import argparse
import itertools
import json
from collections import defaultdict
from pathlib import Path

import cv2
from tqdm import tqdm

from ..agent import signals as sig
from ..environment import bmod
from ..environment.engines import make_engine
from ..tools import filters
from .metrics import score_line

# A spread of mild, strong and likely harmful plans so that the ranking task
# contains both improvements and regressions relative to "none".
DEFAULT_PLANS = (
    "", "resize:2", "median:1", "gaussian:1", "bilateral:2", "unsharp:2",
    "clahe:2", "otsu:2", "adaptive:2", "morph_open:1", "morph_close:1",
    "bg_normalize:2", "resize:2,otsu:2",
)
WEIGHTS = (0.0, 0.25, 0.5, 0.75, 1.0)
COVERAGE = (False, True)
MIN_GAINS = (0.0, 0.005, 0.01, 0.02)
HELD_OUT_SPLITS = {"valid", "test"}


# --- records -------------------------------------------------------------

def collect_records(root, split, engine_name, plans, max_photos, seed, out_dir: Path) -> list[dict]:
    lines = bmod.select_photos(bmod.load_split(root, split), max_photos, seed)
    lines = [l for l in lines if bmod.image_path(root, l).exists()]
    if not lines:
        raise SystemExit(f"no {split} images under {root}; run `python -m preocragent prepare --splits {split}`")
    engine = make_engine(engine_name)
    vocab = sig.load_dictionary()
    parsed = {p: filters.validate_plan(filters.parse_plan(p), max_steps=None) for p in plans}

    acc = defaultdict(lambda: {"signals": [], "char_errors": 0, "n_chars": 0, "n_lines": 0})
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "lines.jsonl", "w", encoding="utf-8") as fl:
        for line in tqdm(lines, desc=f"calibrate/{engine_name}"):
            img = cv2.imread(str(bmod.image_path(root, line)))
            for plan in parsed.values():
                res = engine(filters.apply_plan(img, plan, max_steps=None)[0] if plan else img)
                s = sig.line_signals(res, vocab)
                ls = score_line(res.text, line.text)
                a = acc[(line.photo_id, filters.format_plan(plan))]
                a["signals"].append(s)
                a["char_errors"] += ls.char_errors
                a["n_chars"] += ls.n_chars
                a["n_lines"] += 1
                fl.write(json.dumps({
                    "line_id": line.line_id, "photo_id": line.photo_id, "plan": filters.format_plan(plan),
                    "pred": res.text, "confidences": res.confidences, "signals": s.as_dict(),
                    "char_errors": ls.char_errors, "n_chars": ls.n_chars,
                }, ensure_ascii=False) + "\n")

    records = []
    for (photo, plan), a in sorted(acc.items()):
        records.append({
            "photo_id": photo, "plan": plan, "n_lines": a["n_lines"],
            "signals": sig.aggregate(a["signals"]).as_dict(),
            "char_errors": a["char_errors"], "n_chars": a["n_chars"],
        })
    with open(out_dir / "records.jsonl", "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    return records


def load_records(path) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text("utf-8").splitlines() if l.strip()]


def _signals(r: dict) -> sig.Signals:
    d = r["signals"]
    return sig.Signals(d["confidence"], d["n_chars"], d["n_tokens"], d["n_dict"])


def _cer(r: dict) -> float:
    return r["char_errors"] / r["n_chars"] if r["n_chars"] else 0.0


def by_photo(records: list[dict]) -> dict[str, dict[str, dict]]:
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in records:
        out[r["photo_id"]][r["plan"]] = r
    return dict(out)


# --- agreement measures (ground truth used here only) ---------------------

def pairwise_agreement(photos, cfg: sig.ScoreConfig, min_cer_gap: float = 0.005) -> tuple[float, int]:
    """Share of within-photo state pairs ordered the same way by score and CER.

    Pairs whose CER differs by less than `min_cer_gap` are ignored; score ties
    count as half agreement. Returns (agreement, number of pairs).
    """
    hits, n = 0.0, 0
    for states in photos.values():
        ref = _signals(states["none"]) if "none" in states else None
        for a, b in itertools.combinations(states.values(), 2):
            dc = _cer(b) - _cer(a)
            if abs(dc) < min_cer_gap:
                continue
            ds = sig.score(_signals(a), cfg, ref) - sig.score(_signals(b), cfg, ref)
            hits += 0.5 if ds == 0 else float(ds * dc > 0)
            n += 1
    return (hits / n if n else 0.0), n


def keep_decision_accuracy(photos, cfg: sig.ScoreConfig) -> float:
    """Balanced accuracy of `improved(plan, none)` against `CER(plan) < CER(none)`."""
    tp = fn = tn = fp = 0
    for states in photos.values():
        if "none" not in states:
            continue
        base = states["none"]
        ref = _signals(base)
        for plan, r in states.items():
            if plan == "none":
                continue
            truth = _cer(r) < _cer(base)
            pred = sig.improved(_signals(r), ref, cfg, ref)
            tp += truth and pred
            fn += truth and not pred
            tn += (not truth) and (not pred)
            fp += (not truth) and pred
    tpr = tp / (tp + fn) if tp + fn else 0.0
    tnr = tn / (tn + fp) if tn + fp else 0.0
    return (tpr + tnr) / 2


def selection_cer(photos, cfg: sig.ScoreConfig) -> dict[str, float]:
    """Corpus CER when each photo keeps its best-scoring plan (vs none / oracle)."""
    tot = {"none": [0, 0], "selected": [0, 0], "oracle": [0, 0]}
    for states in photos.values():
        ref = _signals(states["none"]) if "none" in states else None
        picks = {
            "none": states.get("none"),
            "selected": max(states.values(), key=lambda r: sig.score(_signals(r), cfg, ref)),
            "oracle": min(states.values(), key=_cer),
        }
        for k, r in picks.items():
            if r is not None:
                tot[k][0] += r["char_errors"]
                tot[k][1] += r["n_chars"]
    return {k: (e / c if c else 0.0) for k, (e, c) in tot.items()}


def calibrate(records: list[dict], dictionary: str = sig.DEFAULT_DICTIONARY) -> tuple[sig.ScoreConfig, dict]:
    """Pick (weight, coverage) by pairwise agreement, then min_gain by keep accuracy."""
    photos = by_photo(records)
    grid = []
    for w, cov in itertools.product(WEIGHTS, COVERAGE):
        cfg = sig.ScoreConfig(w, cov, 0.0, dictionary)
        agree, n_pairs = pairwise_agreement(photos, cfg)
        grid.append({"weight_confidence": w, "coverage": cov, "pairwise_agreement": agree,
                     "n_pairs": n_pairs, **{f"cer_{k}": v for k, v in selection_cer(photos, cfg).items()}})
    best = max(grid, key=lambda g: (g["pairwise_agreement"], g["coverage"], -abs(g["weight_confidence"] - 0.5)))
    gains = []
    for g in MIN_GAINS:
        cfg = sig.ScoreConfig(best["weight_confidence"], best["coverage"], g, dictionary)
        gains.append({"min_gain": g, "keep_balanced_accuracy": keep_decision_accuracy(photos, cfg)})
    best_gain = max(gains, key=lambda g: (g["keep_balanced_accuracy"], -g["min_gain"]))
    cfg = sig.ScoreConfig(best["weight_confidence"], best["coverage"], best_gain["min_gain"], dictionary)
    report = {
        "selection_rule": "max within-photo pairwise agreement (CER gap >= 0.005), "
                          "then min_gain by balanced keep-vs-none accuracy",
        "n_photos": len(photos), "plans": sorted({r["plan"] for r in records}),
        "grid": grid, "min_gain_grid": gains,
        "chosen": {**best, "min_gain": best_gain["min_gain"],
                   "keep_balanced_accuracy": best_gain["keep_balanced_accuracy"]},
    }
    return cfg, report


# --- CLI -----------------------------------------------------------------

def cmd_calibrate(a: argparse.Namespace) -> None:
    if a.split in HELD_OUT_SPLITS:
        raise SystemExit(f"split {a.split!r} is held out for testing; calibrate on train")
    out = Path(a.out or f"trajectories/calibration/{a.engine}")
    if a.from_records:
        records = load_records(a.from_records)
    else:
        records = collect_records(a.root, a.split, a.engine, a.plans, a.max_photos, a.seed, out)
    cfg, report = calibrate(records)
    report["source"] = {"engine": a.engine, "split": a.split, "max_photos": a.max_photos, "seed": a.seed,
                        "dictionary_md5": sig.dictionary_fingerprint(cfg.dictionary)}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=2), "utf-8")
    config_out = Path(a.config_out or f"config/judgment/{a.engine}.yaml")
    cfg.save(config_out, meta={k: report[k] for k in ("selection_rule", "n_photos", "chosen", "source")})

    print(f"{'w_conf':>7}{'cover':>7}{'agree':>8}{'pairs':>7}{'CER none':>10}{'CER sel':>9}{'CER orc':>9}")
    for g in report["grid"]:
        print(f"{g['weight_confidence']:>7.2f}{str(g['coverage']):>7}{g['pairwise_agreement']:>8.3f}"
              f"{g['n_pairs']:>7}{g['cer_none']:>10.2%}{g['cer_selected']:>9.2%}{g['cer_oracle']:>9.2%}")
    print("min_gain:", ", ".join(f"{g['min_gain']}→{g['keep_balanced_accuracy']:.3f}" for g in report["min_gain_grid"]))
    print(f"chosen: {cfg} -> {config_out}")


def add_parser(sub) -> None:
    c = sub.add_parser("calibrate", help="choose the judgement-signal combination on a validation split")
    c.add_argument("--root", default="data/b-mod")
    c.add_argument("--split", default="train", choices=bmod.SPLITS)
    c.add_argument("--engine", default="easyocr", choices=["easyocr", "tesseract"])
    c.add_argument("--plans", nargs="+", default=list(DEFAULT_PLANS),
                   help='candidate plans, "" = no preprocessing')
    c.add_argument("--max-photos", type=int, default=40)
    c.add_argument("--seed", type=int, default=0)
    c.add_argument("--from-records", help="re-run selection on saved records.jsonl without OCR")
    c.add_argument("--out")
    c.add_argument("--config-out")
    c.set_defaults(func=cmd_calibrate)
