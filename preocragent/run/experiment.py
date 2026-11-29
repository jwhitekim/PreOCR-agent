"""Experiment matrix, resume and analysis (design 6 and 9).

    python -m preocragent experiment photos   --split valid --max-photos 200 --seed 0 --out config/experiments/valid200_seed0.txt
    python -m preocragent experiment run      --manifest config/experiments/main.yaml [--dry-run]
    python -m preocragent experiment report   --manifest config/experiments/main.yaml
    python -m preocragent experiment failures --manifest config/experiments/main.yaml
    python -m preocragent experiment rq2      --manifest config/experiments/main.yaml

Every row of the main table uses the same photo list (`photos` in the
manifest, one photo_id per line). Agent conditions write one directory per
photo, `<out>/<condition>/<model_slug>/<engine>/r<rep>/<photo_id>/`, holding
the runner's `record.json` and `lines.jsonl` (design 9 "실행 기록"). A photo is
resumed by its record key (condition, model, engine, config_hash, rep,
photo_id), never by the mere existence of an output file. A condition may run
on a planned subset of the list (`photos: <name>` -> `photo_subsets`, e.g. the
valid50 list for OpenHands/smolagents, 2026-11-26); its rows are scored and
paired on those photos, and the report adds a table of every row on that
subset. A model with `run: false` stays in the matrix but is neither run nor
reported (extra gateway models until their number is decided). Comparison methods
are read from `<baselines.out>/<method>/<engine>/` (W4, run_baseline format).

Aggregation always starts from the reference lines of the photo list (B-MOD
ground truth, evaluation side only). Photos without a record and lines missing
from `lines.jsonl` are scored as empty predictions (contract C6), and the
submission rate is divided by the number of listed photos. All settings
(judgement signals, baseline fits, task text, instructions, runner configs)
must already be fixed on train; nothing here writes to config/ except the
`photos` command.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Protocol

import numpy as np
import yaml

from ..agent import signals as sig
from ..environment import bmod
from . import calibrate
from .metrics import score_corpus, score_line

DIFFS = (*bmod.DIFFICULTIES, "all")
CONDITIONS = ("agentbase", "agentbase_aci", "openhands", "openhands_aci", "smolagents", "smolagents_aci")
FRAMEWORKS = ("agent-base", "openhands", "smolagents")
BASELINE_METHODS = ("none", "fixed", "bui", "docres", "agenticir", "oracle")
STATUSES = ("submitted", "not_submitted", "turn_limit", "time_limit", "error")
KEY_FIELDS = ("condition", "model", "engine", "config_hash", "rep", "photo_id")
MAX_RUN_ATTEMPTS = 3  # first run + 2 retries of infrastructure errors (design 9)

LABELS = {
    "none": "No preprocessing", "fixed": "Fixed pipeline", "bui": "Bui et al.", "docres": "DocRes",
    "agenticir": "AgenticIR (re-implementation)", "oracle": "Oracle (uses ground truth)",
    "agentbase": "agent-base agent (no ACI)", "agentbase_aci": "agent-base agent + OCR-ACI (proposed)",
    "openhands": "OpenHands (generalization check)", "openhands_aci": "OpenHands + OCR-ACI (generalization check)",
    "smolagents": "smolagents (generalization check)", "smolagents_aci": "smolagents + OCR-ACI (generalization check)",
}


# --- photo list ----------------------------------------------------------

def select_photo_ids(root: str | Path, split: str, max_photos: int | None, seed: int) -> list[str]:
    """Photo IDs in `select_photos` order (sorted, as select_photos returns them)."""
    lines = bmod.select_photos(bmod.load_split(root, split), max_photos, seed)
    return list(dict.fromkeys(l.photo_id for l in lines))


def write_photo_list(path: str | Path, photo_ids: list[str]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("".join(f"{p}\n" for p in photo_ids), "utf-8")


def read_photo_list(path: str | Path) -> list[str]:
    ids = [r.strip() for r in Path(path).read_text("utf-8").splitlines() if r.strip()]
    if len(ids) != len(set(ids)):
        raise SystemExit(f"{path}: duplicate photo IDs")
    return ids


def check_photo_list(manifest: dict, photos: list[str]) -> None:
    """The list file must be exactly what select_photos gives for the manifest's selection."""
    sel = manifest.get("photo_selection")
    if not sel:
        return
    expected = select_photo_ids(manifest["root"], manifest["split"], sel["max_photos"], sel["seed"])
    if expected != photos:
        raise SystemExit(f"{manifest['photos']} differs from select_photos({manifest['split']}, "
                         f"max_photos={sel['max_photos']}, seed={sel['seed']})")


def reference_lines(root: str | Path, split: str, photos: list[str]) -> dict[str, list[bmod.Line]]:
    """Every line (line_id, difficulty, ground truth) of the listed photos, by photo, line IDs ascending."""
    groups = bmod.group_by_photo(bmod.load_split(root, split))
    missing = [p for p in photos if p not in groups]
    if missing:
        raise SystemExit(f"{len(missing)} listed photos are not in split {split!r}, e.g. {missing[0]}")
    out = {p: sorted(groups[p], key=lambda l: l.line_id) for p in photos}
    if any(l.text is None for g in out.values() for l in g):
        raise SystemExit(f"split {split!r} has no ground truth; use the evaluation server")
    return out


# --- manifest ------------------------------------------------------------

def load_manifest(path: str | Path) -> dict:
    m = yaml.safe_load(Path(path).read_text("utf-8"))
    m.setdefault("root", "data/b-mod")
    m.setdefault("reps", [0])
    m.setdefault("conditions", [])
    m.setdefault("baselines", {})
    m.setdefault("comparisons", [])
    m.setdefault("reference", "none")
    m.setdefault("photo_subsets", {})
    for c in m["conditions"]:
        if c["framework"] not in FRAMEWORKS:
            raise SystemExit(f"condition {c['name']}: unknown framework {c['framework']!r}")
        if c.get("photos") is not None and c["photos"] not in m["photo_subsets"]:
            raise SystemExit(f"condition {c['name']}: photo subset {c['photos']!r} is not in photo_subsets")
    for meth in [*m["baselines"].get("methods", []), *m["baselines"].get("upper_bound", [])]:
        if meth not in BASELINE_METHODS:
            raise SystemExit(f"unknown baseline method {meth!r}")
    return m


def subset_photo_ids(manifest: dict, name: str) -> list[str]:
    return read_photo_list(manifest["photo_subsets"][name]["photos"])


def check_photo_subsets(manifest: dict, photos: list[str]) -> None:
    """Each planned subset (e.g. valid50 for OpenHands/smolagents, 2026-11-26) must be exactly
    select_photos(split, max_photos=k, seed) and lie inside the common photo list, so its rows
    are photo-paired with every main-table row on the same photos."""
    for name, spec in manifest.get("photo_subsets", {}).items():
        ids = subset_photo_ids(manifest, name)
        sel = spec["selection"]
        expected = select_photo_ids(manifest["root"], manifest["split"], sel["max_photos"], sel["seed"])
        if ids != expected:
            raise SystemExit(f"photo subset {name}: {spec['photos']} differs from select_photos("
                             f"{manifest['split']}, max_photos={sel['max_photos']}, seed={sel['seed']})")
        outside = set(ids) - set(photos)
        if outside:
            raise SystemExit(f"photo subset {name}: {len(outside)} photos are not in {manifest['photos']}")


def model_slug(model_id: str) -> str:
    return model_id.replace("/", "-").replace(":", "-")


def photo_dir(out: str | Path, condition: str, model_id: str, engine: str, rep: int, photo_id: str) -> Path:
    return Path(out) / condition / model_slug(model_id) / engine / f"r{rep}" / photo_id


@dataclass(frozen=True)
class Cell:
    """One condition x model x engine x rep: a column of photo tasks."""

    condition: str
    framework: str
    aci: bool
    model: dict  # {"id": ..., "endpoint": "local" | "gateway", ...}; id None = not decided yet
    engine: str
    rep: int
    components: dict | None = None  # ACI component toggles (ablations only)
    ablation: str | None = None  # ablation label, e.g. "C-feedback"
    photo_subset: str | None = None  # name in manifest["photo_subsets"]; None = the whole photo list

    @property
    def enabled(self) -> bool:
        """Models with `run: false` stay in the matrix but are not run or reported."""
        return bool(self.model.get("run", True))

    @property
    def model_id(self) -> str | None:
        return self.model.get("id")

    @property
    def run_id(self) -> str:
        return f"{self.condition}__{model_slug(self.model_id or 'unset')}__{self.engine}__r{self.rep}"


def _models(manifest: dict, roles: list[str], main_override: str | None) -> list[dict]:
    out = []
    for role in roles:
        spec = manifest["models"][role]
        for mdl in spec if isinstance(spec, list) else [spec]:
            mdl = dict(mdl)
            if role == "main" and main_override:
                mdl["id"] = main_override
            out.append(mdl)
    return out


def expand_cells(manifest: dict, main_model: str | None = None) -> list[Cell]:
    """Main-table cells; ablations are only expanded when the manifest enables them."""
    cells = []
    for rep in manifest["reps"]:
        for c in manifest["conditions"]:
            for mdl in _models(manifest, c["models"], main_model):
                cells.append(Cell(c["name"], c["framework"], bool(c["aci"]), mdl, manifest["engine"], rep,
                                  photo_subset=c.get("photos")))
        abl = manifest.get("ablations") or {}
        if abl.get("run"):
            base = next(c for c in manifest["conditions"] if c["name"] == abl["base"])
            for v in abl.get("variants", []):
                if not v.get("name"):
                    raise SystemExit(f"ablation {v['label']}: condition name is set at the ablation stage")
                for mdl in _models(manifest, base["models"][:1], main_model):
                    cells.append(Cell(v["name"], base["framework"], True, mdl, manifest["engine"], rep,
                                      dict(v["components"]), v["label"]))
    return cells


def cell_refs(manifest: dict, cell: Cell, refs: dict[str, list[bmod.Line]]) -> dict[str, list[bmod.Line]]:
    """Reference lines of the photos this cell runs on (its subset, in list order)."""
    if not cell.photo_subset:
        return refs
    return {p: refs[p] for p in subset_photo_ids(manifest, cell.photo_subset)}


# --- run identifier ------------------------------------------------------

def _md5(path: str | Path) -> str:
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def framework_version(framework: str) -> str:
    """agent-base commit SHA, or the package version inside the framework's own environment."""
    if framework == "agent-base":
        return subprocess.run(["git", "-C", "/home/prml/workspace/agent-base", "rev-parse", "--short", "HEAD"],
                              check=True, capture_output=True, text=True).stdout.strip()
    py, pkg = {"openhands": (".tools/venvs/oh/bin/python", "openhands-sdk"),
               "smolagents": (".tools/venvs/smol/bin/python", "smolagents")}[framework]
    return subprocess.run([py, "-c", f"import importlib.metadata as m; print(m.version({pkg!r}))"],
                          check=True, capture_output=True, text=True).stdout.strip()


def hash_inputs(manifest: dict, cell: Cell, version_of: Callable[[str], str] = framework_version,
                engine_settings_of: Callable[[str], dict] | None = None) -> dict:
    """The fields design 9 lists for config_hash. Raises FileNotFoundError if a fixed file is missing."""
    if engine_settings_of is None:
        from ..environment.engines import engine_settings as engine_settings_of
    fw_cfg_path = Path(manifest["frameworks"][cell.framework]["config"])
    fw_cfg_text = fw_cfg_path.read_text("utf-8")
    fw_cfg = yaml.safe_load(fw_cfg_text) or {}
    d = {
        "task_version": Path(manifest["task"]).stem,
        "framework": cell.framework,
        "framework_version": version_of(cell.framework),
        "framework_config": fw_cfg_text,
        "judgment_md5": _md5(manifest["judgment"]),
        "engine_settings": engine_settings_of(cell.engine),
        "model": cell.model_id,
        "temperature": cell.model.get("temperature", fw_cfg.get("temperature")),
    }
    if not Path(manifest["task"]).exists():
        raise FileNotFoundError(manifest["task"])
    if cell.aci:
        inst = Path(manifest["aci"]["instructions"])
        if not inst.exists():
            raise FileNotFoundError(inst)
        d["instructions_version"] = inst.stem
        d["aci_config"] = Path(manifest["aci"]["config"]).read_text("utf-8")
    # every row's montage uses montage.max_lines, so it enters rows without ACI too
    aci_cfg = yaml.safe_load(Path(manifest["aci"]["config"]).read_text("utf-8")) or {}
    d["montage_max_lines"] = int((aci_cfg.get("montage") or {}).get("max_lines", 6))
    if cell.components is not None:
        d["components"] = cell.components
    return d


def config_hash(inputs: dict) -> str:
    return hashlib.sha256(json.dumps(inputs, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


# --- runner interface (W2) -----------------------------------------------

@dataclass(frozen=True)
class PhotoTask:
    """Everything a runner needs for one photo. Ground truth is deliberately absent."""

    key: dict  # the six KEY_FIELDS; the runner copies it into record.json unchanged
    run_id: str
    framework: str
    aci: bool
    model: dict
    split: str
    root: str
    line_ids: list[str]  # all lines of the photo, ascending
    photo_dir: Path
    run_attempts: int  # 1 on the first run, +1 per retry; written to record.json
    paths: dict  # task, instructions (ACI), framework_config, aci_config (ACI), judgment
    hash_inputs: dict
    components: dict | None = None


class Runner(Protocol):
    def run_photo(self, task: PhotoTask) -> None:
        """Run the agent and grade: write photo_dir/record.json and lines.jsonl (also on failure)."""

    def grade_photo(self, task: PhotoTask) -> None:
        """Re-grade a finished non-error record from the kept submission; write lines.jsonl only."""


class RunnerRefused(RuntimeError):
    """The runner refused a photo because its path holds a record of another config_hash."""


class FunctionRunner:
    """Adapter from PhotoTask to W2's function API (`preocragent/runners/run.py`).

    run_fn(condition, model, engine, rep, photo_id, split, out_root, *, data_root)
    regrade_fn(photo_dir, *, data_root)
    `refused`: the runner's exception types meaning "other config_hash at this path"
    (W2 `ConfigHashMismatch`); they are re-raised as RunnerRefused and never overwritten.
    """

    def __init__(self, run_fn: Callable, regrade_fn: Callable, out_root: str | Path,
                 refused: tuple[type[BaseException], ...] = ()):
        self.run_fn, self.regrade_fn, self.out_root, self.refused = run_fn, regrade_fn, str(out_root), refused

    def run_photo(self, task: PhotoTask) -> None:
        k = task.key
        try:
            self.run_fn(k["condition"], k["model"], k["engine"], k["rep"], k["photo_id"], task.split,
                        self.out_root, data_root=task.root)
        except self.refused as e:
            raise RunnerRefused(str(e)) from e

    def grade_photo(self, task: PhotoTask) -> None:
        self.regrade_fn(task.photo_dir, data_root=task.root)


RUNNER_MODULES = {"agent-base": "agent_base", "openhands": "openhands", "smolagents": "smolagents"}


def resolve_runners(manifest: dict) -> dict[str, Runner]:
    """W2 runners for every framework whose runner module exists (design 9 `preocragent/runners/`).

    Frameworks without a module get no runner; their cells report "blocked: no runner"
    and the other cells still run.
    """
    import importlib.util

    from ..runners.run import ConfigHashMismatch, regrade_photo, run_photo

    out = {}
    for fw, mod in RUNNER_MODULES.items():
        if importlib.util.find_spec(f"preocragent.runners.{mod}") is not None:
            out[fw] = FunctionRunner(run_photo, regrade_photo, manifest["out"], refused=(ConfigHashMismatch,))
    return out


HashOf = Callable[[dict, "Cell"], tuple[str, dict]]


def default_hash_of(version_of: Callable[[str], str] = None, engine_settings_of=None) -> HashOf:
    """Manifest-file hash, kept only for unit tests of the resume logic. Real runs use
    `runner_hash_of` (W2 `cell_config_hash`, the single definition of config_hash)."""
    def f(manifest: dict, cell: "Cell") -> tuple[str, dict]:
        inputs = hash_inputs(manifest, cell, version_of or framework_version, engine_settings_of)
        return config_hash(inputs), inputs
    return f


class ManifestMismatch(ValueError):
    """The manifest names input files the runner does not read (the cell is refused)."""


def runner_input_paths(framework: str, aci: bool, engine: str) -> dict[str, Path]:
    """Files W2 `run_photo` / `cell_config_hash` actually read for one cell.

    The runner ignores the manifest paths: it reads `config/runners/<framework>.yaml`,
    the task and instructions files of the versions named there, `config/aci/default.yaml`
    and `config/judgment/<engine>.yaml` (runners/run.py, runners/task.py). Keys match
    `_task_paths`. Raises FileNotFoundError when the framework config is missing.
    """
    from ..runners import task as T

    cfg = T.framework_config(framework)
    p = {"task": T.task_prompt_path(int(cfg["task_version"])),
         "framework_config": T.FRAMEWORK_CONFIG[framework],
         "judgment": T.REPO / f"config/judgment/{engine}.yaml"}  # same expression as runners/run.py
    if aci:
        p.update(instructions=T.instructions_path(int(cfg["instructions_version"])), aci_config=T.ACI_CONFIG)
    return p


def check_manifest_paths(manifest: dict, cell: "Cell",
                         paths_of: Callable[[str, bool, str], dict] = runner_input_paths) -> None:
    """Refuse a cell whose manifest input files are not the files the runner reads.

    Compares resolved paths (manifest paths are relative to the working directory) for
    task, instructions and aci config (+ OCR-ACI rows), judgment and framework config.
    A different path is refused even when the content happens to be equal: the record
    and its config_hash must describe the files named in the manifest.
    """
    want = paths_of(cell.framework, cell.aci, cell.engine)
    have = _task_paths(manifest, cell)
    bad = [f"{k}: manifest {have.get(k)} but runner reads {Path(v).resolve()}"
           for k, v in want.items() if have.get(k) is None or Path(have[k]).resolve() != Path(v).resolve()]
    if bad:
        raise ManifestMismatch("; ".join(bad))


def runner_hash_of(cell_hash: Callable | None = None,
                   paths_of: Callable[[str, bool, str], dict] | None = runner_input_paths) -> HashOf:
    """config_hash from W2's `cell_config_hash(condition, model, engine)`.

    First checks that every manifest input path (task, instructions, aci config, judgment,
    framework config) is the file the runner reads (`paths_of`, None = skip; tests with a
    fake `cell_hash` only), then that the task/instructions versions agree, so the manifest
    cannot describe a different run than the one recorded. Raises ManifestMismatch on a
    difference and FileNotFoundError when the framework config does not exist yet (cell blocked).
    """
    if cell_hash is None:
        from ..runners.run import cell_config_hash as cell_hash

    def f(manifest: dict, cell: "Cell") -> tuple[str, dict]:
        if paths_of is not None:
            check_manifest_paths(manifest, cell, paths_of)
        h, inputs = cell_hash(cell.condition, cell.model_id, cell.engine)
        want = {"task_version": Path(manifest["task"]).stem}
        if cell.aci:
            want["instructions_version"] = Path(manifest["aci"]["instructions"]).stem
        for k, stem in want.items():
            if inputs.get(k) is not None and stem.rsplit("_v", 1)[-1] != str(inputs[k]):
                raise ValueError(f"manifest {k} {stem} != runner config {inputs[k]}")
        return h, inputs
    return f


def read_record(pdir: Path) -> dict | None:
    p = pdir / "record.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else None


def resume_action(pdir: Path, key: dict) -> tuple[str, int]:
    """(action, run_attempts for the next run) from the record at pdir.

    run: no record, or an error record with fewer than MAX_RUN_ATTEMPTS runs
    skip: finished (non-error) record with lines.jsonl
    regrade: non-error record without lines.jsonl (grade only, do not rerun the agent)
    final_error: error after MAX_RUN_ATTEMPTS runs
    refuse: a record for a different key (e.g. config_hash) or an unreadable record
    """
    try:
        rec = read_record(pdir)
    except (json.JSONDecodeError, OSError):
        return "refuse", 0
    if rec is None:
        return "run", 1
    rk = rec.get("key") or {}
    if any(rk.get(k) != key[k] for k in KEY_FIELDS):
        return "refuse", 0
    n = int(rec.get("run_attempts") or 1)
    if rec.get("status") == "error":
        return ("run", n + 1) if n < MAX_RUN_ATTEMPTS else ("final_error", n)
    if not (pdir / "lines.jsonl").exists():
        return "regrade", n
    return "skip", n


def _write_json_atomic(path: Path, obj: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False), "utf-8")
    os.replace(tmp, path)


def write_error_record(task: PhotoTask, message: str) -> bool:
    """Used only when the runner itself could not leave a record for this attempt.

    Never overwrites a record of another key (e.g. the runner refused because of a
    different config_hash); returns False in that case.
    """
    try:
        old = read_record(task.photo_dir)
    except (json.JSONDecodeError, OSError):
        old = None
    if old is not None and any((old.get("key") or {}).get(k) != task.key[k] for k in KEY_FIELDS):
        return False
    task.photo_dir.mkdir(parents=True, exist_ok=True)
    _write_json_atomic(task.photo_dir / "record.json", {
        "key": task.key, "split": task.split, "line_ids": task.line_ids,
        "date": datetime.now().astimezone().isoformat(timespec="seconds"),
        "framework": task.framework, "framework_version": task.hash_inputs.get("framework_version"),
        "model_endpoint": task.model.get("endpoint"), "engine_settings": task.hash_inputs.get("engine_settings"),
        "status": "error", "run_attempts": task.run_attempts, "submission": None,
        "turns": None, "tokens": None, "wall_time_s": None, "llm_calls": None, "ocr_calls": None,
        "aci": None, "error": message, "written_by": "experiment",
    })
    return True


def _task_paths(manifest: dict, cell: Cell) -> dict:
    p = {"task": manifest["task"], "framework_config": manifest["frameworks"][cell.framework]["config"],
         "judgment": manifest["judgment"]}
    if cell.aci:
        p.update(instructions=manifest["aci"]["instructions"], aci_config=manifest["aci"]["config"])
    return p


def run_cell(manifest: dict, cell: Cell, refs: dict[str, list[bmod.Line]], runner: Runner | None,
             dry_run: bool = False, version_of: Callable[[str], str] = framework_version,
             engine_settings_of: Callable[[str], dict] | None = None, hash_of: HashOf | None = None) -> dict:
    """Run or resume every listed photo of one cell. Returns action counts and a status line."""
    if not cell.model_id:
        return {"status": "pending: model not chosen yet (design 7, train pilot)"}
    if not cell.enabled:
        return {"status": "disabled: run: false for this model in the manifest"}
    refs = cell_refs(manifest, cell, refs)
    hash_of = hash_of or default_hash_of(version_of, engine_settings_of)
    try:
        h, inputs = hash_of(manifest, cell)
    except ManifestMismatch as e:  # never run what the manifest does not describe (dry-run too)
        return {"status": f"refused: manifest input files differ from the files the runner reads ({e})"}
    except (FileNotFoundError, KeyError, ValueError, subprocess.CalledProcessError) as e:
        return {"status": f"blocked: run settings not available ({type(e).__name__}: {e})"}
    tasks, actions = [], Counter()
    for pid, lines in refs.items():
        pdir = photo_dir(manifest["out"], cell.condition, cell.model_id, cell.engine, cell.rep, pid)
        key = {"condition": cell.condition, "model": cell.model_id, "engine": cell.engine,
               "config_hash": h, "rep": cell.rep, "photo_id": pid}
        action, n = resume_action(pdir, key)
        actions[action] += 1
        tasks.append((action, PhotoTask(key, cell.run_id, cell.framework, cell.aci, dict(cell.model),
                                        manifest["split"], str(manifest["root"]), [l.line_id for l in lines],
                                        pdir, n, _task_paths(manifest, cell), inputs, cell.components)))
    if actions["refuse"]:
        return {"status": f"refused: {actions['refuse']} photo dirs hold records of another key/config_hash "
                          f"(expected {h}); choose a new rep or output root", "config_hash": h, **actions}
    if dry_run:
        return {"status": "dry-run", "config_hash": h, **actions}
    if runner is None and (actions["run"] or actions["regrade"]):
        return {"status": f"blocked: no runner connected for {cell.framework} (W2)", "config_hash": h, **actions}
    done = Counter()
    for action, task in tasks:
        if action == "run":
            try:
                runner.run_photo(task)
            except RunnerRefused:  # other config_hash at this path: never overwrite
                done["refused_by_runner"] += 1
                continue
            except NotImplementedError as e:  # framework runner not wired yet: block this cell only
                return {"status": f"blocked: runner for {cell.framework} not implemented ({e})",
                        "config_hash": h, **actions, **done}
            except Exception as e:  # infrastructure failure: keep it as an error record, go on
                if not write_error_record(task, f"{type(e).__name__}: {e}"):
                    done["refused_by_runner"] += 1
                    continue
            rec = read_record(task.photo_dir)
            if rec is None or rec.get("run_attempts") != task.run_attempts:
                if not write_error_record(task, "runner left no record for this attempt"):
                    done["refused_by_runner"] += 1
                    continue
                rec = read_record(task.photo_dir)
            done["ran"] += 1
            done[f"status_{rec.get('status')}"] += 1
        elif action == "regrade":
            runner.grade_photo(task)
            done["regraded"] += 1
    return {"status": "ok", "config_hash": h, **actions, **done}


def baseline_dir(manifest: dict, method: str) -> Path:
    return Path(manifest["baselines"]["out"]) / method / manifest["engine"]


def baseline_photos(out: Path) -> set[str] | None:
    p = out / "lines.jsonl"
    if not (out / "metrics.json").exists() or not p.exists():
        return None
    return {json.loads(r)["photo_id"] for r in p.read_text("utf-8").splitlines() if r.strip()}


def baseline_failed_photos(out: Path) -> set[str]:
    """Photos run_baseline left out of lines.jsonl because their processing raised
    (meta.failed_photos, resumable methods such as AgenticIR). They count as run, scored as missing (C6)."""
    p = out / "metrics.json"
    if not p.exists():
        return set()
    return set((json.loads(p.read_text("utf-8")).get("meta") or {}).get("failed_photos") or {})


def run_baseline_method(manifest: dict, method: str, photos: list[str], run_fn=None, dry_run=False) -> str:
    """Run one comparison method into its output path.

    Output covering exactly the listed photos is skipped. Output whose scored photos plus
    meta.failed_photos equal the listed photos is run again into the same path, so run_baseline
    reuses the finished photo records and retries only the failed photos. Any other existing
    photo set is refused and not overwritten."""
    out = baseline_dir(manifest, method)
    have = baseline_photos(out)
    retry = set()
    if have is not None:
        failed = baseline_failed_photos(out) - have
        if not failed and have == set(photos):
            return "skipped (complete)"
        if not failed or have | failed != set(photos):
            return f"refused: existing output covers {len(have)} other/partial photos; not overwritten"
        retry = failed
    if dry_run:
        return f"dry-run: would retry {len(retry)} failed photos" if retry else "dry-run: would run"
    if run_fn is None:
        from .run_baseline import cmd_run as run_fn
    sel = manifest["photo_selection"]
    ns = argparse.Namespace(method=method, root=str(manifest["root"]), split=manifest["split"],
                            engine=manifest["engine"], max_photos=sel["max_photos"], seed=sel["seed"], out=str(out))
    try:
        run_fn(ns)
    except (SystemExit, Exception) as e:  # keep going; report what could not run
        return f"failed: {e if isinstance(e, SystemExit) else f'{type(e).__name__}: {e}'}"
    left = baseline_failed_photos(out)
    status = f"ok (retried {len(retry)} failed photos)" if retry else "ok"
    return status + (f"; {len(left)} photos failed (scored as missing, C6)" if left else "")


def cmd_run(a: argparse.Namespace, runners: dict[str, Runner] | None = None, baseline_fn=None,
            version_of: Callable[[str], str] = framework_version, engine_settings_of=None,
            hash_of: HashOf | None = None) -> list[tuple]:
    """Without injected runners/hash this connects W2: runners from `resolve_runners` and
    config_hash from W2 `cell_config_hash` (the same key `run_photo` writes)."""
    m = load_manifest(a.manifest)
    photos = read_photo_list(m["photos"])
    check_photo_list(m, photos)
    check_photo_subsets(m, photos)
    refs = reference_lines(m["root"], m["split"], photos)
    if hash_of is None and version_of is framework_version and engine_settings_of is None:
        hash_of = runner_hash_of()
    runners = resolve_runners(m) if runners is None else runners
    only = set(a.only or [])
    status = []
    for cell in expand_cells(m, getattr(a, "main_model", None)):
        if only and cell.condition not in only:
            continue
        res = run_cell(m, cell, refs, runners.get(cell.framework), a.dry_run, version_of, engine_settings_of, hash_of)
        detail = " ".join(f"{k}={v}" for k, v in res.items() if k != "status")
        status.append((cell.condition, cell.model_id or "-", f"r{cell.rep}", res["status"], detail))
    for method in [*m["baselines"].get("methods", []), *m["baselines"].get("upper_bound", [])]:
        if only and method not in only:
            continue
        status.append((method, "-", "-", run_baseline_method(m, method, photos, baseline_fn, a.dry_run), ""))
    abl = m.get("ablations") or {}
    if abl and not abl.get("run"):
        status.append(("ablations", "-", "-", "not run: ablation stage after the method discussion (design 6)", ""))
    print("\n".join(f"{c:<16}{mdl:<20}{r:<4}{s}  {d}".rstrip() for c, mdl, r, s, d in status))
    return status


# --- collection ----------------------------------------------------------

@dataclass
class Row:
    """One table row scored on the reference lines of its photos."""

    name: str  # condition or baseline method
    kind: str  # "baseline" | "agent" | "upper_bound" | "ablation"
    model: str  # model ID, "−" for baselines
    rep: int | None
    photos: list[str]
    preds: dict[str, str]
    records: dict[str, dict | None] = field(default_factory=dict)  # agent rows only
    choices: dict[str, str] = field(default_factory=dict)
    suspect: dict[str, int] = field(default_factory=dict)  # photo_id -> suspect lines
    engine_settings: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    subset: bool = False  # fewer photos than planned: preliminary
    pdirs: dict[str, Path] = field(default_factory=dict)
    photo_subset: str | None = None  # planned subset of the photo list (not preliminary)
    failed: list[str] = field(default_factory=list)  # baseline rows: photos that raised, scored as missing (C6)

    @property
    def row_id(self) -> str:
        return self.name if self.kind in ("baseline", "upper_bound") else f"{self.name}__{model_slug(self.model)}__r{self.rep}"


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(r) for r in path.read_text("utf-8").splitlines() if r.strip()] if path.exists() else []


def collect_agent_row(manifest: dict, cell: Cell, refs: dict[str, list[bmod.Line]]) -> Row:
    """Read every listed photo of a cell. A record is used only if its key matches the cell.

    Records of another config_hash in the same path are not mixed in: the photo
    is treated as having no record (missing) and counted in meta["foreign_records"].
    """
    refs = cell_refs(manifest, cell, refs)
    row = Row(cell.condition, "ablation" if cell.ablation else "agent", cell.model_id, cell.rep, list(refs), {},
              photo_subset=cell.photo_subset)
    hashes, foreign = Counter(), 0
    for pid, lines in refs.items():
        pdir = photo_dir(manifest["out"], cell.condition, cell.model_id, cell.engine, cell.rep, pid)
        row.pdirs[pid] = pdir
        try:
            rec = read_record(pdir)
        except (json.JSONDecodeError, OSError):
            rec = None
        if rec is not None:
            k = rec.get("key") or {}
            expect = {"condition": cell.condition, "model": cell.model_id, "engine": cell.engine,
                      "rep": cell.rep, "photo_id": pid}
            if any(k.get(f) != v for f, v in expect.items()):
                foreign, rec = foreign + 1, None
            else:
                hashes[k.get("config_hash")] += 1
        row.records[pid] = rec
        if rec is None:
            continue
        if rec.get("engine_settings"):
            row.engine_settings.append(rec["engine_settings"])
        sub = rec.get("submission") or {}
        row.choices[pid] = str(sub.get("plan") or sub.get("kind") or rec.get("status"))
        valid = {l.line_id for l in lines}
        n_suspect = len(set(sub.get("suspect_line_ids") or []))
        for r in _read_jsonl(pdir / "lines.jsonl"):
            if r.get("line_id") in valid:
                row.preds[r["line_id"]] = r.get("pred") or ""
                if r.get("suspect") and not sub.get("suspect_line_ids"):
                    n_suspect += 1
        if n_suspect:
            row.suspect[pid] = n_suspect
    row.meta = {"config_hashes": dict(hashes), "foreign_records": foreign}
    return row


def agenticir_model_label(meta: dict) -> str:
    """Model column of the AgenticIR row, read from run_baseline's metrics.json meta.describe.

    "original paper setting" only when both roles (VLM, LLM) are recorded with stand_in false;
    a stand-in model (e.g. a local ollama model replacing DepictQA / GPT-4) is named as such,
    and missing records are reported as unknown instead of being assumed to be the paper models."""
    d = meta.get("describe") or {}
    roles = {r: d.get(r) for r in ("vlm", "llm")}
    if not all(isinstance(v, dict) and v.get("model") for v in roles.values()):
        return "unknown (models not recorded in metrics.json)"
    if all(v.get("stand_in") is False for v in roles.values()):
        return "original paper setting"
    if roles["vlm"]["model"] == roles["llm"]["model"]:
        names = f"{roles['vlm']['model']} (VLM, LLM)"
    else:
        names = f"VLM {roles['vlm']['model']}, LLM {roles['llm']['model']}"
    flags = {r: v.get("stand_in") for r, v in roles.items()}
    tag = "stand-in" if all(f is True for f in flags.values()) else f"stand-in flags {flags}"
    return f"{tag}: {names}"


def collect_baseline_row(manifest: dict, method: str, refs: dict[str, list[bmod.Line]], kind: str) -> Row | None:
    out = baseline_dir(manifest, method)
    if not (out / "metrics.json").exists():
        return None
    meta = json.loads((out / "metrics.json").read_text("utf-8")).get("meta", {})
    rows = _read_jsonl(out / "lines.jsonl")
    have = {r["photo_id"] for r in rows}
    # Photos whose processing raised (run_baseline meta.failed_photos): run but without output.
    # They stay in the row with every line deleted (C6), unlike photos that were never run.
    failed = set(meta.get("failed_photos") or {}) - have
    outside = (have | failed) - set(refs)
    if outside:
        print(f"warning: {method} has {len(outside)} photos outside the photo list; excluded from the report")
        return None
    photos = [p for p in refs if p in have or p in failed]
    model = agenticir_model_label(meta) if method == "agenticir" else "−"
    row = Row(method, kind, model, None, photos, {}, meta=meta, subset=len(photos) < len(refs))
    row.failed = [p for p in photos if p in failed]
    for r in rows:
        row.preds[r["line_id"]] = r.get("pred") or ""
        row.choices[r["photo_id"]] = str(r.get("choice") or r.get("plan") or method)
    if meta.get("engine_settings"):
        row.engine_settings.append(meta["engine_settings"])
    return row


def collect_rows(manifest: dict, refs: dict[str, list[bmod.Line]], main_model: str | None = None) -> list[Row]:
    rows = []
    for method in manifest["baselines"].get("methods", []):
        r = collect_baseline_row(manifest, method, refs, "baseline")
        rows += [r] if r else []
    for cell in expand_cells(manifest, main_model):
        if cell.model_id and cell.enabled:
            rows.append(collect_agent_row(manifest, cell, refs))
    for method in manifest["baselines"].get("upper_bound", []):
        r = collect_baseline_row(manifest, method, refs, "upper_bound")
        rows += [r] if r else []
    return rows


# --- scoring and statistics ----------------------------------------------

def score_row(row: Row, refs: dict[str, list[bmod.Line]]) -> dict:
    items = ((l.line_id, l.difficulty, l.text) for p in row.photos for l in refs[p])
    return score_corpus(items, row.preds).as_dict()


def photo_errors(row: Row, refs: dict[str, list[bmod.Line]]) -> dict[str, tuple[int, int, int, int]]:
    """photo_id -> (char errors, gt chars, word errors, gt words); missing lines are deletions."""
    out = {}
    for p in row.photos:
        ce = nc = we = nw = 0
        for l in refs[p]:
            s = score_line(row.preds.get(l.line_id, ""), l.text)
            ce, nc, we, nw = ce + s.char_errors, nc + s.n_chars, we + s.word_errors, nw + s.n_words
        out[p] = (ce, nc, we, nw)
    return out


def status_summary(row: Row) -> dict:
    """Submission statuses over the listed photos; photos without a record are `missing`."""
    c = Counter((rec or {}).get("status", "missing") if rec else "missing" for rec in row.records.values())
    n = len(row.photos)
    final_err = sum(1 for rec in row.records.values()
                    if rec and rec.get("status") == "error" and (rec.get("run_attempts") or 1) >= MAX_RUN_ATTEMPTS)
    return {"n_photos": n, **{s: c.get(s, 0) for s in (*STATUSES, "missing")},
            "final_errors": final_err, "submission_rate": c.get("submitted", 0) / n if n else 0.0,
            "suspect_photos": len(row.suspect), "suspect_lines": sum(row.suspect.values())}


def _mean_known(vals: list) -> tuple[float | None, int]:
    known = [float(v) for v in vals if v is not None]
    return (float(np.mean(known)) if known else None), len(known)


def cost_summary(row: Row) -> dict:
    """Per-photo means over every record of the row (failed tasks included).

    Units: turns and llm_calls per photo task; tokens summed over all model
    requests of the task as the framework reports them, prompt tokens include
    cached ones and `cached_prompt` is reported separately (None = not
    reported by the framework); wall_time_s is the runner's task time; OCR calls
    are line OCRs split into search (ACI judgement) and grade (final scoring).
    Each mean states how many records reported the value.
    """
    recs = [r for r in row.records.values() if r]
    tok = [r.get("tokens") or {} for r in recs]
    ocr = [r.get("ocr_calls") or {} for r in recs]
    out = {"n_records": len(recs)}
    for name, vals in (("turns", [r.get("turns") for r in recs]),
                       ("prompt_tokens", [t.get("prompt") for t in tok]),
                       ("completion_tokens", [t.get("completion") for t in tok]),
                       ("cached_prompt_tokens", [t.get("cached_prompt") for t in tok]),
                       ("wall_time_s", [r.get("wall_time_s") for r in recs]),
                       ("llm_calls", [r.get("llm_calls") for r in recs]),
                       ("ocr_search", [o.get("search") for o in ocr]),
                       ("ocr_grade", [o.get("grade") for o in ocr])):
        out[name], out[f"{name}_n"] = _mean_known(vals)
        out[f"{name}_total"] = float(sum(v for v in vals if v is not None))
    return out


def holm(pvalues: list[float]) -> list[float]:
    order = sorted(range(len(pvalues)), key=lambda i: pvalues[i])
    adj, running = [0.0] * len(pvalues), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(pvalues) - rank) * pvalues[i]))
        adj[i] = running
    return adj


def paired_test(a: dict[str, tuple], b: dict[str, tuple], n_boot: int = 10000, seed: int = 0) -> dict:
    """Photo-paired comparison of method A against B on their common photos.

    Wilcoxon signed-rank (two-sided, zero differences dropped) on per-photo CER
    differences, and a paired photo bootstrap (percentile 95% CI) of the corpus
    CER/WER difference A - B. The bootstrap recomputes C6 corpus rates on each
    resample, so it complements, not replaces, the corpus CER/WER.
    """
    from scipy.stats import wilcoxon

    pids = sorted(set(a) & set(b))
    if not pids:
        return {"n_photos": 0}
    A, B = np.array([a[p] for p in pids], float), np.array([b[p] for p in pids], float)

    def rate(m, e, n):
        return np.divide(m[..., e], m[..., n], out=np.zeros(m.shape[:-1]), where=m[..., n] > 0)

    d = rate(A, 0, 1) - rate(B, 0, 1)
    if np.all(d == 0):
        stat, p = 0.0, 1.0
    else:
        res = wilcoxon(d, zero_method="wilcox", alternative="two-sided")
        stat, p = float(res.statistic), float(res.pvalue)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(pids), (n_boot, len(pids)))
    out = {"n_photos": len(pids), "better": int((d < 0).sum()), "worse": int((d > 0).sum()),
           "tie": int((d == 0).sum()), "mean_photo_cer_diff": float(d.mean()),
           "wilcoxon_stat": stat, "wilcoxon_p": p, "n_boot": n_boot, "boot_seed": seed}
    for name, e, n in (("cer", 0, 1), ("wer", 2, 3)):
        sa, sb = A[idx].sum(1), B[idx].sum(1)
        delta = (np.divide(sa[:, e], sa[:, n], out=np.zeros(n_boot), where=sa[:, n] > 0)
                 - np.divide(sb[:, e], sb[:, n], out=np.zeros(n_boot), where=sb[:, n] > 0))
        ta, tb = A.sum(0), B.sum(0)
        out[f"{name}_diff"] = (ta[e] / ta[n] if ta[n] else 0.0) - (tb[e] / tb[n] if tb[n] else 0.0)
        out[f"{name}_ci95"] = [float(np.percentile(delta, 2.5)), float(np.percentile(delta, 97.5))]
    return out


def comparison_pairs(manifest: dict, rows: list[Row]) -> list[tuple[Row, Row]]:
    """Each main-table row vs the reference (none), and the manifest's ± OCR-ACI pairs per model and rep."""
    ref = next((r for r in rows if r.kind == "baseline" and r.name == manifest["reference"]), None)
    pairs = []
    if ref is not None and not ref.subset:
        pairs += [(r, ref) for r in rows if r.kind in ("baseline", "agent") and r is not ref and not r.subset]
    agents = {(r.name, r.model, r.rep): r for r in rows if r.kind in ("agent", "ablation")}
    for a_name, b_name in manifest["comparisons"]:
        for (n, mdl, rep), r in agents.items():
            if n == a_name and (b_name, mdl, rep) in agents:
                pairs.append((r, agents[(b_name, mdl, rep)]))
    return pairs


# --- report --------------------------------------------------------------

def _pct(v) -> str:
    return f"{v:.2%}" if isinstance(v, float) else "–"


def _num(v, nd=1) -> str:
    return "n/a" if v is None else f"{v:.{nd}f}"


def subset_tables(manifest: dict, rows: list[Row], refs: dict[str, list[bmod.Line]]) -> dict:
    """For each planned subset used by a row: every main-table row that covers it, scored on
    the subset photos only, so subset rows can be read against the others on the same photos."""
    out = {}
    for name in dict.fromkeys(r.photo_subset for r in rows if r.photo_subset):
        ids = subset_photo_ids(manifest, name)
        sub_refs = {p: refs[p] for p in ids}
        part = []
        for r in rows:
            if r.kind not in ("baseline", "agent") or not set(ids) <= set(r.photos):
                continue
            d = {"row_id": r.row_id, "label": LABELS.get(r.name, r.name), "model": r.model, "rep": r.rep,
                 "metrics": score_row(Row(r.name, r.kind, r.model, r.rep, ids, r.preds), sub_refs)}
            if r.kind == "agent":
                recs = [r.records.get(p) for p in ids]
                d["submission_rate"] = sum(1 for x in recs if x and x.get("status") == "submitted") / len(ids)
            elif "failed_photos" in r.meta:
                d["completion_rate"] = sum(1 for p in ids if p not in r.failed) / len(ids)
            part.append(d)
        out[name] = {"photos": str(manifest["photo_subsets"][name]["photos"]), "n_photos": len(ids),
                     "selection": manifest["photo_subsets"][name]["selection"], "rows": part}
    return out


def build_report(manifest: dict, refs: dict[str, list[bmod.Line]], rows: list[Row], n_boot: int = 10000) -> dict:
    out = {"split": manifest["split"], "photo_list": str(manifest["photos"]), "n_photos": len(refs),
           "seed": (manifest.get("photo_selection") or {}).get("seed"), "engine": manifest["engine"],
           "rows": [], "paired": [],
           "paired_method": "Wilcoxon signed-rank on per-photo CER differences (two-sided, zeros dropped, "
                            "Holm-adjusted over all listed comparisons) + paired photo bootstrap "
                            f"({n_boot} resamples, seed 0) 95% percentile CI of the corpus CER/WER difference"}
    settings = {json.dumps(s, sort_keys=True) for r in rows for s in r.engine_settings}
    out["ocr_settings_differ"] = len(settings) > 1
    errs = {}
    for r in rows:
        d = {"row_id": r.row_id, "name": r.name, "label": LABELS.get(r.name, r.name), "kind": r.kind,
             "model": r.model, "rep": r.rep, "n_photos": len(r.photos), "subset": r.subset,
             "photo_subset": r.photo_subset, "metrics": score_row(r, refs)}
        if r.kind in ("agent", "ablation"):
            d["status"] = status_summary(r)
            d["cost"] = cost_summary(r)
            d["config_hashes"] = r.meta.get("config_hashes")
            d["foreign_records"] = r.meta.get("foreign_records")
        else:
            n = max(len(r.photos), 1)
            d["cost"] = {"ocr_per_photo": r.meta.get("ocr_calls", 0) / n, "sec_per_photo": r.meta.get("seconds", 0.0) / n}
            if "failed_photos" in r.meta:  # resumable method: photos may fail and count as missing (C6)
                d["failed_photos"] = list(r.failed)
                d["completion_rate"] = (len(r.photos) - len(r.failed)) / len(r.photos) if r.photos else 0.0
        out["rows"].append(d)
        errs[id(r)] = photo_errors(r, refs)
    out["photo_subsets"] = subset_tables(manifest, rows, refs)
    pairs = comparison_pairs(manifest, rows)
    tests = [paired_test(errs[id(a)], errs[id(b)], n_boot) for a, b in pairs]
    adj = holm([t.get("wilcoxon_p", 1.0) for t in tests]) if tests else []
    for (a, b), t, p in zip(pairs, tests, adj):
        out["paired"].append({"a": a.row_id, "b": b.row_id, **t, "wilcoxon_p_holm": p})
    return out


COMPLETION_NOTE = ("submitted column: for comparison methods it is the output completion rate (photos with output; "
                   "failed photos are scored with every line deleted, C6); for agent rows it is the submission rate.")


def render_report(rep: dict) -> str:
    out = ["# Experiment report", "",
           f"B-MOD {rep['split']}, {rep['n_photos']} photos ({rep['photo_list']}, seed {rep['seed']}), "
           f"engine {rep['engine']}, one run per condition and model.", ""]
    if rep["ocr_settings_differ"]:
        out += ["**Warning: rows used different OCR settings; comparison is not valid (C3).**", ""]
    for r in rep["rows"]:
        if r["name"] == "agenticir" and r["model"] != "original paper setting":
            out += [f"**Note: AgenticIR (re-implementation) did not run with the original paper models: {r['model']}.**", ""]
    for r in rep["rows"]:
        if len(r.get("config_hashes") or {}) > 1:
            out += [f"**Warning: {r['row_id']} mixes config_hash values {r['config_hashes']}; "
                    "its photos did not run under one setting.**", ""]
    hdr = "| method | model | photos | " + " | ".join(f"CER {d}" for d in DIFFS) + " | WER all | submitted |"
    sep = "| --- | --- | --- | " + " | ".join("---" for _ in DIFFS) + " | --- | --- |"
    sections = (("Main table", ("baseline", "agent")), ("Ablations", ("ablation",)),
                ("Upper bound (uses ground truth, not part of the main table)", ("upper_bound",)))
    for title, kinds in sections:
        part = [r for r in rep["rows"] if r["kind"] in kinds]
        if not part:
            continue
        out += [f"## {title}", "", hdr, sep]
        for r in part:
            if r.get("photo_subset") and not r["subset"]:  # planned subset (2026-11-26), not preliminary
                tag = f" ({r['photo_subset']}: {r['n_photos']} of {rep['n_photos']} listed photos)"
            elif not r["subset"]:
                tag = ""
            elif r["kind"] == "upper_bound":  # Oracle runs on its own fixed subset (design 6), not a preliminary row
                tag = f" ({r['n_photos']} of {rep['n_photos']} listed photos)"
            else:
                tag = " (subset)"
            m = r["metrics"]
            sub = (_pct(r["status"]["submission_rate"]) if "status" in r
                   else _pct(r["completion_rate"]) if "completion_rate" in r else "−")
            rep_tag = f" r{r['rep']}" if r["rep"] not in (None, 0) else ""
            out.append(f"| {r['label']}{tag}{rep_tag} | {r['model']} | {r['n_photos']} | "
                       + " | ".join(_pct(m.get(d, {}).get("cer")) for d in DIFFS)
                       + f" | {_pct(m['all']['wer'])} | {sub} |")
        out.append("")
        if any("completion_rate" in r for r in part):
            out += [COMPLETION_NOTE, ""]
    for name, t in (rep.get("photo_subsets") or {}).items():
        out += [f"## Rows on the {name} photos ({t['n_photos']} photos, {t['photos']}, "
                f"select_photos max_photos={t['selection']['max_photos']} seed {t['selection']['seed']})", "",
                "Every row that covers these photos, scored on them only (same photos, C6).", "", hdr, sep]
        for r in t["rows"]:
            m = r["metrics"]
            sub = (_pct(r["submission_rate"]) if "submission_rate" in r
                   else _pct(r["completion_rate"]) if "completion_rate" in r else "−")
            rep_tag = f" r{r['rep']}" if r["rep"] not in (None, 0) else ""
            out.append(f"| {r['label']}{rep_tag} | {r['model']} | {t['n_photos']} | "
                       + " | ".join(_pct(m.get(d, {}).get("cer")) for d in DIFFS)
                       + f" | {_pct(m['all']['wer'])} | {sub} |")
        out.append("")
        if any("completion_rate" in r for r in t["rows"]):
            out += [COMPLETION_NOTE, ""]
    agents = [r for r in rep["rows"] if "status" in r]
    if agents:
        out += ["## Task outcomes (denominator: listed photos)", "",
                "| row | submitted | not submitted | turn limit | time limit | error (final) | no record | suspect photos (lines) |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for r in agents:
            s = r["status"]
            out.append(f"| {r['row_id']} | {s['submitted']} ({_pct(s['submission_rate'])}) | {s['not_submitted']} | "
                       f"{s['turn_limit']} | {s['time_limit']} | {s['error']} ({s['final_errors']}) | {s['missing']} | "
                       f"{s['suspect_photos']} ({s['suspect_lines']}) |")
        out += ["", "Unsubmitted, limit, error and missing photos are scored with every line deleted (C6). "
                "Suspect submissions are scored and listed separately for manual review.", "",
                "## Cost per photo task (failed tasks included)", "",
                "| row | records | turns | prompt tok | cached prompt tok | completion tok | LLM calls | OCR search | OCR grade | seconds |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for r in agents:
            c = r["cost"]
            cached = f"{_num(c['cached_prompt_tokens'], 0)} ({c['cached_prompt_tokens_n']}/{c['n_records']})"
            out.append(f"| {r['row_id']} | {c['n_records']} | {_num(c['turns'])} | {_num(c['prompt_tokens'], 0)} | "
                       f"{cached} | {_num(c['completion_tokens'], 0)} | {_num(c['llm_calls'])} | "
                       f"{_num(c['ocr_search'])} | {_num(c['ocr_grade'])} | {_num(c['wall_time_s'])} |")
        out += ["", "Prompt tokens include cached tokens; cached counts are shown with the number of records that "
                "reported them. Seconds are the runner's task wall time.", ""]
    base = [r for r in rep["rows"] if "status" not in r]
    if base:
        out += ["## Cost per photo (comparison methods)", "",
                "| method | photos | failed photos (scored as missing) | OCR calls | seconds |",
                "| --- | --- | --- | --- | --- |"]
        out += [f"| {r['label']} | {r['n_photos']} | "
                + (f"{len(r['failed_photos'])} ({_pct(1 - r['completion_rate'])})" if "failed_photos" in r else "−")
                + f" | {r['cost']['ocr_per_photo']:.1f} | {r['cost']['sec_per_photo']:.2f} |" for r in base]
        out += ["", "Failed photos raised during processing and have no output; every line is scored as "
                "deleted (C6). For these rows the submitted column is the share of photos with output.", ""]
    if rep["paired"]:
        out += ["## Paired comparisons (same photos)", "", rep["paired_method"] + ".", "",
                "| A | B | photos | ΔCER (95% CI) | ΔWER (95% CI) | better/worse/tie | p | p (Holm) |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for t in rep["paired"]:
            if not t["n_photos"]:
                continue
            ci = lambda k: f"{t[k + '_diff']:+.2%} [{t[k + '_ci95'][0]:+.2%}, {t[k + '_ci95'][1]:+.2%}]"
            out.append(f"| {t['a']} | {t['b']} | {t['n_photos']} | {ci('cer')} | {ci('wer')} | "
                       f"{t['better']}/{t['worse']}/{t['tie']} | {t['wilcoxon_p']:.3g} | {t['wilcoxon_p_holm']:.3g} |")
        out.append("")
    if any(r["subset"] and r["kind"] != "upper_bound" for r in rep["rows"]):
        out += ["(subset) = run on fewer photos than the photo list; preliminary, not part of the main result.", ""]
    return "\n".join(out)


def _setup(a: argparse.Namespace):
    m = load_manifest(a.manifest)
    photos = read_photo_list(m["photos"])
    check_photo_subsets(m, photos)
    refs = reference_lines(m["root"], m["split"], photos)
    return m, refs


def cmd_report(a: argparse.Namespace) -> dict:
    m, refs = _setup(a)
    rows = collect_rows(m, refs, getattr(a, "main_model", None))
    if not rows:
        raise SystemExit("no results to report")
    rep = build_report(m, refs, rows, a.n_boot)
    out = Path(m["report_out"])
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(rep, indent=1), "utf-8")
    flat = []
    for r in rep["rows"]:
        f = {k: r.get(k) for k in ("row_id", "name", "kind", "model", "rep", "n_photos", "subset", "photo_subset")}
        for d in DIFFS:
            if d in r["metrics"]:
                f[f"cer_{d}"], f[f"wer_{d}"], f[f"missing_{d}"] = (r["metrics"][d]["cer"], r["metrics"][d]["wer"],
                                                                   r["metrics"][d]["n_missing"])
        f.update({f"status_{k}": v for k, v in (r.get("status") or {}).items()})
        f.update({f"cost_{k}": v for k, v in r["cost"].items()})
        flat.append(f)
    keys = list(dict.fromkeys(k for f in flat for k in f))
    with open(out / "results.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(flat)
    text = render_report(rep)
    (out / "report.md").write_text(text, "utf-8")
    print(text)
    return rep


# --- failure analysis ----------------------------------------------------

def dominant_difficulty(lines: list[bmod.Line]) -> str:
    return Counter(l.difficulty for l in lines).most_common(1)[0][0]


def attempts_summary(pdir: Path) -> str:
    """ACI rows: the filter / judgement-score history ("attempt plan status score; ...")."""
    rows = _read_jsonl(pdir / "attempts.jsonl")
    return "; ".join(f"{r.get('attempt')} {r.get('plan')} {r.get('status')} {r.get('score')}" for r in rows)


def failures(base: dict[str, tuple], method: dict[str, tuple], margin: float = 0.0) -> list[dict]:
    """Photos where the method's CER exceeds the reference CER by more than `margin`."""
    def cer(t):
        return t[0] / t[1] if t[1] else 0.0
    out = []
    for p, t in method.items():
        if p in base and cer(t) > cer(base[p]) + margin:
            out.append({"photo_id": p, "cer_none": cer(base[p]), "cer_method": cer(t), "delta": cer(t) - cer(base[p])})
    return sorted(out, key=lambda x: -x["delta"])


def failure_rows(row: Row, ref_row: Row, refs, margin: float = 0.0) -> tuple[list[dict], dict]:
    base, meth = photo_errors(ref_row, refs), photo_errors(row, refs)
    rows = failures(base, meth, margin)
    for f in rows:
        p = f["photo_id"]
        rec = row.records.get(p)
        f.update(difficulty=dominant_difficulty(refs[p]),
                 status=((rec or {}).get("status", "missing") if row.kind in ("agent", "ablation")
                         else "failed" if p in row.failed else "baseline"),
                 choice=row.choices.get(p, "−"), suspect_lines=row.suspect.get(p, 0),
                 history=attempts_summary(row.pdirs[p]) if p in row.pdirs else "")
    cer = lambda t: t[0] / t[1] if t[1] else 0.0
    common = [p for p in meth if p in base]
    summary = {"row": row.row_id, "photos": len(common), "worse": len(rows),
               "better": sum(cer(meth[p]) < cer(base[p]) for p in common),
               "worse_failed_tasks": sum(f["status"] not in ("submitted", "baseline") for f in rows),
               "worse_by_difficulty": dict(Counter(f["difficulty"] for f in rows)),
               "worse_by_status": dict(Counter(f["status"] for f in rows)),
               "worse_by_choice": dict(Counter(f["choice"] for f in rows).most_common(5))}
    return rows, summary


FAILURE_FIELDS = ["photo_id", "difficulty", "status", "choice", "suspect_lines", "cer_none", "cer_method", "delta", "history"]


def cmd_failures(a: argparse.Namespace) -> list[dict]:
    m, refs = _setup(a)
    rows = collect_rows(m, refs, getattr(a, "main_model", None))
    ref = next((r for r in rows if r.kind == "baseline" and r.name == a.reference), None)
    if ref is None:
        raise SystemExit(f"reference run {a.reference!r} missing under {m['baselines'].get('out')}")
    out = Path(m["report_out"]) / "failures"
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    for r in rows:
        if r is ref or r.kind == "upper_bound":
            continue
        fr, s = failure_rows(r, ref, refs, a.margin)
        with open(out / f"{r.row_id}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=FAILURE_FIELDS)
            w.writeheader()
            w.writerows(fr)
        summary.append(s)
        print(f"{s['row']:<40}photos {s['photos']:>4}  better {s['better']:>4}  worse {s['worse']:>4} "
              f"(failed tasks {s['worse_failed_tasks']})  by difficulty {s['worse_by_difficulty']}  "
              f"top choices {s['worse_by_choice']}")
    (out / "failures_summary.json").write_text(json.dumps(summary, indent=2), "utf-8")
    return summary


# --- RQ2: frozen signals vs. true error on the test photos ---------------

def _average_ranks(x) -> np.ndarray:
    """Ranks 1..n with ties given their average rank."""
    x = np.asarray(x, float)
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x))
    xs = x[order]
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and xs[j + 1] == xs[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(x: list[float], y: list[float]) -> float:
    """Spearman rho with average ranks for ties; NaN if either side is constant."""
    if len(x) < 2:
        return float("nan")
    rx, ry = _average_ranks(x), _average_ranks(y)
    if rx.std() == 0 or ry.std() == 0:
        return float("nan")
    return float(np.corrcoef(rx, ry)[0, 1])


def rq2_analysis(records: list[dict], cfg: sig.ScoreConfig, difficulty: dict[str, str]) -> dict:
    """Evaluate a frozen ScoreConfig; never selects or changes it."""
    photos = calibrate.by_photo(records)
    groups = {"all": photos}
    for d in bmod.DIFFICULTIES:
        sub = {p: s for p, s in photos.items() if difficulty.get(p) == d}
        if sub:
            groups[d] = sub
    out = {}
    for name, g in groups.items():
        agree, pairs = calibrate.pairwise_agreement(g, cfg)
        rhos = []
        for states in g.values():
            ref = calibrate._signals(states["none"]) if "none" in states else None
            sc = [sig.score(calibrate._signals(r), cfg, ref) for r in states.values()]
            rhos.append(spearman(sc, [-calibrate._cer(r) for r in states.values()]))
        rhos = [r for r in rhos if np.isfinite(r)]
        out[name] = {"n_photos": len(g), "pairwise_agreement": agree, "n_pairs": pairs,
                     "keep_balanced_accuracy": calibrate.keep_decision_accuracy(g, cfg),
                     "mean_within_photo_spearman": float(np.mean(rhos)) if rhos else float("nan"),
                     "n_photos_with_spearman": len(rhos),
                     **{f"cer_{k}": v for k, v in calibrate.selection_cer(g, cfg).items()}}
    return out


def cmd_rq2(a: argparse.Namespace) -> None:
    m = load_manifest(a.manifest)
    photos = read_photo_list(m["photos"])
    check_photo_list(m, photos)
    sel = m["photo_selection"]
    max_photos = a.max_photos or sel["max_photos"]
    subset = max_photos < len(photos)
    engine = m["engine"]
    cfg_path = Path(a.judgment or m["judgment"])
    if not cfg_path.exists():
        raise SystemExit(f"{cfg_path} not found; calibrate on train first")
    cfg = sig.ScoreConfig.load(cfg_path)  # frozen; read only
    out = Path(a.out or Path(m["report_out"]) / "rq2" / engine)
    records = (calibrate.load_records(out / "records.jsonl") if a.reuse and (out / "records.jsonl").exists()
               else calibrate.collect_records(m["root"], m["split"], engine, list(calibrate.DEFAULT_PLANS),
                                              max_photos, sel["seed"], out))
    used = {r["photo_id"] for r in records}
    if not used <= set(photos):
        raise SystemExit(f"{out}/records.jsonl holds photos outside {m['photos']}; use a new --out")
    refs = reference_lines(m["root"], m["split"], [p for p in photos if p in used])
    dom = {p: dominant_difficulty(g) for p, g in refs.items()}
    result = {"engine": engine, "split": m["split"], "photo_list": str(m["photos"]), "seed": sel["seed"],
              "n_photos": len(used), "subset": subset, "judgment": str(cfg_path), "score_config": cfg.__dict__,
              "candidate_plans": list(calibrate.DEFAULT_PLANS), "grouping": "dominant difficulty of the photo's lines",
              "by_dominant_difficulty": rq2_analysis(records, cfg, dom)}
    (out / "rq2.json").write_text(json.dumps(result, indent=2), "utf-8")
    if subset:
        print(f"note: {len(used)} of {len(photos)} listed photos; preliminary, not the main RQ2 result")
    print(f"{'group':<8}{'photos':>7}{'agree':>8}{'pairs':>7}{'keepBA':>8}{'rho':>7}{'CER none':>10}{'CER sel':>9}{'CER orc':>9}")
    for g, r in result["by_dominant_difficulty"].items():
        print(f"{g:<8}{r['n_photos']:>7}{r['pairwise_agreement']:>8.3f}{r['n_pairs']:>7}{r['keep_balanced_accuracy']:>8.3f}"
              f"{r['mean_within_photo_spearman']:>7.3f}{r['cer_none']:>10.2%}{r['cer_selected']:>9.2%}{r['cer_oracle']:>9.2%}")


def cmd_photos(a: argparse.Namespace) -> None:
    ids = select_photo_ids(a.root, a.split, a.max_photos, a.seed)
    write_photo_list(a.out, ids)
    print(f"{len(ids)} photos -> {a.out}")


def add_parser(sub) -> None:
    e = sub.add_parser("experiment", help="experiment matrix, resume and analysis")
    es = e.add_subparsers(dest="experiment_cmd", required=True)

    ph = es.add_parser("photos", help="write the common photo list (select_photos order)")
    ph.add_argument("--root", default="data/b-mod")
    ph.add_argument("--split", default="valid", choices=bmod.SPLITS)
    ph.add_argument("--max-photos", type=int, default=200)
    ph.add_argument("--seed", type=int, default=0)
    ph.add_argument("--out", default="config/experiments/valid200_seed0.txt")
    ph.set_defaults(func=cmd_photos)

    r = es.add_parser("run", help="run or resume every condition x model x rep and the comparison methods")
    r.add_argument("--manifest", default="config/experiments/main.yaml")
    r.add_argument("--only", nargs="+", help="condition or baseline method names to include")
    r.add_argument("--main-model", help="model ID for the `main` role (until design 7 records the choice)")
    r.add_argument("--dry-run", action="store_true", help="show resume actions without running")
    r.set_defaults(func=cmd_run)

    p = es.add_parser("report", help="main table, task outcomes, cost and paired tests")
    p.add_argument("--manifest", default="config/experiments/main.yaml")
    p.add_argument("--main-model")
    p.add_argument("--n-boot", type=int, default=10000)
    p.set_defaults(func=cmd_report)

    f = es.add_parser("failures", help="photos where a row is worse than the reference method")
    f.add_argument("--manifest", default="config/experiments/main.yaml")
    f.add_argument("--main-model")
    f.add_argument("--reference", default="none")
    f.add_argument("--margin", type=float, default=0.0)
    f.set_defaults(func=cmd_failures)

    q = es.add_parser("rq2", help="frozen judgement signals vs. true CER on the listed photos")
    q.add_argument("--manifest", default="config/experiments/main.yaml")
    q.add_argument("--judgment")
    q.add_argument("--max-photos", type=int, help="fewer photos than the list = preliminary subset")
    q.add_argument("--reuse", action="store_true", help="reuse records.jsonl from a previous rq2 run")
    q.add_argument("--out")
    q.set_defaults(func=cmd_rq2)
