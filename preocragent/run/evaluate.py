"""Run a fixed OCR engine on B-MOD lines and score CER/WER.

Examples:
    # extract the list files and the labelled valid split from the Zenodo zip
    python -m preocragent prepare --splits valid
    # OCR + scoring on a 200-photo subset of the labelled split
    python -m preocragent run --engine easyocr --max-photos 200 --out trajectories/easyocr_none
    # same, with a fixed filter plan applied to every line (see preocragent.tools.filters)
    python -m preocragent run --plan resize:2,median:1 --max-photos 200 --out trajectories/easyocr_r2m1
    # score an existing prediction file ("filename transcription" per line)
    python -m preocragent score --pred trajectories/easyocr_none/predictions.txt

`run` writes predictions.txt in the official B-MOD submission format, a
per-line lines.jsonl (prediction, confidences, errors) and metrics.json.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2
from tqdm import tqdm

from ..environment import bmod
from ..environment.engines import make_engine
from ..tools import filters
from . import calibrate, experiment, run_agent, run_baseline
from .metrics import score_corpus, score_line


def read_predictions(path: str | Path) -> dict[str, str]:
    preds = {}
    for row in Path(path).read_text("utf-8").splitlines():
        if row.strip():
            name, _, text = row.partition(" ")
            preds[name] = text
    return preds


def print_report(metrics: dict) -> None:
    print(f"{'subset':<8}{'lines':>8}{'CER':>9}{'WER':>9}{'missing':>9}")
    for key in (*bmod.DIFFICULTIES, "all"):
        if key in metrics:
            m = metrics[key]
            print(f"{key:<8}{m['n_lines']:>8}{m['cer']:>9.2%}{m['wer']:>9.2%}{m['n_missing']:>9}")


def cmd_run(a: argparse.Namespace) -> None:
    lines = bmod.select_photos(bmod.load_split(a.root, a.split), a.max_photos, a.seed)
    if any(l.text is None for l in lines):
        raise SystemExit(f"split {a.split!r} has no ground truth; use the evaluation server")
    # CLI plans are fixed pipelines applied to every line, so no step limit.
    try:
        plan = filters.validate_plan(filters.parse_plan(a.plan), max_steps=None)
    except filters.PlanError as e:
        raise SystemExit(f"invalid --plan: {e}")
    plan_name = filters.format_plan(plan)
    engine = make_engine(a.engine)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    preds: dict[str, str] = {}
    t0 = time.time()
    with open(out / "lines.jsonl", "w", encoding="utf-8") as fj:
        for line in tqdm(lines, desc=f"{a.engine}/{plan_name}"):
            img = cv2.imread(str(bmod.image_path(a.root, line)))
            if img is None:
                continue  # missing image -> scored as empty prediction
            res = engine(filters.apply_plan(img, plan, max_steps=None)[0] if plan else img)
            preds[line.line_id] = res.text
            s = score_line(res.text, line.text)
            fj.write(json.dumps({
                "line_id": line.line_id, "photo_id": line.photo_id,
                "difficulty": line.difficulty, "gt": line.text, "pred": res.text,
                "confidences": res.confidences, "char_errors": s.char_errors,
                "n_chars": s.n_chars, "word_errors": s.word_errors, "n_words": s.n_words,
            }, ensure_ascii=False) + "\n")
    elapsed = time.time() - t0

    with open(out / "predictions.txt", "w", encoding="utf-8") as fp:
        for line in lines:
            if line.line_id in preds:
                fp.write(f"{line.line_id} {preds[line.line_id]}\n")

    metrics = score_corpus(((l.line_id, l.difficulty, l.text) for l in lines), preds).as_dict()
    metrics["meta"] = {
        "engine": a.engine, "engine_settings": engine.settings(), "preprocess": plan_name,
        "plan": [{"tool": s.tool, "level": s.level, "params": filters.TOOLS[s.tool].params(s.level)}
                 for s in plan],
        "split": a.split,
        "max_photos": a.max_photos, "seed": a.seed,
        "n_photos": len({l.photo_id for l in lines}),
        "seconds": elapsed, "ocr_calls": len(preds),
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2), "utf-8")
    print_report(metrics)


def cmd_score(a: argparse.Namespace) -> None:
    lines = bmod.load_split(a.root, a.split)
    if any(l.text is None for l in lines):
        raise SystemExit(f"split {a.split!r} has no ground truth; use the evaluation server")
    preds = read_predictions(a.pred)
    if a.only_predicted:
        lines = [l for l in lines if l.line_id in preds]
    metrics = score_corpus(((l.line_id, l.difficulty, l.text) for l in lines), preds).as_dict()
    print_report(metrics)
    if a.json:
        Path(a.json).write_text(json.dumps(metrics, indent=2), "utf-8")


def cmd_prepare(a: argparse.Namespace) -> None:
    n = bmod.prepare(a.zip, a.root, tuple(a.splits), a.max_photos, a.seed)
    print(f"extracted {n} images")


def main() -> None:
    ap = argparse.ArgumentParser(prog="preocragent", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prepare", help="extract B-MOD lists and line images")
    p.add_argument("--zip", default="data/b-mod/b-mod_lines.zip")
    p.add_argument("--root", default="data/b-mod")
    p.add_argument("--splits", nargs="+", default=["valid"], choices=bmod.SPLITS)
    p.add_argument("--max-photos", type=int, default=None, help="extract only this many photos per split")
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(func=cmd_prepare)

    r = sub.add_parser("run", help="run OCR and score")
    r.add_argument("--root", default="data/b-mod")
    r.add_argument("--split", default="valid", choices=bmod.SPLITS)
    r.add_argument("--engine", default="easyocr", choices=["easyocr", "tesseract"])
    r.add_argument("--plan", default="",
                   help='filter plan "tool:level,..." applied to every line; empty = no preprocessing')
    r.add_argument("--max-photos", type=int, default=None)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--out", required=True)
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("score", help="score a prediction file")
    s.add_argument("--root", default="data/b-mod")
    s.add_argument("--split", default="valid", choices=bmod.SPLITS)
    s.add_argument("--pred", required=True)
    s.add_argument("--only-predicted", action="store_true",
                   help="score only lines present in the prediction file (subset runs)")
    s.add_argument("--json")
    s.set_defaults(func=cmd_score)

    calibrate.add_parser(sub)
    run_agent.add_parser(sub)
    run_baseline.add_parser(sub)
    experiment.add_parser(sub)

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
