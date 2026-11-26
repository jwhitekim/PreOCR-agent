"""smolagents runner: launches `smolagents_child.py` inside the bwrap sandbox.

smolagents 1.26.0 lives in `.tools/venvs/smol` (design 9 실행 환경). Settings are
`config/runners/smolagents.yaml`; pair rows share it.
"""

from __future__ import annotations

from pathlib import Path

from . import task as T
from .agent_base import Episode
from .child_runner import run_child_episode

FRAMEWORK = "smolagents"
CHILD = "smolagents_child.py"


def llm_spec(model: str, cfg: dict) -> dict:
    return {"kind": "openai_compat", "model": model, "temperature": float(cfg["temperature"]),
            "reasoning_effort": cfg["reasoning_effort"][T.model_endpoint(model)],
            "timeout": cfg["llm_timeout_s"], "retries": cfg["llm_retries"]}


def executor_spec(cfg: dict) -> dict:
    ex = cfg["executor"]
    return {"type": ex["type"], "authorized_imports": list(ex["additional_authorized_imports"]),
            "timeout_s": int(ex["timeout_s"])}


def run_episode(td: T.TaskDir, *, aci: bool, model: str, cfg: dict, photo_dir: Path, instruction: str,
                aci_url: str | None, llm: dict | None = None, environ: dict | None = None) -> Episode:
    return run_child_episode(FRAMEWORK, CHILD, td, aci=aci, model=model, cfg=cfg, photo_dir=photo_dir,
                             instruction=instruction, aci_url=aci_url, llm=llm or llm_spec(model, cfg),
                             environ=environ, extra={"executor": executor_spec(cfg)})
