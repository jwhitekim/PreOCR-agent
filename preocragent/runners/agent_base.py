"""agent-base runner: launches `agent_base_child.py` inside the bwrap sandbox.

agent-base is an editable install of /home/prml/workspace/agent-base in `.venv`
(design 9 실행 환경); no code is copied. The child source is passed with
`python -I -c` so the sandbox needs no repository file except, for + OCR-ACI
rows, `preocragent/__init__.py` and `preocragent/aci/`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import task as T

CHILD_SOURCE = Path(__file__).with_name("agent_base_child.py")
FRAMEWORK = "agent-base"


@dataclass
class Episode:
    end: str | None          # submitted | agent_done | max_steps | llm_error | agent_exception | None (no result)
    timed_out: bool
    turns: int | None
    tokens: dict
    llm_calls: int | None
    wall_time_s: float
    error: str | None = None
    extra: dict = field(default_factory=dict)


def llm_spec(model: str, cfg: dict) -> dict:
    effort = cfg["reasoning_effort"][T.model_endpoint(model)]
    return {"kind": "openai_compat", "model": model, "temperature": float(cfg["temperature"]),
            "reasoning_effort": effort, "timeout": cfg["llm_timeout_s"], "retries": cfg["llm_retries"]}


def run_episode(td: T.TaskDir, *, aci: bool, model: str, cfg: dict, photo_dir: Path, instruction: str,
                aci_url: str | None, llm: dict | None = None, environ: dict | None = None) -> Episode:
    """Run one agent-base episode in the sandbox and read its result."""
    agent_log = Path(photo_dir) / "agent_log"
    agent_log.mkdir(parents=True, exist_ok=True)
    result_path = agent_log / "result.json"
    result_path.unlink(missing_ok=True)
    spec = {"task_dir": str(td.task), "log_dir": str(agent_log), "result_path": str(result_path),
            "task_id": td.task.parent.name, "instruction": instruction, "aci": aci,
            "max_steps": int(cfg["max_steps"]), "shell_timeout": int(cfg["shell_timeout_s"]),
            "llm": llm or llm_spec(model, cfg)}
    env = T.llm_env(model, environ) if (llm or {}).get("kind") != "scripted" else {}
    if aci:
        env["PREOCR_ACI_URL"] = aci_url
    sb = T.SandboxSpec(FRAMEWORK, aci, td.task, agent_log, env)
    py = str(T.FRAMEWORK_ENVS[FRAMEWORK] / "bin/python")
    proc = T.run_sandboxed(sb, [py, "-I", "-c", CHILD_SOURCE.read_text("utf-8"), json.dumps(spec)],
                           timeout=float(cfg["time_limit_s"]))
    res = json.loads(result_path.read_text("utf-8")) if result_path.exists() else {}
    usage = res.get("usage") or (_last_usage(agent_log) if proc.timed_out else {})
    tokens = {"prompt": usage.get("input_tokens"), "completion": usage.get("output_tokens"), "cached_prompt": None}
    error = res.get("error")
    if not res and not proc.timed_out:
        error = f"agent process exited {proc.returncode} without result.json: {proc.stderr[-1500:]}"
    turns = res.get("steps")
    if proc.timed_out and turns is None:
        turns = _count_trajectory_steps(agent_log)
    return Episode(end=res.get("end"), timed_out=proc.timed_out, turns=turns, tokens=tokens,
                   llm_calls=res.get("llm_requests", _count_llm_calls(agent_log) if proc.timed_out else None),
                   wall_time_s=round(proc.seconds, 3), error=error,
                   extra={"returncode": proc.returncode, "observed_steps": res.get("observed_steps"),
                          "served": res.get("served"), "usage_by_role": usage.get("by_role")})


def _last_usage(agent_log: Path) -> dict:
    """Token totals from the last logged request (the child is killed at the time limit)."""
    path = agent_log / "llm_calls.jsonl"
    if not path.exists():
        return {}
    last = None
    for row in path.read_text("utf-8").splitlines():
        if row.strip():
            last = row
    return (json.loads(last).get("usage_total") or {}) if last else {}


def _count_lines(path: Path) -> int | None:
    return sum(1 for _ in path.open()) if path.exists() else None


def _count_trajectory_steps(agent_log: Path) -> int | None:
    traj = list(agent_log.glob("*/trajectory.jsonl"))
    return _count_lines(traj[0]) if traj else None


def _count_llm_calls(agent_log: Path) -> int | None:
    return _count_lines(agent_log / "llm_calls.jsonl")
