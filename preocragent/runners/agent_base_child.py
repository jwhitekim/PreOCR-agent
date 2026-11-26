"""agent-base episode for one photo; runs INSIDE the bwrap sandbox.

The runner (`agent_base.py`) passes this file's source with `python -I -c` and a
JSON spec argument, so the sandbox needs no repository files. Imports are the
standard library, `agent_base` (editable install, bound read-only) and, for
+ OCR-ACI rows only, `preocragent.aci.client` (only `preocragent/__init__.py`
and `preocragent/aci/` are bound). Rows without OCR-ACI cannot import it.

Wiring follows design 9 「프레임워크별 연결」:
- `PerceptionModule(llm=llm)`; the montage goes into `Observation.images` on
  `observe(1)` only.
- A feedback provider puts the whole previous tool output (success or failure)
  into `FeedbackItem(passed=True, actual=output)`, rendered with
  `FieldMask(show_passed=True)` and `feedback_every_step=True`, because the
  short-term memory keeps only 200 characters of a successful output and the
  built-in failure item only 1500.
- `success` of agent-base is not used to decide submission.
"""

from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

from agent_base import Agent, AgentConfig, FeedbackItem, FeedbackSource, Observation, Task
from agent_base.env.base import Environment, Tool
from agent_base.env.workspace import WorkspaceEnv
from agent_base.feedback.base import FeedbackProvider, FieldMask
from agent_base.feedback.module import FeedbackModule
from agent_base.llm.base import LLM
from agent_base.modules import PerceptionModule


class SubmissionReceived(Exception):
    """Raised by observe() once a submission exists; ends the episode (stop_on_submit)."""

    def __init__(self, steps_done: int):
        super().__init__(f"submission received after {steps_done} steps")
        self.steps_done = steps_done


class LLMCallError(RuntimeError):
    """Model endpoint failure (infrastructure error, design 9 status `error`)."""


def submission_present(task_dir: Path, aci: bool) -> bool:
    return (task_dir / "submission.json").exists() if aci else (task_dir / "out" / "SUBMIT").exists()


class LoggedLLM(LLM):
    """Delegates to the real LLM, logs every request (images counted, not stored)."""

    def __init__(self, inner: LLM, log_path: Path | None):
        super().__init__()
        self.inner = inner
        self.usage = inner.usage
        self.log_path = log_path
        self.n_requests = 0

    def generate(self, system, prompt, *, json_mode=False, images=None, role="default") -> str:
        self.n_requests += 1
        t0 = time.time()
        rec = {"n": self.n_requests, "role": role, "json_mode": json_mode, "n_images": len(images or []),
               "image_bytes": [len(i) for i in images or []], "system": system, "prompt": prompt}
        try:
            out = self.inner.generate(system, prompt, json_mode=json_mode, images=images, role=role)
            rec["response"] = out
            return out
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}"
            raise LLMCallError(str(e)) from e
        finally:
            rec["seconds"] = round(time.time() - t0, 3)
            u = self.usage
            rec["usage_total"] = {"calls": u.calls, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens}
            if self.log_path:
                with self.log_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")


class LastToolOutput(FeedbackProvider):
    """The whole output of the previous tool call, success or failure."""

    source = FeedbackSource.EXTERNAL
    name = "tool_output"

    def collect(self, ctx):
        r = ctx.result
        if r is None:
            return []
        return [FeedbackItem(self.source, self.name, True, actual=r.output)]


def _as_text(x) -> str:
    return x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)


def aci_tools() -> list[Tool]:
    from preocragent.aci import client  # bound only for + OCR-ACI rows

    return [
        Tool("view_photo", "Current best state: per-line OCR text/confidence, allowed tools and levels, budget (JSON)",
             {}, lambda: _as_text(client.view_photo())),
        Tool("try_plan", "Apply a whole preprocessing plan to the original lines, OCR, score, keep or roll back (JSON)",
             {"plan": 'list like [{"tool": "resize", "level": 2}] or string like "resize:2,otsu:2"'},
             lambda plan: _as_text(client.try_plan(plan))),
        Tool("get_history", "Best state and a summary of all attempts (JSON)", {},
             lambda: _as_text(client.get_history())),
        Tool("submit", "Submit the best kept plan; ends the task", {}, lambda: _as_text(client.submit())),
    ]


class PhotoTaskEnv(Environment):
    """Task directory of one photo. Same base tools for both rows; ACI tools added for + OCR-ACI."""

    def __init__(self, task_dir: str | Path, aci: bool, shell_timeout: int = 120, extra_tools=None,
                 max_listing: int = 60, max_text_chars: int = 2000):
        self.root = Path(task_dir)
        self.aci = aci
        self.ws = WorkspaceEnv(self.root, shell_timeout=shell_timeout)
        self.montage = (self.root / "montage.png").read_bytes()
        self._tools = self.ws.tools() + (aci_tools() if aci and extra_tools is None else list(extra_tools or []))
        self.max_listing = max_listing
        self.max_text_chars = max_text_chars
        self.observed: list[int] = []

    def observe(self, step: int) -> Observation:
        if submission_present(self.root, self.aci):
            raise SubmissionReceived(step - 1)
        self.observed.append(step)
        files: dict[str, str] = {}
        paths = sorted(p for p in self.root.rglob("*")
                       if p.is_file() and not any(part.startswith(".") for part in p.relative_to(self.root).parts))
        for p in paths[: self.max_listing]:
            rel = str(p.relative_to(self.root))
            if p.suffix.lower() in {".py", ".txt", ".md", ".json", ".sh", ".csv", ".yaml", ".yml", ".log"}:
                files[rel] = p.read_text(errors="replace")[: self.max_text_chars]
            else:
                files[rel] = f"<binary file, {p.stat().st_size} bytes>"
        content = {"files": files}
        if len(paths) > self.max_listing:
            content["more_files"] = len(paths) - self.max_listing
        return Observation(step=step, content=content, images=[self.montage] if step == 1 else [])

    def tools(self) -> list[Tool]:
        return self._tools


def build_agent(llm: LLM, env: PhotoTaskEnv, max_steps: int, log_dir: str | None) -> Agent:
    feedback = FeedbackModule([LastToolOutput()], mask=FieldMask(show_passed=True))
    cfg = AgentConfig(max_steps=max_steps, feedback_every_step=True, log_dir=log_dir)
    return Agent(llm, env, feedback, perception=PerceptionModule(llm=llm), config=cfg)


def make_llm(spec: dict) -> LLM:
    llm = spec["llm"]
    if llm["kind"] == "scripted":  # tests only
        from agent_base.llm.fake import ScriptedLLM

        return ScriptedLLM(responses=llm["responses"])
    from agent_base.llm.openai_compat import OpenAICompatLLM

    return OpenAICompatLLM(llm["model"], temperature=llm["temperature"], reasoning_effort=llm["reasoning_effort"],
                           timeout=llm["timeout"], retries=llm["retries"])


def run(spec: dict) -> dict:
    """Run one episode and return the summary written to `result.json`."""
    log_dir = Path(spec["log_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    out = {"end": None, "steps": 0, "error": None, "traceback": None}
    llm = env = None
    t0 = time.time()
    try:
        llm = LoggedLLM(make_llm(spec), log_dir / "llm_calls.jsonl")
        env = PhotoTaskEnv(spec["task_dir"], spec["aci"], shell_timeout=spec.get("shell_timeout", 120))
        agent = build_agent(llm, env, spec["max_steps"], str(log_dir))
    except Exception as e:  # endpoint / environment / ACI client setup: infrastructure (design 9 status error)
        out.update(end="runner_error", error=f"setup failed: {type(e).__name__}: {e}",
                   traceback=traceback.format_exc(limit=5))
        agent = None
    try:
        if agent is not None:
            try:
                res = agent.run(Task(id=spec["task_id"], instruction=spec["instruction"]))
                out.update(end="agent_done" if res.success else "max_steps", steps=res.steps)
            except SubmissionReceived as e:
                out.update(end="submitted", steps=e.steps_done)
    except LLMCallError as e:
        out.update(end="llm_error", error=str(e), traceback=traceback.format_exc(limit=5))
    except Exception as e:  # malformed model output, tool wiring errors ...
        out.update(end="agent_exception", error=f"{type(e).__name__}: {e}", traceback=traceback.format_exc(limit=5))
    out["seconds"] = round(time.time() - t0, 3)
    if env is not None:
        out["observed_steps"] = env.observed
        if out["end"] in ("llm_error", "agent_exception"):
            out["steps"] = len(env.observed)  # steps started, the last one incomplete
    if llm is not None:
        out["usage"] = {"calls": llm.usage.calls, "input_tokens": llm.usage.input_tokens,
                        "output_tokens": llm.usage.output_tokens, "by_role": llm.usage.by_role}
        out["llm_requests"] = llm.n_requests
        out["served"] = dict(getattr(llm.inner, "served", {}) or {})
    return out


def main(argv: list[str]) -> int:
    spec = json.loads(argv[1])
    out = run(spec)
    Path(spec["result_path"]).write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
