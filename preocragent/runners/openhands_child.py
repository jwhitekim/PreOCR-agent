"""OpenHands SDK episode for one photo; runs INSIDE the bwrap sandbox.

The runner (`openhands.py`) passes `child_common.py` + this file as one
`python -I -c` source and a JSON spec argument. Imports: the standard library,
openhands-sdk / openhands-tools 1.63.1 (from `.tools/venvs/oh`) and, for
+ OCR-ACI rows only, `preocragent.aci.client` (only `preocragent/__init__.py` and
`preocragent/aci/` are bound). Rows without OCR-ACI cannot import it.

Wiring (design 9 「프레임워크별 연결」, config/runners/openhands.yaml):
- CodeAct agent = the SDK default agent in CLI mode (`get_default_agent(llm,
  cli_mode=True)`: terminal, file_editor, task_tracker, finish; no browser),
  no MCP servers, the same max iterations and temperature as the pair row.
- The montage goes into the first user `Message` as one `ImageContent`. Local
  models need `capability_overrides` (supports_vision, supports_reasoning_effort,
  supports_sampling_params) or the image / thinking-off / temperature are dropped
  (design 9 W0 결과).
- The OCR-ACI instructions are appended to the task text by the runner;
  `AgentContext.system_message_suffix` is not used.
- Images returned by tools (`file_editor view` on an image file) are replaced by a
  text placeholder before each request, so only the task message carries an
  image (design 9 「이미지·피드백 전달」; `tool_result_images: drop`).
- Every request is logged at the `litellm.completion` boundary; a conversation
  callback pauses the run once a submission exists (stop_on_submit).
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import traceback
from pathlib import Path

if "RequestLog" not in globals():  # imported as a module (tests); the runner prepends child_common
    from preocragent.runners.child_common import (  # noqa: F401
        RequestLog, enable_aci_import, read_text_tool_result, submission_present, write_result)

# litellm would otherwise fetch the model price map over the network at import.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
os.environ.setdefault("OPENHANDS_SUPPRESS_BANNER", "1")


def aci_tool_specs():
    """Register the four OCR-ACI tools; return their `Tool` specs (+ OCR-ACI rows only)."""
    from collections.abc import Sequence
    from typing import Any

    from pydantic import Field

    from openhands.sdk import TextContent, Tool, register_tool
    from openhands.sdk.tool import ToolDefinition
    from openhands.sdk.tool.schema import Action, Observation
    from openhands.sdk.tool.tool import ToolAnnotations, ToolExecutor

    from preocragent.aci import client  # bound only for + OCR-ACI rows

    class AciObservation(Observation):
        pass

    class NoArgs(Action):
        pass

    class PlanArgs(Action):
        # Any, not str | list[dict]: the ACI server validates the plan (rejected / invalid_plan ->
        # format_errors guardrail), as on agent-base and smolagents. A narrower type made pydantic
        # reject single dicts, lists of strings and numbers before the server saw them (W1 106 probe).
        plan: Any = Field(
            description='Whole plan: list like [{"tool": "resize", "level": 2}] or string like "resize:2,otsu:2"')

    def executor(fn):
        class Exec(ToolExecutor):
            def __call__(self, action, conversation=None):  # noqa: ANN001
                args = action.model_dump(exclude={"kind"})
                text = read_text_tool_result(fn(**{k: v for k, v in args.items() if k == "plan"}))
                return AciObservation(content=[TextContent(text=text)])

        return Exec()

    defs = [
        ("view_photo", NoArgs, client.view_photo,
         "Current best state: per-line OCR text and confidence, allowed tools and levels, budget. Returns JSON text.",
         True),
        ("try_plan", PlanArgs, client.try_plan,
         "Apply a whole preprocessing plan to the original lines, run OCR, score, keep or roll back. Returns JSON text.",
         False),
        ("get_history", NoArgs, client.get_history,
         "Best state and a summary of all attempts. Returns JSON text.", True),
        ("submit", NoArgs, client.submit, "Submit the best kept plan; ends the task. Returns JSON text.", False),
    ]
    specs = []
    for name, action_type, fn, desc, ro in defs:
        def create(cls, conv_state=None, _a=action_type, _f=fn, _d=desc, _ro=ro, **params) -> Sequence:  # noqa: ANN001
            return [cls(description=_d, action_type=_a, observation_type=AciObservation, executor=executor(_f),
                        annotations=ToolAnnotations(readOnlyHint=_ro, destructiveHint=False,
                                                    idempotentHint=_ro, openWorldHint=False))]

        cls_name = "".join(p.title() for p in name.split("_")) + "Tool"   # -> tool name `name`
        tool_cls = type(cls_name, (ToolDefinition,), {"create": classmethod(create), "__module__": __name__})
        register_tool(name, tool_cls)
        specs.append(Tool(name=name))
    return specs


def _scripted_completion(responses: list[dict]):
    """Test double for `litellm.completion`: canned assistant turns with optional tool calls."""
    from litellm import ModelResponse

    it = iter(enumerate(responses))

    def completion(**kwargs):
        try:
            n, r = next(it)
        except StopIteration:
            raise RuntimeError("scripted LLM ran out of responses") from None
        calls = [{"id": f"call_{i}", "type": "function",
                  "function": {"name": c["name"], "arguments": json.dumps(c.get("arguments", {}))}}
                 for i, c in enumerate(r.get("tool_calls", []))]
        msg = {"role": "assistant", "content": r.get("content", "")}
        if calls:
            msg["tool_calls"] = calls
        return ModelResponse(id=f"scripted-{n}", model=kwargs.get("model", "scripted"),
                             choices=[{"index": 0, "finish_reason": "tool_calls" if calls else "stop",
                                       "message": msg}],
                             usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})

    return completion


def make_llm(spec: dict, log: RequestLog):
    from pydantic import SecretStr

    import openhands.sdk.llm.llm as llm_mod
    from openhands.sdk import LLM

    llm = spec["llm"]
    scripted = llm["kind"] == "scripted"
    inner = _scripted_completion(llm["responses"]) if scripted else llm_mod.litellm_completion
    logged = log.wrap(inner)
    if llm.get("tool_result_images", "drop") == "drop":
        # file_editor `view` returns ImageContent for image files once vision is on; only the
        # task message keeps its image (design 9 이미지·피드백 전달). Filter outside the log.
        logged = log.drop_later_images(logged)
    llm_mod.litellm_completion = logged
    kwargs = dict(model=f"openai/{llm['model']}",
                  base_url="http://127.0.0.1:9/v1" if scripted else os.environ["OPENAI_BASE_URL"],
                  api_key=SecretStr("scripted" if scripted else os.environ.get("OPENAI_API_KEY", "local")),
                  temperature=float(llm["temperature"]), num_retries=int(llm.get("retries", 0)),
                  timeout=llm.get("timeout"), usage_id="agent", native_tool_calling=True,
                  capability_overrides=dict(llm.get("capability_overrides") or {}))
    if llm.get("reasoning_effort") is not None:
        kwargs["reasoning_effort"] = llm["reasoning_effort"]
    return LLM(**kwargs)


def build_agent(spec: dict, llm):
    from openhands.tools.preset.default import get_default_agent

    agent = get_default_agent(llm, cli_mode=True)          # CodeAct tools, browser off
    if spec["aci"]:
        agent = agent.model_copy(update={"tools": list(agent.tools) + aci_tool_specs()})
    if agent.mcp_config:
        raise RuntimeError(f"MCP must be off, got {agent.mcp_config}")
    return agent


def first_message(instruction: str, montage: Path):
    from openhands.sdk import ImageContent, Message, TextContent

    data = base64.b64encode(Path(montage).read_bytes()).decode()
    return Message(role="user", content=[TextContent(text=instruction),
                                         ImageContent(image_urls=[f"data:image/png;base64,{data}"])])


def _count_turns(events) -> int:
    """Agent steps = distinct LLM responses that produced an action or a message."""
    from openhands.sdk.event import ActionEvent, MessageEvent

    ids = {getattr(e, "llm_response_id", None) for e in events
           if isinstance(e, (ActionEvent, MessageEvent)) and getattr(e, "source", None) == "agent"}
    ids.discard(None)
    return len(ids)


def run(spec: dict) -> dict:
    from openhands.sdk import Conversation
    from openhands.sdk.conversation.state import ConversationExecutionStatus as S
    from openhands.sdk.workspace import LocalWorkspace

    task_dir = Path(spec["task_dir"])
    log_dir = Path(spec["log_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)
    log = RequestLog(log_dir / "llm_calls.jsonl")
    out = {"end": None, "steps": 0, "error": None, "traceback": None}
    holder: dict = {}
    t0 = time.time()

    def stop_on_submit(event):
        conv = holder.get("conv")
        if conv is not None and spec.get("stop_on_submit", True) and submission_present(task_dir, spec["aci"]):
            conv.pause()

    conv = None
    try:
        llm = make_llm(spec, log)
        agent = build_agent(spec, llm)
        conv = Conversation(agent=agent, workspace=LocalWorkspace(working_dir=str(task_dir)),
                            persistence_dir=str(log_dir / "conversation"), callbacks=[stop_on_submit],
                            max_iteration_per_run=int(spec["max_steps"]), visualizer=None,
                            stuck_detection=bool(spec.get("stuck_detection", True)))
        holder["conv"] = conv
        conv.send_message(first_message(spec["instruction"], task_dir / "montage.png"))
        try:
            conv.run()
            status = conv.state.execution_status
            codes = [getattr(e, "code", None) for e in conv.state.events]
            out["execution_status"] = str(getattr(status, "value", status))
            if submission_present(task_dir, spec["aci"]):
                out["end"] = "submitted"
            elif status == S.FINISHED:
                out["end"] = "agent_done"
            elif "MaxIterationsReached" in codes:
                out["end"] = "max_steps"
            elif status == S.STUCK:
                out["end"] = "agent_stuck"
            elif log.last_error is not None:
                out.update(end="llm_error", error=log.last_error)
            else:
                out.update(end="agent_exception", error=f"conversation ended with status {out['execution_status']}")
        except Exception as e:  # noqa: BLE001  (ConversationRunError wraps LLM / tool failures)
            if submission_present(task_dir, spec["aci"]):
                out["end"] = "submitted"
            elif log.last_error is not None:
                out.update(end="llm_error", error=log.last_error, traceback=traceback.format_exc(limit=5))
            else:
                out.update(end="agent_exception", error=f"{type(e).__name__}: {e}",
                           traceback=traceback.format_exc(limit=5))
    except Exception as e:  # noqa: BLE001  (endpoint / environment / ACI client setup: infrastructure -> status error)
        out.update(end="runner_error", error=f"setup failed: {type(e).__name__}: {e}",
                   traceback=traceback.format_exc(limit=5))
    out["seconds"] = round(time.time() - t0, 3)
    if conv is not None:
        try:
            out["steps"] = _count_turns(conv.state.events)
            out["tools"] = [t.name for t in conv.agent.tools]
        except Exception:  # noqa: BLE001
            pass
    out["usage"] = dict(log.totals)
    out["llm_requests"] = log.n
    out["tool_images_dropped"] = log.images_dropped
    return out


def main(argv: list[str]) -> int:
    spec = json.loads(argv[1])
    enable_aci_import(spec.get("aci_import_root") if spec["aci"] else None)
    out = run(spec)
    write_result(spec["result_path"], out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
