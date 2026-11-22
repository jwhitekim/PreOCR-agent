"""Fit and run the comparison methods with the same OCR and scoring.

    python -m preocragent baseline fit --method fixed  --engine easyocr --max-photos 20
    python -m preocragent baseline fit --method docres --engine easyocr --max-photos 20
    python -m preocragent baseline fit --method bui    --engine easyocr --max-photos 200
    python -m preocragent baseline run --method fixed  --engine easyocr --max-photos 100 --out trajectories/fixed_easyocr

`fit` uses a validation split only (B-MOD valid/test are refused) and writes
config/baselines/<method>_<engine>.yaml. `run` methods: none, fixed, bui,
docres, oracle. Every method's images go through one engine instance, and its
settings are recorded in metrics.json (contract C3). The Oracle reads ground
truth to choose and is marked uses_ground_truth.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path

import cv2
from tqdm import tqdm

from ..baselines import bui, fixed, oracle
from ..baselines.base import Baseline, PlanBaseline, Unprocessed, load_yaml, save_yaml
from ..environment import bmod
from ..environment.engines import make_engine
from ..tools import filters
from . import calibrate
from .metrics import score_corpus, score_line

HELD_OUT_SPLITS = {"valid", "test"}
METHODS = ("none", "fixed", "bui", "docres", "oracle")


def load_photos(root, split, max_photos, seed):
    lines = bmod.select_photos(bmod.load_split(root, split), max_photos, seed)
    if any(l.text is None for l in lines):
        raise SystemExit(f"split {split!r} has no ground truth; use the evaluation server")
    photos = []
    for pid, group in sorted(bmod.group_by_photo(lines).items()):
        pairs = [(l, cv2.imread(str(bmod.image_path(root, l)))) for l in group]
        pairs = [(l, im) for l, im in pairs if im is not None]
        if pairs:
            photos.append((pid, [l for l, _ in pairs], [im for _, im in pairs]))
    return lines, photos


def corpus_cer(lines, preds: dict[str, str]) -> float:
    return score_corpus(((l.line_id, l.difficulty, l.text) for l in lines), preds).total.cer


def config_path(method: str, engine: str) -> Path:
    return Path(f"config/baselines/{method}_{engine}.yaml")


def make_baseline(method: str, engine: str) -> Baseline:
    if method == "none":
        return Unprocessed()
    path = config_path(method, engine)
    if not path.exists():
        raise SystemExit(f"{path} not found; run `python -m preocragent baseline fit --method {method} --engine {engine}`")
    doc = load_yaml(path)
    if method == "fixed":
        return fixed.from_config(doc)
    if method == "bui":
        return bui.BuiSelector.load(doc["model_path"], meta={"fit": doc.get("fit", {})})
    if method == "docres":
        from ..baselines.docres import DocResBaseline

        return DocResBaseline(doc["task"], meta={"fit": doc.get("fit", {})})
    raise ValueError(method)


# --- run -----------------------------------------------------------------

def run_method(method: str, baseline: Baseline | None, engine, engine_name: str, lines, photos, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    preds: dict[str, str] = {}
    choices: Counter = Counter()
    ocr_calls = 0
    t0 = time.time()
    with open(out / "lines.jsonl", "w", encoding="utf-8") as fj:
        for pid, group, images in tqdm(photos, desc=f"{method}/{engine_name}"):
            if method == "oracle":
                results, choice, n = _oracle_photo(engine, group, images)
                ocr_calls += n
            else:
                processed = baseline.process(pid, images)  # images only
                results = [engine(im) for im in processed]
                ocr_calls += len(processed)
                choice = getattr(baseline, "last_choice", None) or baseline.describe().get("plan", method)
            choices[choice] += 1
            for line, r in zip(group, results):
                preds[line.line_id] = r.text
                s = score_line(r.text, line.text)
                fj.write(json.dumps({
                    "line_id": line.line_id, "photo_id": pid, "difficulty": line.difficulty, "choice": choice,
                    "gt": line.text, "pred": r.text, "confidences": r.confidences,
                    "char_errors": s.char_errors, "n_chars": s.n_chars,
                    "word_errors": s.word_errors, "n_words": s.n_words,
                }, ensure_ascii=False) + "\n")
    with open(out / "predictions.txt", "w", encoding="utf-8") as fp:
        for line in lines:
            if line.line_id in preds:
                fp.write(f"{line.line_id} {preds[line.line_id]}\n")
    metrics = score_corpus(((l.line_id, l.difficulty, l.text) for l in lines), preds).as_dict()
    describe = {"method": "oracle", "candidates": len(oracle.CANDIDATES)} if method == "oracle" else baseline.describe()
    metrics["meta"] = {
        "method": method, "describe": describe, "uses_ground_truth": method == "oracle",
        "engine": engine_name, "engine_settings": engine.settings() if hasattr(engine, "settings") else None,
        "n_photos": len(photos), "n_lines": len(lines), "ocr_calls": ocr_calls,
        "seconds": time.time() - t0, "choices": dict(choices.most_common()),
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2), "utf-8")
    return metrics


def _oracle_photo(engine, group, images):
    """Try every candidate and keep the one with the lowest true CER (ground truth!)."""
    states, outputs = {}, {}
    for cand in oracle.CANDIDATES:
        plan = [] if cand == "none" else filters.parse_plan(cand)
        res = [engine(PlanBaseline("oracle", plan).process(None, [im])[0]) for im in images]
        scores = [score_line(r.text, l.text) for r, l in zip(res, group)]
        states[cand] = (sum(s.char_errors for s in scores), sum(s.n_chars for s in scores))
        outputs[cand] = res
    choice = oracle.select(states)
    return outputs[choice], choice, len(images) * len(oracle.CANDIDATES)


def cmd_run(a: argparse.Namespace) -> None:
    from .evaluate import print_report

    lines, photos = load_photos(a.root, a.split, a.max_photos, a.seed)
    baseline = None if a.method == "oracle" else make_baseline(a.method, a.engine)
    metrics = run_method(a.method, baseline, make_engine(a.engine), a.engine, lines, photos, Path(a.out))
    print_report(metrics)
    m = metrics["meta"]
    print(f"{a.method}: photos {m['n_photos']}  OCR calls {m['ocr_calls']}  {m['seconds']:.0f}s  choices {m['choices']}")


# --- fit -----------------------------------------------------------------

def cmd_fit(a: argparse.Namespace) -> None:
    if a.split in HELD_OUT_SPLITS:
        raise SystemExit(f"split {a.split!r} is held out for testing; fit on train")
    engine = make_engine(a.engine)
    source = {"split": a.split, "max_photos": a.max_photos, "seed": a.seed,
              "engine_settings": engine.settings()}

    if a.method == "bui":
        out = Path(a.out or f"trajectories/baselines/bui_{a.engine}")
        plans = ["" if p == "none" else p for p in bui.CANDIDATES]
        records = calibrate.collect_records(a.root, a.split, a.engine, plans, a.max_photos, a.seed, out)
        labels = bui.best_plan_labels(calibrate.by_photo(records))
        _, photos = load_photos(a.root, a.split, a.max_photos, a.seed)
        model, info = bui.train({pid: ims for pid, _, ims in photos}, labels, epochs=a.epochs, seed=a.seed)
        selector = bui.BuiSelector(model)
        model_path = config_path("bui", a.engine).with_suffix(".pt")  # versioned with its config
        selector.save(model_path)
        train_acc = sum(selector.choose(ims) == labels[pid] for pid, _, ims in photos if pid in labels) / len(labels)
        save_yaml(config_path("bui", a.engine), {"model_path": str(model_path),
                  "fit": {**source, **info, "train_photo_accuracy": train_acc}})
        print(f"bui: {info['n_photos']} photos, labels {info['label_counts']}, train photo acc {train_acc:.3f}")
        return

    lines, photos = load_photos(a.root, a.split, a.max_photos, a.seed)

    def cer_with(baseline: Baseline) -> float:
        preds = {}
        for pid, group, images in tqdm(photos, desc=f"fit/{baseline.describe().get('plan', a.method)}", leave=False):
            for line, im in zip(group, baseline.process(pid, images)):
                preds[line.line_id] = engine(im).text
        return corpus_cer(lines, preds)

    if a.method == "fixed":
        choice, history = fixed.fit(lambda plan: cer_with(PlanBaseline("fixed", plan)), passes=a.passes)
        best = min(history, key=lambda h: h["cer"])
        save_yaml(config_path("fixed", a.engine), {"plan": ",".join(choice),
                  "fit": {**source, "rule": "coordinate descent on corpus CER", "cer": best["cer"],
                          "cer_none": cer_with(Unprocessed()), "history": history}})
        print(f"fixed: {','.join(choice)}  CER {best['cer']:.2%}  ({len(history)} plans evaluated)")
    elif a.method == "docres":
        from ..baselines.docres import TASKS, DocResBaseline

        scores = {}
        for task in TASKS:
            scores[task] = cer_with(DocResBaseline(task))
            print(f"docres {task}: CER {scores[task]:.2%}")
        task = min(TASKS, key=lambda t: (scores[t], TASKS.index(t)))
        save_yaml(config_path("docres", a.engine), {"task": task,
                  "fit": {**source, "rule": "lowest corpus CER among in-scope tasks", "cer_by_task": scores,
                          "cer_none": cer_with(Unprocessed())}})
        print(f"docres: chose {task}")
    else:
        raise SystemExit(f"method {a.method!r} has nothing to fit")


def add_parser(sub) -> None:
    b = sub.add_parser("baseline", help="fit or run comparison methods")
    bs = b.add_subparsers(dest="baseline_cmd", required=True)

    f = bs.add_parser("fit", help="choose baseline settings on a validation split")
    f.add_argument("--method", required=True, choices=["fixed", "bui", "docres"])
    f.add_argument("--root", default="data/b-mod")
    f.add_argument("--split", default="train", choices=bmod.SPLITS)
    f.add_argument("--engine", default="easyocr", choices=["easyocr", "tesseract"])
    f.add_argument("--max-photos", type=int, default=20)
    f.add_argument("--seed", type=int, default=0)
    f.add_argument("--passes", type=int, default=2, help="fixed: coordinate-descent passes")
    f.add_argument("--epochs", type=int, default=15, help="bui: training epochs")
    f.add_argument("--out", help="bui: where OCR records for the labels are written")
    f.set_defaults(func=cmd_fit)

    r = bs.add_parser("run", help="run a method on a labelled split and score it")
    r.add_argument("--method", required=True, choices=METHODS)
    r.add_argument("--root", default="data/b-mod")
    r.add_argument("--split", default="valid", choices=bmod.SPLITS)
    r.add_argument("--engine", default="easyocr", choices=["easyocr", "tesseract"])
    r.add_argument("--max-photos", type=int, default=None)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--out", required=True)
    r.set_defaults(func=cmd_run)
