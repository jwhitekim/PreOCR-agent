"""Run the VLM agent photo by photo and score the result.

    python -m preocragent agent --engine easyocr --max-photos 20 --out trajectories/agent_easyocr

The agent sees only line images. Ground truth is joined back after each
photo is finished, for scoring. Writes one <photo>.traj.json per photo plus
predictions.txt, lines.jsonl and metrics.json as `run` does.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2
from tqdm import tqdm

from ..agent import signals as sig
from ..agent.agent import AgentConfig, PreprocessAgent, save_trajectory
from ..agent.models import Model, make_model
from ..environment import bmod
from ..environment.engines import make_engine
from .metrics import score_corpus, score_line


def run_agent(root, split, lines: list[bmod.Line], agent: PreprocessAgent, out: Path) -> dict:
    groups = bmod.group_by_photo(lines)
    preds: dict[str, str] = {}
    totals = {"ocr_calls": 0, "vlm_calls": 0, "evaluations": 0}
    plans: dict[str, int] = {}
    t0 = time.time()
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "lines.jsonl", "w", encoding="utf-8") as fj:
        for photo_id, group in tqdm(sorted(groups.items()), desc=f"agent/{agent.engine_name}"):
            pairs = [(l, cv2.imread(str(bmod.image_path(root, l)))) for l in group]
            pairs = [(l, im) for l, im in pairs if im is not None]  # missing -> scored empty
            if not pairs:
                continue
            res = agent.run(photo_id, [im for _, im in pairs])  # images only, no transcriptions
            save_trajectory(res, out / "trajectories")
            totals["ocr_calls"] += res.ocr_calls
            totals["vlm_calls"] += res.vlm_calls
            totals["evaluations"] += res.trajectory["evaluations"]
            plans[res.best.plan_name] = plans.get(res.best.plan_name, 0) + 1
            for (line, _), r in zip(pairs, res.best.results):
                preds[line.line_id] = r.text
                s = score_line(r.text, line.text)
                fj.write(json.dumps({
                    "line_id": line.line_id, "photo_id": photo_id, "difficulty": line.difficulty,
                    "plan": res.best.plan_name, "gt": line.text, "pred": r.text,
                    "confidences": r.confidences, "char_errors": s.char_errors, "n_chars": s.n_chars,
                    "word_errors": s.word_errors, "n_words": s.n_words,
                }, ensure_ascii=False) + "\n")

    with open(out / "predictions.txt", "w", encoding="utf-8") as fp:
        for line in lines:
            if line.line_id in preds:
                fp.write(f"{line.line_id} {preds[line.line_id]}\n")
    metrics = score_corpus(((l.line_id, l.difficulty, l.text) for l in lines), preds).as_dict()
    n_photos = len(groups)
    metrics["meta"] = {
        "engine": agent.engine_name, "split": split,
        "engine_settings": agent.engine.settings() if hasattr(agent.engine, "settings") else None, "model_id": agent.model.model_id,
        "served_models": dict(getattr(agent.model, "served", {})) or None,
        "token_usage": dict(getattr(agent.model, "usage", {})) or None,
        "temperature": agent.cfg.temperature, "reasoning_effort": agent.cfg.reasoning_effort, "score_config": agent.score_cfg.__dict__,
        "n_photos": n_photos, "n_lines": len(lines), "seconds": time.time() - t0,
        **totals,
        "per_photo": {k: v / n_photos for k, v in totals.items()} if n_photos else {},
        "final_plans": dict(sorted(plans.items(), key=lambda kv: -kv[1])),
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2), "utf-8")
    return metrics


def cmd_agent(a: argparse.Namespace, model: Model | None = None) -> None:
    from .evaluate import print_report

    lines = bmod.select_photos(bmod.load_split(a.root, a.split), a.max_photos, a.seed)
    if any(l.text is None for l in lines):
        raise SystemExit(f"split {a.split!r} has no ground truth; use the evaluation server")
    cfg = AgentConfig.load(a.config)
    if a.model:
        cfg = AgentConfig(**{**cfg.__dict__, "model_id": a.model})
    if a.reasoning_effort:
        cfg = AgentConfig(**{**cfg.__dict__, "reasoning_effort": a.reasoning_effort})
    judgment = Path(a.judgment or f"config/judgment/{a.engine}.yaml")
    if not judgment.exists():
        raise SystemExit(f"{judgment} not found; run `python -m preocragent calibrate --engine {a.engine}` first")
    score_cfg = sig.ScoreConfig.load(judgment)
    model = model or make_model(cfg.model_id, cfg.temperature, cfg.reasoning_effort)
    agent = PreprocessAgent(model, make_engine(a.engine), a.engine, score_cfg, cfg)
    metrics = run_agent(a.root, a.split, lines, agent, Path(a.out))
    print_report(metrics)
    m = metrics["meta"]
    print(f"photos {m['n_photos']}  OCR calls {m['ocr_calls']}  VLM calls {m['vlm_calls']}  {m['seconds']:.0f}s")


def add_parser(sub) -> None:
    g = sub.add_parser("agent", help="run the VLM preprocessing agent and score")
    g.add_argument("--root", default="data/b-mod")
    g.add_argument("--split", default="valid", choices=bmod.SPLITS)
    g.add_argument("--engine", default="easyocr", choices=["easyocr", "tesseract"])
    g.add_argument("--config", default="config/agent/default.yaml")
    g.add_argument("--judgment", help="ScoreConfig yaml (default config/judgment/<engine>.yaml)")
    g.add_argument("--model", help="override the Gemini model ID from the config")
    g.add_argument("--reasoning-effort", help="override model.reasoning_effort (e.g. none)")
    g.add_argument("--max-photos", type=int, default=None)
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--out", required=True)
    g.set_defaults(func=cmd_agent)
