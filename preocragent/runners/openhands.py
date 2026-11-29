"""OpenHands runner: launches `openhands_child.py` inside the bwrap sandbox.

openhands-sdk 1.63.1 (+ openhands-tools 1.63.1) lives in `.tools/venvs/oh`
(design 9 실행 환경). Settings are `config/runners/openhands.yaml`; pair rows
share it.
"""

from __future__ import annotations

from pathlib import Path

from . import task as T
from .agent_base import Episode
from .child_runner import run_child_episode

FRAMEWORK = "openhands"
CHILD = "openhands_child.py"


def llm_spec(model: str, cfg: dict) -> dict:
    endpoint = T.model_endpoint(model)
    return {"kind": "litellm", "model": model, "temperature": float(cfg["temperature"]),
            "reasoning_effort": cfg["reasoning_effort"][endpoint],
            "capability_overrides": dict((cfg.get("capability_overrides") or {}).get(endpoint) or {}),
            "timeout": cfg["llm_timeout_s"], "retries": cfg["llm_retries"],
            "tool_result_images": cfg.get("tool_result_images", "drop")}


def run_episode(td: T.TaskDir, *, aci: bool, model: str, cfg: dict, photo_dir: Path, instruction: str,
                aci_url: str | None, llm: dict | None = None, environ: dict | None = None) -> Episode:
    return run_child_episode(FRAMEWORK, CHILD, td, aci=aci, model=model, cfg=cfg, photo_dir=photo_dir,
                             instruction=instruction, aci_url=aci_url, llm=llm or llm_spec(model, cfg),
                             environ=environ, extra={"stuck_detection": bool(cfg.get("stuck_detection", True))})
