"""Per-photo run API handed to W3 (design 9 실행 구조, 실행 기록, 실행 구분과 재개).

    record = run_photo(condition, model, engine, rep, photo_id, split, out_root)

writes `<out_root>/<condition>/<model_slug>/<engine>/r<rep>/<photo_id>/`
`record.json`, `lines.jsonl` (graded lines only; absent lines are deletions),
`attempts.jsonl` (+ OCR-ACI rows, written by the ACI server), `submission/`
(the collected submission, for re-grading) and `agent_log/` (framework logs).
Failed tasks get a record too. `resume_action` implements the resume rule;
the experiment driver (W3) decides what to call.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import time
import traceback
import uuid
from pathlib import Path

from . import grade as G
from . import task as T

DEFAULT_DATA_ROOT = "data/b-mod"
MAX_RUN_ATTEMPTS = 3          # first run + 2 retries for status `error`
_ENGINES: dict = {}


class ConfigHashMismatch(RuntimeError):
    """Same output path, different config_hash: refuse instead of overwriting."""


def shared_engine(engine: str):
    """One grading OCR instance per process, shared by every condition (contract C3)."""
    if engine not in _ENGINES:
        from ..environment.engines import make_engine

        _ENGINES[engine] = make_engine(engine)
    return _ENGINES[engine]


def _framework_module(framework: str):
    if framework == "agent-base":
        from . import agent_base

        return agent_base
    if framework == "openhands":
        from . import openhands

        return openhands
    if framework == "smolagents":
        from . import smolagents

        return smolagents
    raise NotImplementedError(f"runner for {framework!r} is not implemented yet")


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def _montage_lines() -> int:
    if T.ACI_CONFIG.exists():
        return int((T.load_yaml(T.ACI_CONFIG).get("montage") or {}).get("max_lines", 6))
    return 6


def resume_action(photo_dir: Path, key: dict) -> str:
    """`run` | `skip` | `regrade` | `refuse` for one key (design 9 실행 구분과 재개)."""
    rec = _read_json(Path(photo_dir) / "record.json")
    if rec is None:
        return "run"
    old = rec.get("key", {})
    if any(old.get(k) != key[k] for k in key if k != "config_hash"):
        return "refuse"
    if old.get("config_hash") != key["config_hash"]:
        return "refuse"
    if rec.get("status") == "error":
        return "run" if rec.get("run_attempts", 1) < MAX_RUN_ATTEMPTS else "skip"
    if not (Path(photo_dir) / "lines.jsonl").exists():
        return "regrade"
    return "skip"


def cell_config_hash(condition: str, model: str, engine: str) -> tuple[str, dict]:
    """config_hash of one cell (condition × model × engine) and its inputs (design 9 실행 구분과 재개).

    Photo- and rep-independent. Reads the framework config, task/instruction
    versions and temperature from `config/runners/<framework>.yaml`, the ACI
    config and the judgement signal file from their fixed paths, and the engine
    settings from `engines.engine_settings` (no OCR model is loaded). This is the
    only definition of the hash; `run_photo` uses it too.
    """
    from ..environment.engines import engine_settings

    framework, aci = T.condition_info(condition)
    cfg = T.framework_config(framework)
    inputs = T.config_inputs(
        condition=condition, model=model, engine_settings=engine_settings(engine),
        task_version=int(cfg["task_version"]),
        instructions_version=int(cfg["instructions_version"]) if aci else None,
        signals_path=T.REPO / f"config/judgment/{engine}.yaml", temperature=float(cfg["temperature"]))
    return T.hash_inputs(inputs), inputs


def make_key(condition: str, model: str, engine: str, rep: int, photo_id: str) -> dict:
    chash, _ = cell_config_hash(condition, model, engine)
    return {"condition": condition, "model": model, "engine": engine, "config_hash": chash, "rep": rep,
            "photo_id": photo_id}


def run_photo(condition: str, model: str, engine: str, rep: int, photo_id: str, split: str,
              out_root: str | Path, *, data_root: str | Path = DEFAULT_DATA_ROOT, ocr=None,
              llm: dict | None = None, config_override: dict | None = None, environ: dict | None = None) -> dict:
    """Run one photo task end to end and return its record (also written to record.json).

    `ocr`: grading engine instance (default: one shared instance per process).
    `llm`, `config_override`: tests only (scripted LLM, short limits); they enter config_hash
    through the framework config only when the file changes, so never use them for real runs.
    """
    framework, aci = T.condition_info(condition)
    cfg = {**T.framework_config(framework), **(config_override or {})}
    injected = ocr is not None
    ocr = ocr or shared_engine(engine)
    engine_settings = ocr.settings() if hasattr(ocr, "settings") else {"engine": engine}
    task_version = int(cfg["task_version"])
    instr_version = int(cfg["instructions_version"]) if aci else None
    key = make_key(condition, model, engine, rep, photo_id)
    _, hashed = cell_config_hash(condition, model, engine)
    if not injected and engine_settings != hashed["engine_settings"]:
        raise RuntimeError(f"grading engine settings {engine_settings} differ from the hashed "
                           f"engine_settings {hashed['engine_settings']}")
    # absolute: the sandbox binds agent_log at its original path and runs with cwd=task/
    pdir = T.photo_dir(Path(out_root).resolve(), condition, model, engine, rep, photo_id)
    prev = _read_json(pdir / "record.json")
    if prev and prev.get("key", {}).get("config_hash") != key["config_hash"]:
        raise ConfigHashMismatch(f"{pdir} holds config_hash {prev['key'].get('config_hash')}, "
                                 f"this run is {key['config_hash']}; use a new rep or out_root")
    run_attempts = int(prev.get("run_attempts", 0)) + 1 if prev else 1
    for name in ("agent_log", "submission", "attempts.jsonl", "lines.jsonl", "aci_port", "aci_server.log"):
        p = pdir / name
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink(missing_ok=True)
    pdir.mkdir(parents=True, exist_ok=True)

    lines = T.photo_lines(data_root, split, photo_id)
    line_ids = [l.line_id for l in lines]
    record = {
        "key": key, "split": split, "line_ids": line_ids,
        "date": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "framework": framework, "framework_version": T.framework_version(framework),
        "model_endpoint": T.model_endpoint(model), "engine_settings": engine_settings,
        "status": "error", "run_attempts": run_attempts, "submission": None,
        "turns": None, "tokens": {"prompt": None, "completion": None, "cached_prompt": None},
        "wall_time_s": None, "llm_calls": None, "ocr_calls": {"search": None, "grade": 0},
        "aci": None, "error": None,
        "task_version": task_version, "instructions_version": instr_version,
        "runner": {k: cfg[k] for k in ("max_steps", "time_limit_s", "temperature", "stop_on_submit") if k in cfg},
    }
    run_id = f"{condition}-{T.model_slug(model)}-{engine}-r{rep}-{uuid.uuid4().hex[:8]}"
    td = server = None
    t_start = time.time()
    rows: list[dict] = []
    try:
        td = T.prepare_task(lines, data_root, run_id, montage_lines=_montage_lines())
        record["montage_line_ids"] = td.montage_line_ids
        instruction = T.task_text(task_version, aci, photo_id=photo_id, n_lines=len(lines),
                                  montage_lines=_montage_lines(), max_turns=cfg["max_steps"],
                                  time_limit_min=round(cfg["time_limit_s"] / 60))
        if aci:
            instruction += "\n\n" + T.instructions_text(instr_version)
            server = T.AciServer(td.task, pdir, engine, T.REPO / f"config/judgment/{engine}.yaml", T.ACI_CONFIG)
        (pdir / "agent_log").mkdir(exist_ok=True)
        (pdir / "agent_log" / "instruction.txt").write_text(instruction, "utf-8")
        ep = _framework_module(framework).run_episode(
            td, aci=aci, model=model, cfg=cfg, photo_dir=pdir, instruction=instruction,
            aci_url=server.url if server else None, llm=llm, environ=environ)
        history = None
        if server:
            history = server.post("/run_record")
            record["aci"] = {"best_attempt": (history.get("best") or {}).get("attempt"),
                             "best_score": (history.get("best") or {}).get("score"),
                             "finished_reason": history.get("finished_reason"),
                             "attempts_used": (history.get("budget") or {}).get("attempts_used"),
                             # plan the server recorded at submit(), also when submit() followed an
                             # automatic finish (budget / no_improvement / format_errors); used by regrade
                             "submitted_plan": (history.get("submitted") or {}).get("plan")}
            server.stop()
            server = None
            record["ocr_calls"]["search"] = _search_ocr_calls(pdir / "attempts.jsonl", len(lines))
        _archive_submission(td.task, pdir, aci)
        originals = G.load_originals(data_root, lines)
        sub = G.collect_submission(td.task, aci, line_ids, originals, aci_history=history)
        status = G.decide_status(sub.submitted, timed_out=ep.timed_out, end=ep.end)
        rows = G.grade(sub, lines, originals, ocr)
        record.update(status=status, submission=sub.describe(line_ids), turns=ep.turns, tokens=ep.tokens,
                      wall_time_s=ep.wall_time_s, llm_calls=ep.llm_calls,
                      error=ep.error or sub.error, agent_end=ep.end, agent=ep.extra)
        record["ocr_calls"]["grade"] = len(rows)
    except Exception as e:  # runner / server infrastructure failure
        record.update(status="error", error=f"{type(e).__name__}: {e}", traceback=traceback.format_exc(limit=6))
        rows = []
    finally:
        if server:
            server.stop()
        record["total_time_s"] = round(time.time() - t_start, 3)
        G.write_lines(pdir / "lines.jsonl", rows)
        (pdir / "record.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), "utf-8")
        if td is not None:
            shutil.rmtree(td.root, ignore_errors=True)
    return record


def _search_ocr_calls(attempts: Path, n_lines: int) -> int | None:
    """OCR-running attempts × lines (design 9: ocr_calls.search)."""
    if not attempts.exists():
        return None
    n = 0
    for row in attempts.read_text("utf-8").splitlines():
        if row.strip() and json.loads(row).get("status") in ("kept", "rolled_back"):
            n += 1
    return n * n_lines


def _archive_submission(task: Path, pdir: Path, aci: bool) -> None:
    """Keep the raw submission outside /tmp so a record can be re-graded without rerunning the agent."""
    dst = pdir / "submission"
    dst.mkdir(exist_ok=True)
    if aci and (task / "submission.json").exists():
        shutil.copyfile(task / "submission.json", dst / "submission.json")
    if not aci and (task / "out").is_dir():
        shutil.copytree(task / "out", dst / "out", dirs_exist_ok=True)


def regrade_photo(photo_dir: str | Path, *, data_root: str | Path = DEFAULT_DATA_ROOT, ocr=None) -> dict:
    """Grade the archived submission again (record without lines.jsonl)."""
    pdir = Path(photo_dir)
    rec = json.loads((pdir / "record.json").read_text("utf-8"))
    key = rec["key"]
    _, aci = T.condition_info(key["condition"])
    ocr = ocr or shared_engine(key["engine"])
    lines = T.photo_lines(data_root, rec["split"], key["photo_id"])
    originals = G.load_originals(data_root, lines)
    aci_rec = rec.get("aci") or {}
    history = ({"submitted": {"plan": aci_rec["submitted_plan"]} if aci_rec.get("submitted_plan") else None}
               if aci else None)
    sub = G.collect_submission(pdir / "submission", aci, [l.line_id for l in lines], originals, aci_history=history)
    if rec["status"] == "submitted" and not sub.submitted:
        raise RuntimeError(f"{pdir}: record says submitted but the archived submission is gone ({sub.error})")
    rows = G.grade(sub, lines, originals, ocr) if rec["status"] == "submitted" else []
    G.write_lines(pdir / "lines.jsonl", rows)
    rec["ocr_calls"]["grade"] = len(rows)
    (pdir / "record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), "utf-8")
    return rec
