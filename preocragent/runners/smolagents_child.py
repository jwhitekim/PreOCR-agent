"""smolagents episode for one photo; runs INSIDE the bwrap sandbox.

The runner (`smolagents.py`) passes `child_common.py` + this file as one
`python -I -c` source and a JSON spec argument. Imports: the standard library,
smolagents 1.26.0, PIL (from `.tools/venvs/smol`) and, for + OCR-ACI rows only,
`preocragent.aci.client` (only `preocragent/__init__.py` and `preocragent/aci/`
are bound). Rows without OCR-ACI cannot import it.

Wiring (design 9 「프레임워크별 연결」, config/runners/smolagents.yaml):
- `CodeAgent` with the local Python executor (the sandbox is bwrap), the same
  `max_steps` and temperature as the pair row, no web or MCP tools.
- The montage goes into `agent.run(task, images=[PIL.Image])` once; tool results
  are JSON text only.
- The OCR-ACI instructions are appended to the task text by the runner (same
  channel as agent-base and OpenHands); smolagents' own `instructions=` (system
  prompt) is not used.
- A step callback stops the run once a submission exists (stop_on_submit).
"""

from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

if "RequestLog" not in globals():  # imported as a module (tests); the runner prepends child_common
    from preocragent.runners.child_common import (  # noqa: F401
        RequestLog, enable_aci_import, read_text_tool_result, submission_present, write_result)


def aci_tools():
    """The four OCR-ACI tools as smolagents Tools (+ OCR-ACI rows only)."""
    from smolagents import Tool

    from preocragent.aci import client  # bound only for + OCR-ACI rows

    class ViewPhoto(Tool):
        name = "view_photo"
        description = ("Current best state: per-line OCR text and confidence, allowed tools and levels, "
                       "budget. Returns JSON text.")
        inputs: dict = {}
        output_type = "string"

        def forward(self):
            return read_text_tool_result(client.view_photo())

    class TryPlan(Tool):
        name = "try_plan"
        description = ("Apply a whole preprocessing plan to the original lines, run OCR, score, keep or roll back. "
                       "Returns JSON text.")
        inputs = {"plan": {"type": "any", "description": 'list like [{"tool": "resize", "level": 2}] '
                                                         'or string like "resize:2,otsu:2"'}}
        output_type = "string"

        def forward(self, plan):
            return read_text_tool_result(client.try_plan(plan))

    class GetHistory(Tool):
        name = "get_history"
        description = "Best state and a summary of all attempts. Returns JSON text."
        inputs: dict = {}
        output_type = "string"

        def forward(self):
            return read_text_tool_result(client.get_history())

    class Submit(Tool):
        name = "submit"
        description = "Submit the best kept plan; ends the task. Returns JSON text."
        inputs: dict = {}
        output_type = "string"

        def forward(self):
            return read_text_tool_result(client.submit())

    return [ViewPhoto(), TryPlan(), GetHistory(), Submit()]


def _scripted_create(responses: list[str]):
    """Test double for `client.chat.completions.create` returning canned assistant texts."""
    from openai.types.chat import ChatCompletion

    it = iter(responses)

    def create(**kwargs):
        try:
            text = next(it)
        except StopIteration:
            raise RuntimeError("scripted LLM ran out of responses") from None
        return ChatCompletion.model_validate({
            "id": "scripted", "object": "chat.completion", "created": 0, "model": kwargs.get("model", "scripted"),
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})

    return create


def make_model(spec: dict, log: RequestLog):
    import os

    from smolagents import OpenAIServerModel

    llm = spec["llm"]
    kwargs = {"temperature": float(llm["temperature"])}
    if llm.get("reasoning_effort") is not None:
        kwargs["reasoning_effort"] = llm["reasoning_effort"]  # merged into chat.completions.create
    scripted = llm["kind"] == "scripted"
    model = OpenAIServerModel(
        model_id=llm["model"],
        api_base="http://127.0.0.1:9/v1" if scripted else os.environ["OPENAI_BASE_URL"],
        api_key="scripted" if scripted else os.environ.get("OPENAI_API_KEY", "local"),
        client_kwargs={"timeout": llm.get("timeout"), "max_retries": int(llm.get("retries", 0))},
        **kwargs)
    inner = _scripted_create(llm["responses"]) if scripted else model.client.chat.completions.create
    model.client.chat.completions.create = log.wrap(inner)
    return model


def build_agent(spec: dict, model, step_callbacks=None):
    from smolagents import CodeAgent

    ex = spec["executor"]
    tools = aci_tools() if spec["aci"] else []
    return CodeAgent(tools=tools, model=model, max_steps=int(spec["max_steps"]),
                     executor_type=ex["type"], additional_authorized_imports=list(ex["authorized_imports"]),
                     executor_kwargs={"timeout_seconds": int(ex["timeout_s"])},
                     planning_interval=None, verbosity_level=1, step_callbacks=list(step_callbacks or []))


def run(spec: dict) -> dict:
    from PIL import Image

    task_dir = Path(spec["task_dir"])
    log_dir = Path(spec["log_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    log = RequestLog(log_dir / "llm_calls.jsonl")
    out = {"end": None, "steps": 0, "error": None, "traceback": None}
    agent = None
    t0 = time.time()

    def after_step(step, agent=None):
        # smolagents 1.26.0 copies run(images=...) into every ActionStep.observations_images
        # (agents.py:574) and re-sends it as a new user message each step (memory.py:112).
        # Keep only the task-message copy: the montage is attached once (design 9).
        if getattr(step, "observations_images", None) is not None:
            step.observations_images = None
        if spec.get("stop_on_submit", True) and submission_present(task_dir, spec["aci"]) and agent is not None:
            agent.interrupt()

    try:
        model = make_model(spec, log)
        agent = build_agent(spec, model, [after_step])
        montage = Image.open(task_dir / "montage.png")
        montage.load()
        try:
            res = agent.run(spec["instruction"], images=[montage], return_full_result=True)
            out["end"] = "max_steps" if res.state == "max_steps_error" else "agent_done"
            out["final_answer"] = repr(res.output)[:2000]
        except Exception as e:  # noqa: BLE001
            if submission_present(task_dir, spec["aci"]):
                out["end"] = "submitted"
            elif log.last_error is not None:
                out.update(end="llm_error", error=log.last_error, traceback=traceback.format_exc(limit=5))
            else:
                out.update(end="agent_exception", error=f"{type(e).__name__}: {e}",
                           traceback=traceback.format_exc(limit=5))
        if out["end"] != "submitted" and submission_present(task_dir, spec["aci"]):
            out["end"] = "submitted"
    except Exception as e:  # noqa: BLE001  (endpoint / environment / ACI client setup: infrastructure -> status error)
        out.update(end="runner_error", error=f"setup failed: {type(e).__name__}: {e}",
                   traceback=traceback.format_exc(limit=5))
    out["seconds"] = round(time.time() - t0, 3)
    if agent is not None:
        from smolagents.memory import ActionStep

        # the extra final-answer step smolagents adds after max_steps is not a turn
        out["steps"] = sum(isinstance(s, ActionStep) and s.step_number <= int(spec["max_steps"])
                           for s in agent.memory.steps)
    out["usage"] = dict(log.totals)
    out["llm_requests"] = log.n
    return out


def main(argv: list[str]) -> int:
    spec = json.loads(argv[1])
    enable_aci_import(spec.get("aci_import_root") if spec["aci"] else None)
    out = run(spec)
    write_result(spec["result_path"], out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
