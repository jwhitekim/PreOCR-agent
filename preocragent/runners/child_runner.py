"""Launch a framework child (`child_common.py` + `<framework>_child.py`) in the sandbox.

Shared by the OpenHands and smolagents runners (design 9 실행 구조 3). The
child gets its whole source through `python -I -c`, so no repository file is
bound for rows without OCR-ACI. The child writes `<agent_log>/result.json` and
`<agent_log>/llm_calls.jsonl`; at the time limit the process group is killed and
turns, tokens and request counts are recovered from the request log.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import task as T
from .agent_base import Episode

HERE = Path(__file__).resolve().parent


def child_source(child_file: str) -> str:
    """One source: `from __future__` once on top, then child_common, then the child."""
    parts = [(HERE / f).read_text("utf-8") for f in ("child_common.py", child_file)]
    future = "from __future__ import annotations"
    return future + "\n" + "\n\n".join(p.replace(future, "") for p in parts)


def read_request_log(agent_log: Path) -> list[dict]:
    path = Path(agent_log) / "llm_calls.jsonl"
    if not path.exists():
        return []
    return [json.loads(r) for r in path.read_text("utf-8").splitlines() if r.strip()]


def run_child_episode(framework: str, child_file: str, td: T.TaskDir, *, aci: bool, model: str, cfg: dict,
                      photo_dir: Path, instruction: str, aci_url: str | None, llm: dict,
                      environ: dict | None = None, extra: dict | None = None) -> Episode:
    agent_log = Path(photo_dir) / "agent_log"
    agent_log.mkdir(parents=True, exist_ok=True)
    result_path = agent_log / "result.json"
    result_path.unlink(missing_ok=True)
    spec = {"task_dir": str(td.task), "log_dir": str(agent_log), "result_path": str(result_path),
            "instruction": instruction, "aci": aci, "max_steps": int(cfg["max_steps"]),
            "stop_on_submit": bool(cfg.get("stop_on_submit", True)), "llm": llm,
            "aci_import_root": str(T.REPO) if aci else None, **(extra or {})}
    env = T.llm_env(model, environ) if llm.get("kind") != "scripted" else {}
    if aci:
        env["PREOCR_ACI_URL"] = aci_url
    sb = T.SandboxSpec(framework, aci, td.task, agent_log, env)
    py = str(T.FRAMEWORK_ENVS[framework] / "bin/python")
    proc = T.run_sandboxed(sb, [py, "-I", "-c", child_source(child_file), json.dumps(spec)],
                           timeout=float(cfg["time_limit_s"]))
    res = json.loads(result_path.read_text("utf-8")) if result_path.exists() else {}
    reqs = read_request_log(agent_log)
    usage = res.get("usage")
    if usage is None and reqs:
        usage = reqs[-1].get("usage_total") or {}
    usage = usage or {}
    tokens = {"prompt": usage.get("prompt"), "completion": usage.get("completion"),
              "cached_prompt": usage.get("cached_prompt")}
    error = res.get("error")
    if not res and not proc.timed_out:
        error = f"agent process exited {proc.returncode} without result.json: {proc.stderr[-1500:]}"
    turns = res.get("steps")
    if proc.timed_out and turns is None:
        turns = sum(1 for r in reqs if r.get("role") == "agent") or None
    llm_calls = res.get("llm_requests", len(reqs) if (proc.timed_out or reqs) else None)
    return Episode(end=res.get("end"), timed_out=proc.timed_out, turns=turns, tokens=tokens, llm_calls=llm_calls,
                   wall_time_s=round(proc.seconds, 3), error=error,
                   extra={"returncode": proc.returncode, "images_per_request": [r.get("n_images") for r in reqs],
                          **{k: res[k] for k in ("execution_status", "tools", "final_answer", "tool_images_dropped")
                             if k in res}})
