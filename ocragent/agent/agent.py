"""VLM agent that adapts preprocessing per photo.

Loop: perception + scheduling (VLM proposes a plan) -> execution (apply the
plan to every line of the photo, run the fixed OCR) -> reflection (keep the
state only if the judgement signals improve, otherwise roll back) ->
rescheduling (VLM sees the history) -> termination (budget, patience or a
stop reply). Keep/rollback is decided by `signals.improved`, never by what
the VLM says about its own result.

The agent receives line images only, never ground-truth transcriptions.
"""

from __future__ import annotations

import datetime as dt
import json
import string
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np
import yaml

from ..environment.engines import OcrResult
from ..tools import filters
from . import signals as sig
from .models import Model, parse_json_reply

Engine = Callable[[np.ndarray], OcrResult]


@dataclass(frozen=True)
class AgentConfig:
    model_id: str = "gemini-2.5-flash"
    temperature: float = 0.0
    reasoning_effort: str | None = None  # None = provider default; "none" = no thinking
    max_evaluations: int = 6
    patience: int = 2
    max_format_errors: int = 2
    max_plan_steps: int = filters.MAX_AGENT_STEPS
    sample_lines: int = 6
    include_ocr: bool = True
    reflection: bool = True  # false = ablation: take the first plan without checking signals
    templates: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> "AgentConfig":
        doc = yaml.safe_load(Path(path).read_text("utf-8"))
        p = doc.get("prompt", {})
        return cls(
            model_id=doc["model"]["id"],
            temperature=doc["model"].get("temperature", 0.0),
            reasoning_effort=doc["model"].get("reasoning_effort"),
            **{k: doc["loop"][k] for k in ("max_evaluations", "patience", "max_format_errors", "max_plan_steps")},
            sample_lines=p.get("sample_lines", 6),
            include_ocr=p.get("include_ocr", True),
            reflection=doc["loop"].get("reflection", True),
            templates={k: v for k, v in p.items() if k.endswith("_template")},
        )


@dataclass
class State:
    plan: list[filters.Step]
    results: list[OcrResult]  # one per line, same order as the photo's lines
    signals: sig.Signals
    score: float

    @property
    def plan_name(self) -> str:
        return filters.format_plan(self.plan)


@dataclass
class AgentResult:
    best: State
    trajectory: dict[str, Any]
    ocr_calls: int
    vlm_calls: int


def sample_indices(n: int, k: int) -> list[int]:
    if n <= k:
        return list(range(n))
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})


def stack_lines(images: list[np.ndarray], gap: int = 6, max_width: int = 1600) -> bytes:
    """Stack sample line images vertically on white and encode as PNG."""
    grays = [filters.to_gray(im) for im in images]
    width = max(g.shape[1] for g in grays)
    rows = []
    for g in grays:
        pad = np.full((g.shape[0], width), 255, np.uint8)
        pad[:, : g.shape[1]] = g
        rows += [pad, np.full((gap, width), 255, np.uint8)]
    canvas = np.vstack(rows[:-1])
    if width > max_width:
        canvas = cv2.resize(canvas, None, fx=max_width / width, fy=max_width / width, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    return buf.tobytes()


def catalog_text() -> str:
    rows = []
    for t in filters.catalog():
        lv = "; ".join(f"{k}: {v}" for k, v in t["levels"].items())
        rows.append(f"- {t['tool']} ({t['category']}): {t['description']}. Levels {lv}")
    return "\n".join(rows)


class PreprocessAgent:
    def __init__(self, model: Model, engine: Engine, engine_name: str,
                 score_cfg: sig.ScoreConfig, cfg: AgentConfig):
        self.model = model
        self.engine = engine
        self.engine_name = engine_name
        self.score_cfg = score_cfg
        self.cfg = cfg
        self.vocab = sig.load_dictionary(score_cfg.dictionary)

    # --- execution ---------------------------------------------------------

    def _evaluate(self, images: list[np.ndarray], plan: list[filters.Step], ref: sig.Signals | None) -> State:
        results = [self.engine(filters.apply_plan(im, plan, self.cfg.max_plan_steps)[0] if plan else im)
                   for im in images]
        s = sig.aggregate(sig.line_signals(r, self.vocab) for r in results)
        return State(plan, results, s, sig.score(s, self.score_cfg, ref if ref is not None else s))

    # --- prompts -----------------------------------------------------------

    def _ocr_lines(self, state: State, shown: list[int]) -> str:
        if not self.cfg.include_ocr:
            return "(not shown)"
        return "\n".join(f"{i + 1}. {state.results[j].text!r} | {state.results[j].mean_confidence:.2f}"
                         for i, j in enumerate(shown))

    def _render(self, name: str, **kw: Any) -> str:
        return string.Template(self.cfg.templates[name]).substitute(**kw)

    def _system(self, n_shown: int) -> str:
        return self._render("system_template", engine=self.engine_name, n_shown=n_shown,
                            catalog=catalog_text(), max_steps=self.cfg.max_plan_steps)

    # --- loop --------------------------------------------------------------

    def run(self, photo_id: str, images: list[np.ndarray]) -> AgentResult:
        t0 = time.time()
        cfg = self.cfg
        shown = sample_indices(len(images), cfg.sample_lines)
        image_png = stack_lines([images[i] for i in shown])
        system = self._system(len(shown))
        vlm_before = self.model.n_calls

        initial = self._evaluate(images, [], None)
        ref = initial.signals
        current = initial
        tried = {initial.plan_name}
        evaluations, no_gain, format_errors = 1, 0, 0
        steps: list[dict[str, Any]] = [{
            "phase": "initial", "plan": "none", "signals": initial.signals.as_dict(),
            "score": initial.score, "accepted": True, "ocr_calls": len(images),
        }]
        history_rows = [f"- none: score {initial.score:.4f} (initial)"]
        prompt = self._render("instance_template", system=system, ocr_lines=self._ocr_lines(initial, shown))
        stop_reason = "budget"

        while evaluations < cfg.max_evaluations:
            raw = self.model.query(prompt, image_png)
            step: dict[str, Any] = {"phase": "schedule" if len(steps) == 1 else "reschedule", "response": raw}
            try:
                reply = parse_json_reply(raw)
                if reply.get("stop"):
                    step.update(stop=True, reason=reply.get("reason"))
                    steps.append(step)
                    stop_reason = "model_stop"
                    break
                plan = filters.validate_plan(filters.parse_plan(reply.get("plan", [])), cfg.max_plan_steps)
            except (ValueError, filters.PlanError) as e:
                format_errors += 1
                step.update(error=str(e))
                steps.append(step)
                if format_errors > cfg.max_format_errors:
                    stop_reason = "format_errors"
                    break
                prompt = prompt + "\n\n" + self._render("format_error_template", error=str(e))
                continue

            name = filters.format_plan(plan)
            step.update(plan=name, degradations=reply.get("degradations"), reason=reply.get("reason"))
            if name in tried:
                step.update(accepted=False, skipped="already tried", ocr_calls=0)
                no_gain += 1
            else:
                tried.add(name)
                cand = self._evaluate(images, plan, ref)
                evaluations += 1
                keep = sig.improved(cand.signals, current.signals, self.score_cfg, ref) if cfg.reflection else True
                step.update(signals=cand.signals.as_dict(), score=cand.score, accepted=keep,
                            ocr_calls=len(images), current_score=current.score)
                history_rows.append(f"- {name}: score {cand.score:.4f} -> {'kept' if keep else 'rolled back'}")
                if keep:
                    current, no_gain = cand, 0
                else:
                    no_gain += 1
            steps.append(step)
            if not cfg.reflection and "signals" in step:
                stop_reason = "single_decision"
                break
            if no_gain >= cfg.patience:
                stop_reason = "patience"
                break
            prompt = self._render("next_step_template", system=system, current_plan=current.plan_name,
                                  ocr_lines=self._ocr_lines(current, shown), history="\n".join(history_rows))

        trajectory = {
            "photo_id": photo_id, "model_id": self.model.model_id, "temperature": cfg.temperature,
            "reasoning_effort": cfg.reasoning_effort,
            "date": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "engine": self.engine_name, "n_lines": len(images), "shown_lines": shown,
            "score_config": self.score_cfg.__dict__, "steps": steps,
            "final_plan": current.plan_name, "final_score": current.score, "stop_reason": stop_reason,
            "evaluations": evaluations, "ocr_calls": evaluations * len(images),
            "vlm_calls": self.model.n_calls - vlm_before, "seconds": time.time() - t0,
        }
        return AgentResult(current, trajectory, trajectory["ocr_calls"], trajectory["vlm_calls"])


def save_trajectory(result: AgentResult, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{result.trajectory['photo_id']}.traj.json"
    path.write_text(json.dumps(result.trajectory, indent=2, ensure_ascii=False), "utf-8")
