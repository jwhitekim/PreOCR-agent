"""OCR-ACI photo session: tool behaviour and guardrails (design 4 and 9).

One session = one photo = one agent task. The LLM-facing tools are
`view_photo`, `try_plan`, `get_history` and `submit`; every response is a
JSON-serialisable dict with the field names fixed in design 9 「도구 API」.

Guardrails live inside `try_plan` and are not tools:
  * plan check   - unknown tool/level, too many steps or malformed plans are
                   rejected before any preprocessing or OCR;
  * keep/rollback - a new state replaces the best one only if
                   `signals.improved` says so (judgement signals of the OCR
                   output, scored against attempt 0 as reference); anything the
                   model says about its result is never an input;
  * termination  - evaluation budget, no-improvement streak or format-error
                   limit (or submit) ends the search; later plans are answered
                   with `finished` and no OCR.
Turn and wall-clock limits belong to the runner (W2), not to this module.

Each evaluation applies one plan to every line of the photo, so it costs one
OCR call per line.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np
import yaml

from ..agent import signals as sig
from ..environment.engines import OcrResult
from ..tools import filters

Engine = Callable[[np.ndarray], OcrResult]

TOOL_NAMES = ("view_photo", "try_plan", "get_history", "submit")
FINISH_REASONS = ("budget", "no_improvement", "format_errors", "submitted")
ROUND = 4


# --- configuration ----------------------------------------------------------

@dataclass(frozen=True)
class Components:
    """Switchable ACI components (design 9 구성요소 전환). All on by default."""

    feedback: bool = True  # lines/signals in view_photo and try_plan responses
    guardrail: bool = True  # keep/rollback by judgement signals
    discrete_levels: bool = True  # false: steps may give free params within level ranges
    history_summary: bool = True  # get_history tool


@dataclass(frozen=True)
class AciConfig:
    attempts_max: int = 6  # plan evaluations, attempt 0 (no preprocessing) included
    max_no_improve: int = 2  # consecutive non-improving attempts that end the search
    max_format_errors: int = 2  # allowed invalid plans; the next one ends the search
    max_plan_steps: int = filters.MAX_AGENT_STEPS
    montage_lines: int = 6
    components: Components = field(default_factory=Components)

    @classmethod
    def from_dict(cls, doc: dict) -> "AciConfig":
        doc = dict(doc or {})
        known = {"budget", "plan", "montage", "components"}
        if set(doc) - known:
            raise ValueError(f"unknown ACI config section(s): {sorted(set(doc) - known)}")
        budget = dict(doc.get("budget") or {})
        plan = dict(doc.get("plan") or {})
        montage = dict(doc.get("montage") or {})
        comps = dict(doc.get("components") or {})
        for name, sec, keys in (("budget", budget, {"attempts_max", "max_no_improve", "max_format_errors"}),
                                ("plan", plan, {"max_steps"}), ("montage", montage, {"max_lines"}),
                                ("components", comps, {f.name for f in fields(Components)})):
            if set(sec) - keys:
                raise ValueError(f"unknown key(s) in {name}: {sorted(set(sec) - keys)}")
        for k, v in comps.items():
            if not isinstance(v, bool):
                raise ValueError(f"components.{k} must be true or false, got {v!r}")
        base = cls()
        return cls(
            attempts_max=int(budget.get("attempts_max", base.attempts_max)),
            max_no_improve=int(budget.get("max_no_improve", base.max_no_improve)),
            max_format_errors=int(budget.get("max_format_errors", base.max_format_errors)),
            max_plan_steps=int(plan.get("max_steps", base.max_plan_steps)),
            montage_lines=int(montage.get("max_lines", base.montage_lines)),
            components=Components(**comps),
        )

    @classmethod
    def load(cls, path: str | Path) -> "AciConfig":
        return cls.from_dict(yaml.safe_load(Path(path).read_text("utf-8")))

    def to_dict(self) -> dict:
        return {"budget": {"attempts_max": self.attempts_max, "max_no_improve": self.max_no_improve,
                           "max_format_errors": self.max_format_errors},
                "plan": {"max_steps": self.max_plan_steps},
                "montage": {"max_lines": self.montage_lines},
                "components": asdict(self.components)}

    def enabled_tools(self) -> list[str]:
        """Tool names to expose to the LLM (get_history drops out when disabled)."""
        return [t for t in TOOL_NAMES if t != "get_history" or self.components.history_summary]


# --- plans ------------------------------------------------------------------

@dataclass(frozen=True)
class ResolvedPlan:
    steps: tuple[filters.AppliedStep, ...]
    key: str  # canonical text, e.g. "resize:2,otsu:3" or "none"
    spec: list[dict]  # JSON form written to submission.json


def _step_key(s: filters.AppliedStep) -> str:
    if s.level is not None:
        return f"{s.tool}:{s.level}"
    inner = ",".join(f"{k}={v:g}" if isinstance(v, float) else f"{k}={v}" for k, v in sorted(s.params.items()))
    return f"{s.tool}{{{inner}}}"


def _as_level(value: Any) -> int:
    if isinstance(value, bool):
        raise filters.PlanError(f"level must be 1, 2 or 3, got {value!r}")
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    raise filters.PlanError(f"level must be 1, 2 or 3, got {value!r}")


def resolve_plan(raw: Any, max_steps: int = filters.MAX_AGENT_STEPS,
                 discrete_levels: bool = True) -> ResolvedPlan:
    """Check a whole plan before anything runs; raise PlanError on any violation.

    Accepted forms: "resize:2,otsu:2", [{"tool": "resize", "level": 2}, ...],
    and with discrete_levels off also {"tool": ..., "params": {...}} steps.
    "", [], and "none" (any case) mean no preprocessing.
    """
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                raw = json.loads(text)
            except json.JSONDecodeError as e:
                raise filters.PlanError(f"plan looks like JSON but does not parse: {e}") from None
        elif text == "" or text.lower() == "none":
            raw = []
        else:
            raw = [{"tool": s.tool, "level": s.level} for s in filters.parse_plan(text)]
    if not isinstance(raw, list):
        raise filters.PlanError(
            'plan must be a list like [{"tool": "resize", "level": 2}] or a string like "resize:2,otsu:2"')
    if len(raw) > max_steps:
        raise filters.PlanError(f"plan has {len(raw)} steps, at most {max_steps} allowed")
    steps: list[filters.AppliedStep] = []
    spec: list[dict] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict) or "tool" not in item:
            raise filters.PlanError(f"step {i + 1} must be an object with a 'tool' key, got {item!r}")
        tool = item["tool"]
        if not isinstance(tool, str) or tool not in filters.TOOLS:
            raise filters.PlanError(f"step {i + 1}: unknown tool {tool!r}; allowed: {', '.join(filters.TOOLS)}")
        has_level, has_params = "level" in item, "params" in item
        extra = set(item) - {"tool", "level", "params"}
        if extra:
            raise filters.PlanError(f"step {i + 1}: unknown key(s) {sorted(extra)}")
        if has_params and discrete_levels:
            raise filters.PlanError(f"step {i + 1}: free 'params' are not allowed; give 'level' 1, 2 or 3")
        if has_level == has_params:
            need = "'level'" if discrete_levels else "either 'level' or 'params'"
            raise filters.PlanError(f"step {i + 1}: give {need}")
        if has_level:
            level = _as_level(item["level"])
            params = filters.TOOLS[tool].params(level)
            steps.append(filters.AppliedStep(tool, level, params))
            spec.append({"tool": tool, "level": level})
        else:
            params = filters.check_params(tool, item["params"])
            steps.append(filters.AppliedStep(tool, None, params))
            spec.append({"tool": tool, "params": params})
    key = ",".join(_step_key(s) for s in steps) or "none"
    return ResolvedPlan(tuple(steps), key, spec)


def _label(raw: Any) -> str:
    if isinstance(raw, str):
        return raw[:300]
    try:
        return json.dumps(raw, ensure_ascii=False)[:300]
    except (TypeError, ValueError):
        return repr(raw)[:300]


# --- session ----------------------------------------------------------------

@dataclass
class State:
    attempt: int
    plan: ResolvedPlan
    results: list[OcrResult]  # one per line, in line-ID order
    signals: sig.Signals
    score: float
    status: str  # kept | rolled_back


def _r(x: float | None) -> float | None:
    return None if x is None else round(float(x), ROUND)


class PhotoSession:
    """State and guardrails for one photo. Not thread-safe; serve sequentially."""

    def __init__(self, line_ids: list[str], images: list[np.ndarray], engine: Engine,
                 score_cfg: sig.ScoreConfig, cfg: AciConfig | None = None, photo_id: str | None = None,
                 submission_path: str | Path | None = None,
                 on_record: Callable[[dict], None] | None = None):
        if len(line_ids) != len(images) or not line_ids:
            raise ValueError("need one image per line id and at least one line")
        order = sorted(range(len(line_ids)), key=lambda i: line_ids[i])
        self.line_ids = [line_ids[i] for i in order]
        self.images = [images[i] for i in order]
        self.engine = engine
        self.score_cfg = score_cfg
        self.cfg = cfg or AciConfig()
        self.photo_id = photo_id or self.line_ids[0].split(".jpg_rec_")[0]
        self.submission_path = Path(submission_path) if submission_path else None
        self.on_record = on_record
        self.vocab = sig.load_dictionary(score_cfg.dictionary)
        from .montage import montage_indices
        self.montage_idx = montage_indices(len(self.line_ids), self.cfg.montage_lines)

        self.records: list[dict] = []
        self.ocr_calls = 0
        self.no_improve_streak = 0
        self.format_errors = 0
        self.finished_reason: str | None = None
        self.submitted: dict | None = None

        none = resolve_plan([], self.cfg.max_plan_steps, True)
        results, signals = self._run(none)
        self.reference = signals  # attempt 0 is the reference for coverage
        initial = State(0, none, results, signals, sig.score(signals, score_cfg, self.reference), "kept")
        self.states: list[State] = [initial]
        self.best = initial
        self.tried: dict[str, int] = {none.key: 0}
        self._record_state(initial, None)

    # --- internals ----------------------------------------------------------

    @property
    def attempts_used(self) -> int:
        return len(self.states)

    @property
    def finished(self) -> bool:
        return self.finished_reason is not None

    def _run(self, plan: ResolvedPlan) -> tuple[list[OcrResult], sig.Signals]:
        """Same plan on every line of the photo, then the common OCR."""
        results = []
        for im in self.images:
            # apply_steps grays the image even for "none", exactly like the
            # grader's apply_plan(plan) on the submitted plan.
            results.append(self.engine(filters.apply_steps(im, plan.steps)))
        self.ocr_calls += len(results)
        signals = sig.aggregate(sig.line_signals(r, self.vocab) for r in results)
        return results, signals

    def _finish(self, reason: str) -> None:
        if self.finished_reason is None:
            self.finished_reason = reason

    def _lines(self, results: list[OcrResult], rounded: bool = True) -> list[dict]:
        f = _r if rounded else float
        return [{"line_id": lid, "text": r.text, "confidence": f(r.mean_confidence)}
                for lid, r in zip(self.line_ids, results)]

    def _signals(self, s: sig.Signals, rounded: bool = True) -> dict:
        d = s.as_dict()
        if rounded:
            d["confidence"], d["dict_ratio"] = _r(d["confidence"]), _r(d["dict_ratio"])
        return d

    def _budget(self) -> dict:
        return {"attempts_used": self.attempts_used, "attempts_max": self.cfg.attempts_max,
                "no_improve_streak": self.no_improve_streak, "format_errors": self.format_errors}

    def _emit(self, rec: dict) -> None:
        self.records.append(rec)
        if self.on_record is not None:
            self.on_record(rec)

    def _record_state(self, st: State, error: str | None) -> None:
        self._emit({"attempt": st.attempt, "plan": st.plan.key, "status": st.status, "error": error,
                    "score": st.score, "signals": self._signals(st.signals, False),
                    "lines": self._lines(st.results, False)})

    def _record_rejection(self, plan: str, error: str) -> None:
        self._emit({"attempt": None, "plan": plan, "status": "rejected", "error": error,
                    "score": None, "signals": None, "lines": None})

    def _submit_hint(self) -> str:
        return (f"Search finished ({self.finished_reason}). Call submit() to submit the best state "
                f"(attempt {self.best.attempt}, plan {self.best.plan.key}, score {_r(self.best.score)}).")

    def _response(self, status: str, plan: str, *, state: State | None = None, improved: bool | None = None,
                  error: str | None = None, message: str = "") -> dict:
        resp = {
            "status": status,
            "attempt": state.attempt if state else None,
            "plan": plan,
            "applied": ([{"tool": s.tool, "level": s.level, "params": dict(s.params)} for s in state.plan.steps]
                        if state else None),
            "score": _r(state.score) if state else None,
            "best_score": _r(self.best.score),
            "best_attempt": self.best.attempt,
            "improved": improved,
            "signals": self._signals(state.signals) if state else None,
            "lines": self._lines(state.results) if state else None,
            "budget": self._budget(),
            "finished": self.finished,
            "finished_reason": self.finished_reason,
            "error": error,
            "message": message,
        }
        if not self.cfg.components.feedback:
            del resp["signals"], resp["lines"]
        return resp

    # --- tools --------------------------------------------------------------

    def view_photo(self) -> dict:
        best: dict[str, Any] = {"attempt": self.best.attempt, "plan": self.best.plan.key,
                                "score": _r(self.best.score)}
        if self.cfg.components.feedback:
            best["lines"] = self._lines(self.best.results)
        tools = [{**t, "levels": {str(k): v for k, v in t["levels"].items()}} for t in filters.catalog()]
        return {"photo_id": self.photo_id, "n_lines": len(self.line_ids),
                "montage_line_ids": [self.line_ids[i] for i in self.montage_idx],
                "best": best, "tools": tools, "budget": self._budget(),
                "finished": self.finished, "finished_reason": self.finished_reason}

    def try_plan(self, plan: Any) -> dict:
        """Plan check -> apply to the originals -> OCR -> score -> keep or roll back.

        Only the plan is an input. Explanations from the model are not
        accepted, so they cannot change the keep/rollback decision.
        """
        if self.finished:
            try:
                label = resolve_plan(plan, self.cfg.max_plan_steps, self.cfg.components.discrete_levels).key
            except filters.PlanError:
                label = _label(plan)
            return self._response("finished", label, message="No OCR was run. " + self._submit_hint())

        try:
            rp = resolve_plan(plan, self.cfg.max_plan_steps, self.cfg.components.discrete_levels)
        except filters.PlanError as e:
            self.format_errors += 1
            if self.format_errors > self.cfg.max_format_errors:
                self._finish("format_errors")
            label = _label(plan)
            self._record_rejection(label, "invalid_plan")
            msg = f"Invalid plan, not run: {e}."
            msg += " " + self._submit_hint() if self.finished else (
                f" Format errors so far: {self.format_errors} (more than {self.cfg.max_format_errors} ends the search).")
            return self._response("rejected", label, error="invalid_plan", message=msg)

        if rp.key in self.tried:
            prev = self.states[self.tried[rp.key]]
            self.no_improve_streak += 1
            if self.no_improve_streak >= self.cfg.max_no_improve:
                self._finish("no_improvement")
            self._record_rejection(rp.key, "duplicate_plan")
            msg = (f"Plan already tried as attempt {prev.attempt} (score {_r(prev.score)}); "
                   "not run again and counted as no improvement.")
            if self.finished:
                msg += " " + self._submit_hint()
            return self._response("rejected", rp.key, error="duplicate_plan", message=msg)

        results, signals = self._run(rp)
        score = sig.score(signals, self.score_cfg, self.reference)
        attempt = self.attempts_used
        prev_best = self.best
        if self.cfg.components.guardrail:
            improved = sig.improved(signals, prev_best.signals, self.score_cfg, self.reference)
            keep = improved
        else:
            improved, keep = None, True  # first valid plan is adopted without a signal check
        st = State(attempt, rp, results, signals, score, "kept" if keep else "rolled_back")
        self.states.append(st)
        self.tried[rp.key] = attempt
        if keep:
            self.best = st
            self.no_improve_streak = 0
        else:
            self.no_improve_streak += 1

        if not self.cfg.components.guardrail:
            self._finish("budget")
        elif self.attempts_used >= self.cfg.attempts_max:
            self._finish("budget")
        elif self.no_improve_streak >= self.cfg.max_no_improve:
            self._finish("no_improvement")
        self._record_state(st, None)

        if not self.cfg.components.guardrail:
            msg = f"Plan adopted without a score check (attempt {attempt})."
        elif keep:
            msg = (f"Score improved from {_r(prev_best.score)} to {_r(score)}. "
                   f"This plan is now the best state (attempt {attempt}).")
        else:
            msg = f"Score did not improve. The best state (attempt {self.best.attempt}) is kept."
        if self.finished:
            msg += " " + self._submit_hint()
        return self._response(st.status, rp.key, state=st, improved=improved, message=msg)

    def get_history(self) -> dict:
        if not self.cfg.components.history_summary:
            return {"error": "disabled"}
        return {"best": {"attempt": self.best.attempt, "plan": self.best.plan.key, "score": _r(self.best.score)},
                "attempts": [{"attempt": s.attempt, "plan": s.plan.key, "status": s.status, "score": _r(s.score)}
                             for s in self.states],
                "budget": self._budget(), "finished": self.finished, "finished_reason": self.finished_reason}

    def run_record(self) -> dict:
        """Runner-only summary read after the episode (not an agent tool, not gated by components).

        `submitted` is the submit() result or None. It is set whether submit() came before or after
        the search finished by budget / no_improvement / format_errors, so the runner must use it
        rather than `finished_reason`, which keeps the first finishing reason.
        """
        return {"best": {"attempt": self.best.attempt, "plan": self.best.plan.key, "score": _r(self.best.score)},
                "budget": self._budget(), "finished": self.finished, "finished_reason": self.finished_reason,
                "submitted": dict(self.submitted) if self.submitted else None}

    def submit(self) -> dict:
        if self.submitted is None:
            self._finish("submitted")
            best = self.best
            if self.submission_path is not None:
                doc = {"kind": "plan", "plan": best.plan.spec, "attempt": best.attempt}
                tmp = self.submission_path.with_name(self.submission_path.name + ".tmp")
                tmp.write_text(json.dumps(doc, ensure_ascii=False), "utf-8")
                os.replace(tmp, self.submission_path)
            self.submitted = {"status": "submitted", "attempt": best.attempt, "plan": best.plan.key}
        return dict(self.submitted)


def jsonl_writer(path: str | Path) -> tuple[Callable[[dict], None], Callable[[], None]]:
    """Append-and-flush writer for attempts.jsonl (survives a killed server)."""
    fh = open(path, "w", encoding="utf-8")

    def write(rec: dict) -> None:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()

    return write, fh.close


def load_records(path: str | Path) -> Iterable[dict]:
    with open(path, encoding="utf-8") as fh:
        for row in fh:
            if row.strip():
                yield json.loads(row)
