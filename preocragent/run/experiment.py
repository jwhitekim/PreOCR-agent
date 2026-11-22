"""Experiment orchestration and analysis (RQ1, RQ2, ablations, cost, failures).

    python -m preocragent experiment run    --manifest config/experiments/main.yaml
    python -m preocragent experiment report --manifest config/experiments/main.yaml
    python -m preocragent experiment rq2    --engine easyocr --max-photos 100
    python -m preocragent experiment failures --manifest config/experiments/main.yaml

All settings (judgement signals, baseline fits, agent configs) must already be
fixed from validation data; nothing here writes to config/. B-MOD valid is
the test split. Runs on fewer photos than the full split are flagged as
subset results in the report, so small preliminary numbers are not mistaken
for the main experiment.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import yaml

from ..agent import signals as sig
from ..environment import bmod
from . import calibrate

DIFFS = (*bmod.DIFFICULTIES, "all")


# --- manifest ------------------------------------------------------------

def load_manifest(path: str | Path) -> dict:
    m = yaml.safe_load(Path(path).read_text("utf-8"))
    m.setdefault("seed", 0)
    m.setdefault("max_photos", None)
    return m


def run_dir(manifest: dict, engine: str, name: str) -> Path:
    return Path(manifest["out"]) / engine / name


def _namespace(manifest: dict, engine: str, run: dict, out: Path) -> argparse.Namespace:
    common = dict(root=manifest.get("root", "data/b-mod"), split=manifest["split"], engine=engine,
                  max_photos=run.get("max_photos", manifest["max_photos"]), seed=manifest["seed"], out=str(out))
    if run["kind"] == "agent":
        return argparse.Namespace(**common, config=run["config"], judgment=run.get("judgment"), model=run.get("model"),
                                  reasoning_effort=run.get("reasoning_effort"))
    return argparse.Namespace(**common, method=run["method"])


def cmd_run(a: argparse.Namespace) -> None:
    from . import run_agent, run_baseline

    m = load_manifest(a.manifest)
    if m["split"] != "valid":
        print(f"note: manifest split is {m['split']!r}; B-MOD valid is the held-out test split")
    status = []
    for engine in m["engines"]:
        for run in m["runs"]:
            if a.only and run["name"] not in a.only:
                continue
            out = run_dir(m, engine, run["name"])
            if (out / "metrics.json").exists() and not a.force:
                status.append((engine, run["name"], "skipped (exists)"))
                continue
            ns = _namespace(m, engine, run, out)
            try:
                (run_agent.cmd_agent if run["kind"] == "agent" else run_baseline.cmd_run)(ns)
                status.append((engine, run["name"], "ok"))
            except (SystemExit, Exception) as e:  # keep going; report what could not run
                msg = str(e) if isinstance(e, SystemExit) else f"{type(e).__name__}: {e}"
                status.append((engine, run["name"], f"failed: {msg}"))
    print("\n".join(f"{e:<10}{n:<22}{s}" for e, n, s in status))


# --- report (RQ1 + cost) -------------------------------------------------

def collect(manifest: dict) -> list[dict]:
    rows = []
    full = {}
    for engine in manifest["engines"]:
        for run in manifest["runs"]:
            path = run_dir(manifest, engine, run["name"]) / "metrics.json"
            if not path.exists():
                continue
            mt = json.loads(path.read_text("utf-8"))
            meta = mt.get("meta", {})
            n_photos = meta.get("n_photos") or 0
            split = meta.get("split", manifest["split"])
            if split not in full:
                root = manifest.get("root", "data/b-mod")
                full[split] = len(bmod.group_by_photo(bmod.load_split(root, split)))
            row = {
                "engine": engine, "run": run["name"], "kind": run["kind"],
                "ablation": bool(run.get("ablation")), "upper_bound": bool(meta.get("uses_ground_truth")),
                "n_photos": n_photos, "n_lines": mt["all"]["n_lines"],
                "subset": n_photos < full[split],
                "ocr_per_photo": meta.get("ocr_calls", 0) / n_photos if n_photos else 0.0,
                "vlm_per_photo": meta.get("vlm_calls", 0) / n_photos if n_photos else 0.0,
                "sec_per_photo": meta.get("seconds", 0.0) / n_photos if n_photos else 0.0,
                "engine_settings": meta.get("engine_settings"),
            }
            for d in DIFFS:
                if d in mt:
                    row[f"cer_{d}"], row[f"wer_{d}"] = mt[d]["cer"], mt[d]["wer"]
            rows.append(row)
    return rows


def _fmt(v) -> str:
    return f"{v:.2%}" if isinstance(v, float) else "–"


def render_report(rows: list[dict]) -> str:
    out = ["# Experiment report", ""]
    for engine in sorted({r["engine"] for r in rows}):
        er = [r for r in rows if r["engine"] == engine]
        settings = {json.dumps(r["engine_settings"], sort_keys=True) for r in er if r["engine_settings"]}
        out += [f"## {engine}", ""]
        if len(settings) > 1:
            out += ["**Warning: runs used different OCR settings; comparison is not valid (C3).**", ""]
        for title, sel in (("RQ1: methods", lambda r: not r["ablation"] and not r["upper_bound"]),
                           ("Ablations", lambda r: r["ablation"]),
                           ("Upper bound (uses ground truth)", lambda r: r["upper_bound"])):
            part = [r for r in er if sel(r)]
            if not part:
                continue
            out += [f"### {title}", "", "| run | photos | " + " | ".join(f"CER {d}" for d in DIFFS) + " | WER all |",
                    "| --- | --- | " + " | ".join("---" for _ in DIFFS) + " | --- |"]
            for r in part:
                tag = " (subset)" if r["subset"] else ""
                out.append(f"| {r['run']}{tag} | {r['n_photos']} | "
                           + " | ".join(_fmt(r.get(f"cer_{d}")) for d in DIFFS) + f" | {_fmt(r.get('wer_all'))} |")
            out.append("")
        out += ["### Cost per photo", "", "| run | OCR calls | VLM calls | seconds |", "| --- | --- | --- | --- |"]
        out += [f"| {r['run']} | {r['ocr_per_photo']:.1f} | {r['vlm_per_photo']:.1f} | {r['sec_per_photo']:.2f} |" for r in er]
        out.append("")
    if any(r["subset"] for r in rows):
        out += ["(subset) = run on part of the test split; treat as preliminary, not as the main result.", ""]
    return "\n".join(out)


def cmd_report(a: argparse.Namespace) -> None:
    m = load_manifest(a.manifest)
    rows = collect(m)
    if not rows:
        raise SystemExit(f"no finished runs under {m['out']}")
    out = Path(m["out"])
    out.mkdir(parents=True, exist_ok=True)
    keys = sorted({k for r in rows for k in r if k != "engine_settings"})
    with open(out / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    text = render_report(rows)
    (out / "report.md").write_text(text, "utf-8")
    print(text)


# --- failure analysis ----------------------------------------------------

def photo_cer(lines_jsonl: Path) -> dict[str, dict]:
    acc: dict[str, dict] = defaultdict(lambda: {"e": 0, "n": 0, "diff": Counter(), "choice": None})
    for row in map(json.loads, lines_jsonl.read_text("utf-8").splitlines()):
        a = acc[row["photo_id"]]
        a["e"] += row["char_errors"]
        a["n"] += row["n_chars"]
        a["diff"][row["difficulty"]] += 1
        a["choice"] = row.get("plan") or row.get("choice")
    return {p: {"cer": a["e"] / a["n"] if a["n"] else 0.0, "difficulty": a["diff"].most_common(1)[0][0],
                "choice": a["choice"], "n_chars": a["n"]} for p, a in acc.items()}


def failures(base: dict[str, dict], method: dict[str, dict], margin: float = 0.0) -> list[dict]:
    """Photos where the method's CER exceeds the unprocessed CER by more than `margin`."""
    rows = []
    for p, r in method.items():
        if p in base and r["cer"] > base[p]["cer"] + margin:
            rows.append({"photo_id": p, "difficulty": r["difficulty"], "choice": r["choice"],
                         "cer_none": base[p]["cer"], "cer_method": r["cer"], "delta": r["cer"] - base[p]["cer"]})
    return sorted(rows, key=lambda x: -x["delta"])


def cmd_failures(a: argparse.Namespace) -> None:
    m = load_manifest(a.manifest)
    summary = []
    for engine in m["engines"]:
        base_path = run_dir(m, engine, a.reference) / "lines.jsonl"
        if not base_path.exists():
            print(f"{engine}: reference run {a.reference!r} missing, skipped")
            continue
        base = photo_cer(base_path)
        for run in m["runs"]:
            path = run_dir(m, engine, run["name"]) / "lines.jsonl"
            if run["name"] == a.reference or not path.exists() or run_dir(m, engine, run["name"]).name == "oracle":
                continue
            method = photo_cer(path)
            rows = failures(base, method, a.margin)
            out = run_dir(m, engine, run["name"]) / "failures.csv"
            with open(out, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["photo_id", "difficulty", "choice", "cer_none", "cer_method", "delta"])
                w.writeheader()
                w.writerows(rows)
            common = [p for p in method if p in base]
            summary.append({
                "engine": engine, "run": run["name"], "photos": len(common), "worse": len(rows),
                "better": sum(method[p]["cer"] < base[p]["cer"] for p in common),
                "worse_by_difficulty": dict(Counter(r["difficulty"] for r in rows)),
                "worse_by_choice": dict(Counter(r["choice"] for r in rows).most_common(5)),
            })
    for s in summary:
        print(f"{s['engine']:<10}{s['run']:<22}photos {s['photos']:>4}  better {s['better']:>4}  worse {s['worse']:>4}  "
              f"by difficulty {s['worse_by_difficulty']}  top choices {s['worse_by_choice']}")
    Path(m["out"]).mkdir(parents=True, exist_ok=True)
    (Path(m["out"]) / "failures_summary.json").write_text(json.dumps(summary, indent=2), "utf-8")


# --- RQ2: frozen signals vs. true error on the test split -----------------

def spearman(x: list[float], y: list[float]) -> float:
    if len(x) < 2:
        return float("nan")
    rx, ry = np.argsort(np.argsort(x)), np.argsort(np.argsort(y))
    c = np.corrcoef(rx, ry)[0, 1]
    return float(c) if np.isfinite(c) else float("nan")


def rq2_analysis(records: list[dict], cfg: sig.ScoreConfig, difficulty: dict[str, str]) -> dict:
    """Evaluate a frozen ScoreConfig; never selects or changes it."""
    photos = calibrate.by_photo(records)
    groups = {"all": photos}
    for d in bmod.DIFFICULTIES:
        sub = {p: s for p, s in photos.items() if difficulty.get(p) == d}
        if sub:
            groups[d] = sub
    out = {}
    for name, g in groups.items():
        agree, pairs = calibrate.pairwise_agreement(g, cfg)
        rhos = []
        for states in g.values():
            ref = calibrate._signals(states["none"]) if "none" in states else None
            sc = [sig.score(calibrate._signals(r), cfg, ref) for r in states.values()]
            rhos.append(spearman(sc, [-calibrate._cer(r) for r in states.values()]))
        rhos = [r for r in rhos if np.isfinite(r)]
        out[name] = {"n_photos": len(g), "pairwise_agreement": agree, "n_pairs": pairs,
                     "keep_balanced_accuracy": calibrate.keep_decision_accuracy(g, cfg),
                     "mean_within_photo_spearman": float(np.mean(rhos)) if rhos else float("nan"),
                     **{f"cer_{k}": v for k, v in calibrate.selection_cer(g, cfg).items()}}
    return out


def cmd_rq2(a: argparse.Namespace) -> None:
    cfg_path = Path(a.judgment or f"config/judgment/{a.engine}.yaml")
    if not cfg_path.exists():
        raise SystemExit(f"{cfg_path} not found; calibrate on train first")
    cfg = sig.ScoreConfig.load(cfg_path)  # frozen; read only
    out = Path(a.out or f"trajectories/experiments/rq2/{a.engine}")
    records = (calibrate.load_records(out / "records.jsonl") if a.reuse and (out / "records.jsonl").exists()
               else calibrate.collect_records(a.root, a.split, a.engine, list(calibrate.DEFAULT_PLANS),
                                              a.max_photos, a.seed, out))
    lines = bmod.select_photos(bmod.load_split(a.root, a.split), a.max_photos, a.seed)
    dom = {p: Counter(l.difficulty for l in g).most_common(1)[0][0] for p, g in bmod.group_by_photo(lines).items()}
    result = {"engine": a.engine, "split": a.split, "max_photos": a.max_photos, "judgment": str(cfg_path),
              "score_config": cfg.__dict__, "by_dominant_difficulty": rq2_analysis(records, cfg, dom)}
    (out / "rq2.json").write_text(json.dumps(result, indent=2), "utf-8")
    print(f"{'group':<8}{'photos':>7}{'agree':>8}{'pairs':>7}{'keepBA':>8}{'rho':>7}{'CER none':>10}{'CER sel':>9}{'CER orc':>9}")
    for g, r in result["by_dominant_difficulty"].items():
        print(f"{g:<8}{r['n_photos']:>7}{r['pairwise_agreement']:>8.3f}{r['n_pairs']:>7}{r['keep_balanced_accuracy']:>8.3f}"
              f"{r['mean_within_photo_spearman']:>7.3f}{r['cer_none']:>10.2%}{r['cer_selected']:>9.2%}{r['cer_oracle']:>9.2%}")


def add_parser(sub) -> None:
    e = sub.add_parser("experiment", help="batch runs and analysis")
    es = e.add_subparsers(dest="experiment_cmd", required=True)

    r = es.add_parser("run", help="run every engine x method in a manifest (skips finished runs)")
    r.add_argument("--manifest", default="config/experiments/main.yaml")
    r.add_argument("--only", nargs="+", help="run names to include")
    r.add_argument("--force", action="store_true")
    r.set_defaults(func=cmd_run)

    p = es.add_parser("report", help="RQ1, ablation, upper-bound and cost tables")
    p.add_argument("--manifest", default="config/experiments/main.yaml")
    p.set_defaults(func=cmd_report)

    f = es.add_parser("failures", help="photos where a method is worse than the reference run")
    f.add_argument("--manifest", default="config/experiments/main.yaml")
    f.add_argument("--reference", default="none")
    f.add_argument("--margin", type=float, default=0.0)
    f.set_defaults(func=cmd_failures)

    q = es.add_parser("rq2", help="frozen judgement signals vs. true CER on the test split")
    q.add_argument("--root", default="data/b-mod")
    q.add_argument("--split", default="valid", choices=bmod.SPLITS)
    q.add_argument("--engine", default="easyocr", choices=["easyocr", "tesseract"])
    q.add_argument("--judgment")
    q.add_argument("--max-photos", type=int, default=100)
    q.add_argument("--seed", type=int, default=0)
    q.add_argument("--reuse", action="store_true", help="reuse records.jsonl from a previous rq2 run")
    q.add_argument("--out")
    q.set_defaults(func=cmd_rq2)
