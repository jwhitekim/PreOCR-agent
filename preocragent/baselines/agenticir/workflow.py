"""AgenticIR inference workflow, paper A.1 (p17) Algorithms 1-2.

Line-image adaptation: `input_mode="line"` runs the workflow once per line
image; `input_mode="stack"` stacks the photo's lines into one page (as the
DocRes baseline does), runs it once and cuts the result back into lines.
Which one the experiment uses is decided on train (task list W4).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from . import tools as T
from .models import PAPER_EXPERIENCE

ACCEPT = "very low"        # A.1: accept the tool result immediately
PASS = ("very low", "low")  # A.1: low -> PickBest among them, still a success
EXISTS = ("medium", "high", "very high")  # A.1 EVALUATE
LOW_RES_SHORT_SIDE = 128   # not in paper (only "check the resolution", A.2 fn.4), implementation choice
MAX_TOOL_CALLS = 30        # not in paper, implementation choice (paper averages 3.4-4.8 calls, Tab. 14)
GAP = 8


@dataclass
class Candidate:
    image: np.ndarray
    done: tuple[str, ...]  # subtasks applied to reach this image (passed or not)


@dataclass
class Trace:
    events: list[dict[str, Any]] = field(default_factory=list)

    def add(self, kind: str, **kw):
        self.events.append({"event": kind, **kw})


class Budget(Exception):
    pass


class AgenticIR:
    name = "agenticir"

    def __init__(self, vlm, llm, input_mode: str = "stack", experience: str = PAPER_EXPERIENCE,
                 run_tool=T.run_tool, toolbox=T.TOOLBOX, max_tool_calls: int = MAX_TOOL_CALLS):
        if input_mode not in ("stack", "line"):
            raise ValueError(input_mode)
        self.vlm, self.llm, self.input_mode = vlm, llm, input_mode
        self.experience, self.run_tool, self.toolbox = experience, run_tool, toolbox
        self.max_tool_calls = max_tool_calls
        self.traces: dict[str, list[dict]] = {}
        self._log_marks = {"vlm": 0, "llm": 0}

    # --- perception / reflection (DepictQA role) ----------------------------

    def _severity(self, img: np.ndarray, degradation: str) -> str | None:
        if degradation == T.LOW_RES:  # A.2 fn.4: decided by the resolution, not the VLM
            return "high" if min(img.shape[:2]) < LOW_RES_SHORT_SIDE else "very low"
        return self.vlm.severity(img, degradation)

    def evaluate(self, img: np.ndarray, trace: Trace) -> list[str]:
        found = []
        for d in (T.LOW_RES, *T.DEGRADATIONS):
            s = self._severity(img, d)
            trace.add("evaluate", degradation=d, severity=s)
            if s in EXISTS:
                found.append(d)
        return found

    def pick_best(self, cands: list[Candidate], trace: Trace) -> Candidate:
        """A.1: linear scan, pairwise comparison by the VLM."""
        best = cands[0]
        for c in cands[1:]:
            choice = self.vlm.compare(best.image, c.image)
            trace.add("pick_best", a=best.done, b=c.done, choice=choice)
            if choice == "B":  # unreadable answer keeps the current best (implementation choice)
                best = c
        return best

    # --- scheduling (GPT-4 role) --------------------------------------------

    def schedule(self, degradations, agenda, trace: Trace, failed=None) -> list[str]:
        order, raw = self.llm.schedule(degradations, agenda, self.experience, failed)
        if order is None:  # one retry, then keep the agenda order (implementation choice)
            order, raw = self.llm.schedule(degradations, agenda, self.experience, failed)
        valid = order is not None
        order = order or list(agenda)
        if failed and order[0] in failed:  # enforce Tab. 7 rule (implementation choice)
            first = next((t for t in order if t not in failed), order[0])
            order = [first] + [t for t in order if t != first]
        trace.add("reschedule" if failed else "schedule", agenda=list(agenda), order=order, valid_response=valid)
        return order

    # --- execution ----------------------------------------------------------

    def execute(self, cand: Candidate, subtask: str, trace: Trace, state: dict) -> tuple[Candidate, bool]:
        """A.1 Subtask Execution: try tools in turn, reflect on each."""
        degradation = T.DEGRADATION_OF[subtask]
        specs = [t for t in self.toolbox if t.task == subtask]
        outs, lows = [], []
        for spec in specs:
            if state["tool_calls"] >= self.max_tool_calls:
                trace.add("budget", tool_calls=state["tool_calls"])
                break
            state["tool_calls"] += 1
            out = Candidate(self.run_tool(spec, cand.image), cand.done + (subtask,))
            sev = self._severity(out.image, degradation)
            trace.add("tool", subtask=subtask, tool=spec.name, severity=sev, out_shape=list(out.image.shape))
            outs.append(out)
            if sev == ACCEPT:
                return out, True
            if sev in PASS:
                lows.append(out)
        if not outs:
            # no tool ran (none wired for this task, or budget spent): the image is unchanged,
            # so the subtask is not recorded as applied
            trace.add("no_tool", subtask=subtask)
            return Candidate(cand.image, cand.done), False
        if lows:
            return self.pick_best(lows, trace), True
        return self.pick_best(outs, trace), False

    def dfs(self, cand: Candidate, plan: list[str], degradations, trace: Trace, state: dict) -> tuple[Candidate, bool]:
        """Algorithm 2. The node's plan stays whole for the |attempts| check (implementation choice)."""
        if not plan:
            return cand, True
        plan = list(plan)
        attempts, inferiors = [], []
        while True:
            subtask = plan[0]
            out, passed = self.execute(cand, subtask, trace, state)
            trace.add("reflect", subtask=subtask, passed=passed, depth=len(cand.done))
            if passed:
                out, ok = self.dfs(out, plan[1:], degradations, trace, state)
                if ok:
                    return out, True
            attempts.append(subtask)
            inferiors.append(out)
            if len(attempts) != len(plan) and state["tool_calls"] < self.max_tool_calls:
                plan = self.schedule(degradations, plan, trace, failed=attempts)  # rollback + rescheduling
                trace.add("rollback", attempts=list(attempts), plan=plan)
            else:
                return self.pick_best(inferiors, trace), False

    def restore(self, img: np.ndarray, trace: Trace) -> np.ndarray:
        """Algorithm 1."""
        img = img if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        degradations = self.evaluate(img, trace)
        agenda = [T.TASK_OF[d] for d in degradations]
        plan = self.schedule(degradations, agenda, trace) if agenda else []
        cand, state = Candidate(img, ()), {"tool_calls": 0}
        while plan:
            before = cand.done
            cand, ok = self.dfs(cand, plan, degradations, trace, state)
            if ok:
                break
            if cand.done == before:  # nothing could be applied (e.g. no tool for the task): stop
                trace.add("no_progress", plan=plan)
                break
            plan = [t for t in plan if t not in cand.done]  # "the remaining plan for I" (implementation choice)
            trace.add("remaining", plan=plan, done=list(cand.done))
            if state["tool_calls"] >= self.max_tool_calls:
                break
        trace.add("done", applied=list(cand.done), tool_calls=state["tool_calls"])
        return cand.image

    # --- Baseline interface: images only ------------------------------------

    def process(self, photo_id: str, images: list[np.ndarray]) -> list[np.ndarray]:
        bgr = [im if im.ndim == 3 else cv2.cvtColor(im, cv2.COLOR_GRAY2BGR) for im in images]
        if self.input_mode == "line":
            outs = []
            for i, im in enumerate(bgr):
                tr = Trace()
                self.traces[f"{photo_id}#{i}"] = tr.events  # kept even if restore raises
                outs.append(self.restore(im, tr))
            self.last_choice = "line"
            return outs
        page, spans = stack(bgr)
        tr = Trace()
        self.traces[photo_id] = tr.events  # kept even if restore raises
        out = self.restore(page, tr)
        applied = next(e["applied"] for e in tr.events if e["event"] == "done")
        self.last_choice = ",".join(applied) or "none"
        return unstack(out, page.shape, spans)

    def photo_log(self, photo_id: str) -> dict:
        """Trace and VLM/LLM calls made since the previous photo (prompts and responses only,
        no images); handed over once, then dropped from memory."""
        traces = {k: self.traces.pop(k) for k in list(self.traces) if k == photo_id or k.startswith(photo_id + "#")}
        calls = []
        for role, client in (("vlm", self.vlm), ("llm", self.llm)):
            log = getattr(client, "log", None)
            if log is not None:
                calls += log[self._log_marks[role]:]
                self._log_marks[role] = len(log)
        tool_calls = sum(e.get("tool_calls", 0) for t in traces.values() for e in t if e["event"] == "done")
        return {"traces": traces, "model_calls": calls, "n_model_calls": len(calls), "tool_calls": tool_calls}

    def describe(self):
        return {"method": self.name, "reimplementation": True, "input_mode": self.input_mode,
                "vlm": self.vlm.describe(), "llm": self.llm.describe(),
                "experience": "paper B.1 (p21) verbatim" if self.experience == PAPER_EXPERIENCE else "custom",
                "accept": ACCEPT, "pass": list(PASS), "exists": list(EXISTS),
                "low_res_short_side": LOW_RES_SHORT_SIDE, "max_tool_calls": self.max_tool_calls,
                "config": getattr(self, "config", None), "fit": getattr(self, "fit", None),
                **T.provenance()}


def _border_colour(im: np.ndarray) -> np.ndarray:
    edge = np.concatenate([im[0], im[-1], im[:, 0], im[:, -1]])
    return np.median(edge, axis=0).astype(np.uint8)


def stack(images: list[np.ndarray]) -> tuple[np.ndarray, list[tuple[int, int, int]]]:
    """Stack lines into a page; gaps filled with each line's border colour (as DocRes baseline)."""
    width = max(im.shape[1] for im in images)
    rows, spans, y = [], [], 0
    for im in images:
        fill = _border_colour(im)
        pad = np.empty((im.shape[0], width, 3), np.uint8)
        pad[:] = fill
        pad[:, : im.shape[1]] = im
        gap = np.empty((GAP, width, 3), np.uint8)
        gap[:] = fill
        rows += [pad, gap]
        spans.append((y, y + im.shape[0], im.shape[1]))
        y += im.shape[0] + GAP
    return np.vstack(rows), spans


def unstack(page: np.ndarray, in_shape, spans) -> list[np.ndarray]:
    """Cut a (possibly rescaled, e.g. x4 SR) page back into lines."""
    sy, sx = page.shape[0] / in_shape[0], page.shape[1] / in_shape[1]
    return [page[round(a * sy): round(b * sy), : round(w * sx)] for a, b, w in spans]


def from_config(doc: dict) -> AgenticIR:
    """Build from config/baselines/agenticir_<engine>.yaml.

    Only local ollama models are wired; they are stand-ins for the paper's models
    (fine-tuned DepictQA, GPT-4) and must be marked `stand_in: true`. Replacing the
    paper models is a user decision (docs/specs/baselines BaselineAgenticIr).
    """
    from .models import OllamaLlm, OllamaVlm

    for role in ("vlm", "llm"):
        m = doc[role]
        if m.get("backend") != "ollama":
            raise SystemExit(f"agenticir {role}: only backend 'ollama' is wired (got {m.get('backend')!r})")
        if m.get("stand_in") is not True:
            raise SystemExit(f"agenticir {role}: an ollama model is a stand-in; set stand_in: true")
    vlm = OllamaVlm(doc["vlm"]["model"], url=doc["vlm"].get("url", "http://127.0.0.1:11434"))
    llm = OllamaLlm(doc["llm"]["model"], url=doc["llm"].get("url", "http://127.0.0.1:11434"),
                    response_format=doc["llm"].get("response_format", "json_schema"))
    agent = AgenticIR(vlm, llm, input_mode=doc["input_mode"],
                      max_tool_calls=doc.get("max_tool_calls", MAX_TOOL_CALLS))
    agent.config = {k: v for k, v in doc.items() if k != "fit"}
    agent.fit = doc.get("fit", {})
    return agent
