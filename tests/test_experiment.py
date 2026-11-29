import argparse
import json
from pathlib import Path

import pytest
import yaml

from preocragent.agent import signals as sig
from preocragent.environment import bmod
from preocragent.run import experiment as ex

REPO = Path(__file__).resolve().parents[1]

# photo -> [(line suffix, difficulty, gt)]
PHOTOS = {
    "pa": [("l0000", "easy", "abcd"), ("l0001", "easy", "ef gh")],
    "pb": [("l0000", "medium", "ijkl"), ("l0001", "hard", "mn")],
    "pc": [("l0000", "easy", "opq rs")],
    "pd": [("l0000", "hard", "tuvw")],
}
ENGINE = {"engine": "easyocr", "version": "1.7.2", "lang": "en", "gpu": True, "detector": None,
          "recognizer": "english_g2"}


def lid(p, s):
    return f"{p}.jpg_rec_{s}.jpg"


def write_root(root: Path):
    rows = {(s, d): [] for s in bmod.SPLITS for d in bmod.DIFFICULTIES}
    for p, lines in PHOTOS.items():
        for s, d, gt in lines:
            rows[("valid", d)].append(f"{lid(p, s)} {gt}")
    for (s, d), r in rows.items():
        (root / f"{s}.{d}").write_text("\n".join(r))


def versions(fw):
    return {"agent-base": "51e5bad", "openhands": "1.63.1", "smolagents": "1.26.0"}[fw]


def engine_settings(name):
    return dict(ENGINE)


@pytest.fixture
def setup(tmp_path):
    root = tmp_path / "bmod"
    root.mkdir()
    write_root(root)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    for name, text in {"task_v2.md": "task", "instructions_v1.md": "inst", "aci.yaml": "budget: 6\n",
                       "judgment.yaml": "score: {}\n", "agent-base.yaml": "temperature: 0.0\nmax_turns: 20\n",
                       "openhands.yaml": "temperature: 0.0\n", "smolagents.yaml": "temperature: 0.0\n"}.items():
        (cfg / name).write_text(text)
    photos = tmp_path / "photos.txt"
    ex.write_photo_list(photos, ex.select_photo_ids(root, "valid", 4, 0))
    m = {"split": "valid", "root": str(root), "photos": str(photos), "photo_selection": {"max_photos": 4, "seed": 0},
         "engine": "easyocr", "reps": [0], "out": str(tmp_path / "runs"), "report_out": str(tmp_path / "report"),
         "judgment": str(cfg / "judgment.yaml"), "task": str(cfg / "task_v2.md"),
         "aci": {"instructions": str(cfg / "instructions_v1.md"), "config": str(cfg / "aci.yaml")},
         "frameworks": {fw: {"config": str(cfg / f"{fw}.yaml")} for fw in ex.FRAMEWORKS},
         "models": {"main": {"id": "qwen3.8:27b", "endpoint": "local"},
                    "extra": [{"id": "gpt-5-nano", "endpoint": "gateway"}]},
         "conditions": [{"name": "agentbase", "framework": "agent-base", "aci": False, "models": ["main", "extra"]},
                        {"name": "agentbase_aci", "framework": "agent-base", "aci": True, "models": ["main", "extra"]},
                        {"name": "openhands", "framework": "openhands", "aci": False, "models": ["main"]}],
         "baselines": {"out": str(tmp_path / "w4"), "methods": ["none", "fixed"], "upper_bound": ["oracle"]},
         "reference": "none", "comparisons": [["agentbase_aci", "agentbase"]],
         "ablations": {"run": False, "base": "agentbase_aci",
                       "variants": [{"label": "C-feedback", "name": None, "components": {"feedback": False}}]}}
    path = tmp_path / "m.yaml"
    path.write_text(yaml.safe_dump(m))
    return path, ex.load_manifest(path)


def refs_of(m):
    return ex.reference_lines(m["root"], m["split"], ex.read_photo_list(m["photos"]))


def cell(m, condition="agentbase_aci", model="qwen3.8:27b", rep=0):
    return next(c for c in ex.expand_cells({**m, "reps": [rep]}) if c.condition == condition and c.model_id == model)


class FakeRunner:
    """Writes design-9 style record.json / lines.jsonl. `plan` maps photo_id -> behaviour."""

    def __init__(self, plan=None, default="submitted"):
        self.plan, self.default, self.calls, self.graded = plan or {}, default, [], []

    def run_photo(self, task):
        self.calls.append((task.key["photo_id"], task.run_attempts))
        how = self.plan.get(task.key["photo_id"], self.default)
        if how == "raise":
            raise RuntimeError("model server down")
        if how == "silent":
            return
        write_record(task.photo_dir, task.key, how, run_attempts=task.run_attempts, line_ids=task.line_ids)

    def grade_photo(self, task):
        self.graded.append(task.key["photo_id"])
        write_lines(task.photo_dir, task.key["photo_id"], {l: "x" for l in task.line_ids})


def write_lines(pdir: Path, pid, preds: dict, suspect=()):
    pdir.mkdir(parents=True, exist_ok=True)
    rows = [{"line_id": l, "photo_id": pid, "pred": t, "suspect": l in suspect} for l, t in preds.items()]
    (pdir / "lines.jsonl").write_text("\n".join(json.dumps(r) for r in rows))


def write_record(pdir: Path, key, status, run_attempts=1, line_ids=(), preds=None, tokens=None, suspect=(),
                 turns=5, lines=True):
    pdir.mkdir(parents=True, exist_ok=True)
    rec = {"key": key, "split": "valid", "line_ids": list(line_ids), "framework": "agent-base",
           "engine_settings": ENGINE, "status": status, "run_attempts": run_attempts,
           "submission": {"kind": "plan", "plan": "otsu:2", "n_lines_submitted": len(line_ids)} if status == "submitted" else None,
           "turns": turns, "tokens": tokens if tokens is not None else {"prompt": 1000, "completion": 100, "cached_prompt": None},
           "wall_time_s": 10.0, "llm_calls": 2 * turns, "ocr_calls": {"search": 4, "grade": len(line_ids)},
           "aci": None, "error": "boom" if status == "error" else None}
    (pdir / "record.json").write_text(json.dumps(rec))
    if lines:
        if status == "submitted":
            preds = preds if preds is not None else {l: "" for l in line_ids}
        else:
            preds = {}
        write_lines(pdir, key["photo_id"], preds, suspect)


def run_ns(path, **kw):
    return argparse.Namespace(manifest=path, only=kw.get("only"), main_model=None, dry_run=kw.get("dry_run", False))


def go(path, runner, **kw):
    return ex.cmd_run(run_ns(path, **kw), runners={"agent-base": runner, "openhands": runner},
                      baseline_fn=kw.get("baseline_fn", lambda ns: None), version_of=versions,
                      engine_settings_of=engine_settings)


# --- common photo list -----------------------------------------------------

def test_photo_list_roundtrip_and_mismatch_is_refused(setup, tmp_path):
    path, m = setup
    ids = ex.read_photo_list(m["photos"])
    assert ids == sorted(PHOTOS) and ex.check_photo_list(m, ids) is None
    with pytest.raises(SystemExit):
        ex.check_photo_list(m, ids[:3])
    (tmp_path / "dup.txt").write_text("pa\npa\n")
    with pytest.raises(SystemExit):
        ex.read_photo_list(tmp_path / "dup.txt")


@pytest.mark.skipif(not (REPO / "data/b-mod/valid.easy").exists(), reason="B-MOD lists not prepared")
def test_valid200_list_matches_select_photos_and_contains_oracle_100():
    ids = ex.read_photo_list(REPO / "config/experiments/valid200_seed0.txt")
    assert len(ids) == 200
    assert ids == ex.select_photo_ids(REPO / "data/b-mod", "valid", 200, 0)
    assert set(ex.select_photo_ids(REPO / "data/b-mod", "valid", 100, 0)) <= set(ids)
    refs = ex.reference_lines(REPO / "data/b-mod", "valid", ids)
    whole = bmod.group_by_photo(bmod.load_split(REPO / "data/b-mod", "valid"))
    assert all(len(refs[p]) == len(whole[p]) for p in ids)  # every line of each photo


def test_main_manifest_matrix():
    m = ex.load_manifest(REPO / "config/experiments/main.yaml")
    assert m["photos"] == "config/experiments/valid200_seed0.txt" and m["engine"] == "easyocr" and m["reps"] == [0]
    assert m["photo_selection"] == {"max_photos": 200, "seed": 0}
    assert [c["name"] for c in m["conditions"]] == list(ex.CONDITIONS)
    cells = ex.expand_cells(m, main_model="qwen3.8:27b")
    by_cond = {}
    for c in cells:
        by_cond.setdefault(c.condition, []).append(c.model_id)
    # extra gateway models only for the agent-base pair; OpenHands/smolagents only on the main model
    assert by_cond["agentbase"] == by_cond["agentbase_aci"] == ["qwen3.8:27b", "claude-haiku-5.5", "gpt-5-nano"]
    for c in ("openhands", "openhands_aci", "smolagents", "smolagents_aci"):
        assert by_cond[c] == ["qwen3.8:27b"]
    assert all(c.aci == c.condition.endswith("_aci") for c in cells)
    assert not m["ablations"]["run"] and len(m["ablations"]["variants"]) == 4
    assert {*m["baselines"]["methods"], *m["baselines"]["upper_bound"]} == set(ex.BASELINE_METHODS)
    # main model is not decided yet: those cells are pending, not run
    assert {c.model_id for c in ex.expand_cells(m) if c.condition == "openhands"} == {None}


# --- paths, identifiers and resume -----------------------------------------

def test_photo_dirs_are_isolated_by_condition_model_engine_rep():
    d = ex.photo_dir("out", "agentbase_aci", "qwen3.8:27b", "easyocr", 0, "pa")
    assert d == Path("out/agentbase_aci/qwen3.8-27b/easyocr/r0/pa")
    others = {ex.photo_dir("out", c, mdl, "easyocr", r, "pa")
              for c in ("agentbase", "agentbase_aci") for mdl in ("qwen3.8:27b", "gpt-5-nano") for r in (0, 1)}
    assert len(others) == 8


def test_config_hash_tracks_every_design9_input(setup, tmp_path):
    path, m = setup
    c = cell(m)
    h = ex.config_hash(ex.hash_inputs(m, c, versions, engine_settings))
    assert len(h) == 12 and h == ex.config_hash(ex.hash_inputs(m, c, versions, engine_settings))
    assert h != ex.config_hash(ex.hash_inputs(m, cell(m, model="gpt-5-nano"), versions, engine_settings))
    assert h != ex.config_hash(ex.hash_inputs(m, c, lambda fw: "deadbee", engine_settings))
    assert h != ex.config_hash(ex.hash_inputs(m, c, versions, lambda n: {**ENGINE, "gpu": False}))
    Path(m["aci"]["config"]).write_text("budget: 5\n")
    h2 = ex.config_hash(ex.hash_inputs(m, c, versions, engine_settings))
    assert h2 != h
    # the ACI config and instructions do not enter rows without ACI
    plain = ex.hash_inputs(m, cell(m, "agentbase"), versions, engine_settings)
    assert "aci_config" not in plain and "instructions_version" not in plain and plain["temperature"] == 0.0
    # but montage.max_lines does: rows without ACI get the montage too
    Path(m["aci"]["config"]).write_text("budget: 5\nmontage: {max_lines: 3}\n")
    assert ex.hash_inputs(m, cell(m, "agentbase"), versions, engine_settings)["montage_max_lines"] == 3
    assert plain["montage_max_lines"] == 6
    Path(m["aci"]["config"]).write_text("budget: 5\n")
    Path(m["judgment"]).write_text("score: {weight: 1}\n")
    assert ex.config_hash(ex.hash_inputs(m, c, versions, engine_settings)) != h2


def test_resume_action_rules(tmp_path):
    key = {"condition": "agentbase", "model": "m", "engine": "easyocr", "config_hash": "aaa", "rep": 0, "photo_id": "pa"}
    d = tmp_path / "pa"
    assert ex.resume_action(d, key) == ("run", 1)
    write_record(d, key, "submitted", line_ids=["l1"])
    assert ex.resume_action(d, key) == ("skip", 1)
    (d / "lines.jsonl").unlink()
    assert ex.resume_action(d, key) == ("regrade", 1)  # grade only, do not rerun the agent
    write_record(d, key, "not_submitted", lines=False)
    assert ex.resume_action(d, key) == ("regrade", 1)
    for n, want in ((1, ("run", 2)), (2, ("run", 3)), (3, ("final_error", 3))):
        write_record(d, key, "error", run_attempts=n)
        assert ex.resume_action(d, key) == want
    write_record(d, {**key, "config_hash": "bbb"}, "submitted", line_ids=["l1"])
    assert ex.resume_action(d, key)[0] == "refuse"
    (d / "record.json").write_text("{broken")
    assert ex.resume_action(d, key)[0] == "refuse"


def test_run_skips_finished_retries_errors_and_regrades(setup, capsys):
    path, m = setup
    runner = FakeRunner(plan={"pb": "error", "pc": "raise", "pd": "silent"})
    go(path, runner, only=["agentbase_aci"])
    # two models x four photos, each run once
    assert len(runner.calls) == 8 and all(n == 1 for _, n in runner.calls)
    c = cell(m)
    pd = lambda p: ex.photo_dir(m["out"], c.condition, c.model_id, c.engine, 0, p)
    assert ex.read_record(pd("pc"))["status"] == "error" and "model server down" in ex.read_record(pd("pc"))["error"]
    assert ex.read_record(pd("pd"))["error"] == "runner left no record for this attempt"

    # second invocation: finished photos skipped, error photos retried with run_attempts 2, 3, then final
    for attempt in (2, 3):
        runner.calls.clear()
        go(path, runner, only=["agentbase_aci"])
        assert sorted(runner.calls) == sorted((p, attempt) for p in ("pb", "pc", "pd") for _ in range(2))
    runner.calls.clear()
    go(path, runner, only=["agentbase_aci"])
    assert runner.calls == []
    assert ex.read_record(pd("pb"))["run_attempts"] == 3

    (pd("pa") / "lines.jsonl").unlink()
    go(path, runner, only=["agentbase_aci"])
    assert runner.calls == [] and runner.graded == ["pa"]


def test_run_refuses_other_config_hash_without_overwriting(setup, capsys):
    path, m = setup
    runner = FakeRunner()
    go(path, runner, only=["agentbase"])
    c = cell(m, "agentbase")
    rec_path = ex.photo_dir(m["out"], c.condition, c.model_id, c.engine, 0, "pa") / "record.json"
    before = rec_path.read_text()
    Path(m["frameworks"]["agent-base"]["config"]).write_text("temperature: 0.7\n")  # settings changed
    runner.calls.clear()
    status = go(path, runner, only=["agentbase"])
    assert runner.calls == [] and rec_path.read_text() == before
    assert all(s[3].startswith("refused") for s in status if s[0] == "agentbase")
    # a new rep is a new path and runs
    path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text()), "reps": [1]}))
    go(path, runner, only=["agentbase"])
    assert len(runner.calls) == 8


def test_injected_hash_is_the_key_used_for_resume(setup):
    """With W2's key function injected, records written by the runner resume instead of being refused."""
    path, m = setup
    runner = FakeRunner()
    hash_of = lambda manifest, c: ("w2hash" + c.condition[:4], {"from": "runner"})
    ex.cmd_run(run_ns(path, only=["agentbase"]), runners={"agent-base": runner}, hash_of=hash_of,
               baseline_fn=lambda ns: None)
    assert len(runner.calls) == 8
    c = cell(m, "agentbase")
    assert ex.read_record(ex.photo_dir(m["out"], "agentbase", c.model_id, "easyocr", 0, "pa"))["key"]["config_hash"] == "w2hashagen"
    runner.calls.clear()
    st = ex.cmd_run(run_ns(path, only=["agentbase"]), runners={"agent-base": runner}, hash_of=hash_of,
                    baseline_fn=lambda ns: None)
    assert runner.calls == [] and all("skip=4" in s[4] for s in st if s[0] == "agentbase")


def test_runner_refusal_does_not_overwrite_foreign_record(setup):
    """A runner that raises (e.g. its own config_hash check) must not get its foreign record replaced."""
    path, m = setup
    c = cell(m, "agentbase")
    refs = refs_of(m)
    pdir = ex.photo_dir(m["out"], "agentbase", c.model_id, "easyocr", 0, "pa")
    key = {"condition": "agentbase", "model": c.model_id, "engine": "easyocr", "config_hash": "other",
           "rep": 0, "photo_id": "pa"}
    write_record(pdir, key, "submitted", line_ids=["x"])
    before = (pdir / "record.json").read_text()
    task = ex.PhotoTask({**key, "config_hash": "mine"}, c.run_id, "agent-base", False, c.model, "valid", m["root"],
                        [l.line_id for l in refs["pa"]], pdir, 1, {}, {})
    assert ex.write_error_record(task, "ConfigHashMismatch") is False
    assert (pdir / "record.json").read_text() == before


def test_function_runner_maps_photo_task_to_w2_api(setup, tmp_path):
    path, m = setup
    calls = []
    fr = ex.FunctionRunner(lambda *a, **k: calls.append(("run", a, k)),
                           lambda d, **k: calls.append(("regrade", d, k)), m["out"])
    c = cell(m)
    pdir = ex.photo_dir(m["out"], c.condition, c.model_id, c.engine, 0, "pa")
    key = {"condition": c.condition, "model": c.model_id, "engine": "easyocr", "config_hash": "h", "rep": 0,
           "photo_id": "pa"}
    task = ex.PhotoTask(key, c.run_id, "agent-base", True, c.model, "valid", m["root"], [], pdir, 1, {}, {})
    fr.run_photo(task)
    fr.grade_photo(task)
    assert calls[0] == ("run", (c.condition, c.model_id, "easyocr", 0, "pa", "valid", m["out"]),
                        {"data_root": m["root"]})
    assert calls[1] == ("regrade", pdir, {"data_root": m["root"]})


def test_run_without_runner_or_model_or_files_is_blocked(setup, tmp_path):
    path, m = setup
    st = ex.cmd_run(run_ns(path, only=["openhands"]), runners={}, version_of=versions, engine_settings_of=engine_settings)
    assert st[0][3].startswith("blocked: no runner")
    assert not Path(m["out"]).exists()
    m2 = {**m, "models": {**m["models"], "main": {"id": None, "endpoint": "local"}}}
    assert ex.run_cell(m2, ex.expand_cells(m2)[0], refs_of(m), FakeRunner())["status"].startswith("pending")
    m3 = {**m, "task": str(tmp_path / "missing_task_v9.md")}
    assert ex.run_cell(m3, cell(m3), refs_of(m), FakeRunner(), version_of=versions,
                       engine_settings_of=engine_settings)["status"].startswith("blocked: run settings")


def test_ablations_are_structure_only(setup):
    path, m = setup
    assert all(c.ablation is None for c in ex.expand_cells(m))
    with pytest.raises(SystemExit):  # names are set at the ablation stage
        ex.expand_cells({**m, "ablations": {**m["ablations"], "run": True}})
    named = {**m["ablations"], "run": True, "variants": [{**m["ablations"]["variants"][0], "name": "abl_feedback"}]}
    abl = [c for c in ex.expand_cells({**m, "ablations": named}) if c.ablation]
    assert [(c.condition, c.model_id, c.components) for c in abl] == [("abl_feedback", "qwen3.8:27b", {"feedback": False})]
    h = ex.hash_inputs(m, abl[0], versions, engine_settings)
    assert h["components"] == {"feedback": False}


def test_baselines_skip_complete_and_refuse_other_photo_sets(setup):
    path, m = setup
    photos = ex.read_photo_list(m["photos"])
    calls = []
    assert ex.run_baseline_method(m, "fixed", photos, calls.append) == "ok"
    ns = calls[0]
    assert (ns.method, ns.split, ns.engine, ns.max_photos, ns.seed) == ("fixed", "valid", "easyocr", 4, 0)
    assert ns.out == str(Path(m["baselines"]["out"]) / "fixed" / "easyocr")
    write_baseline(m, "fixed", {p: {} for p in photos})
    assert ex.run_baseline_method(m, "fixed", photos, calls.append) == "skipped (complete)"
    write_baseline(m, "fixed", {p: {} for p in photos[:2]})
    assert ex.run_baseline_method(m, "fixed", photos, calls.append).startswith("refused")
    assert len(calls) == 1


# --- collection and report ---------------------------------------------------

def write_baseline(m, method, preds_by_photo, ocr=1, seconds=1.0, settings=ENGINE):
    out = ex.baseline_dir(m, method)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for p, preds in preds_by_photo.items():
        for s, d, gt in PHOTOS[p]:
            rows.append({"line_id": lid(p, s), "photo_id": p, "difficulty": d, "choice": method,
                         "pred": preds.get(lid(p, s), gt)})
    (out / "lines.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    meta = {"method": method, "engine_settings": settings, "n_photos": len(preds_by_photo),
            "ocr_calls": ocr * len(rows), "seconds": seconds}
    (out / "metrics.json").write_text(json.dumps({"meta": meta}))


def key_for(m, c, pid, h):
    return {"condition": c.condition, "model": c.model_id, "engine": c.engine, "config_hash": h, "rep": c.rep, "photo_id": pid}


def fill_cell(m, c, spec, h="h1"):
    """spec: photo -> (status, preds or None, extra kwargs)."""
    for pid, (status, preds, kw) in spec.items():
        pdir = ex.photo_dir(m["out"], c.condition, c.model_id, c.engine, c.rep, pid)
        write_record(pdir, key_for(m, c, pid, h), status, line_ids=[lid(pid, s) for s, _, _ in PHOTOS[pid]],
                     preds=preds, **kw)


def perfect(pid):
    return {lid(pid, s): gt for s, _, gt in PHOTOS[pid]}


@pytest.fixture
def filled(setup):
    path, m = setup
    write_baseline(m, "none", {p: {} for p in PHOTOS})  # every line read correctly
    write_baseline(m, "oracle", {"pa": {}})  # subset run
    aci, plain = cell(m), cell(m, "agentbase")
    fill_cell(m, aci, {
        "pa": ("submitted", perfect("pa"), {"suspect": [lid("pa", "l0001")]}),
        "pb": ("submitted", {lid("pb", "l0000"): "ijkl"}, {}),  # one line missing from lines.jsonl
        "pc": ("turn_limit", None, {"tokens": {"prompt": 3000, "completion": 300, "cached_prompt": 500}}),
        # pd: no record at all
    })
    fill_cell(m, plain, {p: ("submitted", perfect(p), {}) for p in ("pa", "pb", "pc")}
              | {"pd": ("error", None, {"run_attempts": 3})})
    return path, m, aci, plain


def test_report_counts_failures_as_deletions_and_divides_by_listed_photos(filled):
    path, m, aci, plain = filled
    refs = refs_of(m)
    rows = ex.collect_rows(m, refs)
    by = {r.row_id: r for r in rows}
    a = by["agentbase_aci__qwen3.8-27b__r0"]
    met = ex.score_row(a, refs)["all"]
    n_chars = sum(len(gt) for ls in PHOTOS.values() for _, _, gt in ls)
    # deleted: pb l0001 "mn" (2), pc "opq rs" (6), pd "tuvw" (4)
    assert met["char_errors"] == 12 and met["n_chars"] == n_chars and met["n_missing"] == 3
    st = ex.status_summary(a)
    assert (st["n_photos"], st["submitted"], st["turn_limit"], st["missing"], st["error"]) == (4, 2, 1, 1, 0)
    assert st["submission_rate"] == 0.5 and (st["suspect_photos"], st["suspect_lines"]) == (1, 1)
    sp = ex.status_summary(by["agentbase__qwen3.8-27b__r0"])
    assert (sp["error"], sp["final_errors"], sp["submission_rate"]) == (1, 1, 0.75)
    cost = ex.cost_summary(a)
    # failed task (turn limit) is part of the cost; missing photo has no record
    assert cost["n_records"] == 3 and cost["prompt_tokens"] == pytest.approx(5000 / 3)
    assert cost["cached_prompt_tokens"] == 500 and cost["cached_prompt_tokens_n"] == 1
    # models without records produce rows whose photos are all missing, not skipped
    nano = by["agentbase_aci__gpt-5-nano__r0"]
    assert ex.status_summary(nano)["missing"] == 4 and ex.score_row(nano, refs)["all"]["cer"] == 1.0


def test_report_text_subset_only_for_partial_rows(filled):
    path, m, aci, plain = filled
    refs = refs_of(m)
    rep = ex.build_report(m, refs, ex.collect_rows(m, refs), n_boot=200)
    text = ex.render_report(rep)
    main = text.split("## Upper bound")[0]
    assert "(subset)" not in main
    # Oracle's own subset is labelled by size and does not make the full-list report preliminary
    assert "Oracle (uses ground truth) (1 of 4 listed photos)" in text.split("## Upper bound")[1]
    assert "4 photos" in text and "seed 0" in text and "preliminary" not in text and "(subset)" not in text
    assert "agent-base agent + OCR-ACI (proposed)" in main and "Warning" not in text
    # without a partial row the preliminary note disappears
    # a partial main-table row is marked (subset) and the preliminary note appears
    rows = ex.collect_rows(m, refs)
    rows[0].photos, rows[0].subset = rows[0].photos[:2], True
    text2 = ex.render_report(ex.build_report(m, refs, rows, n_boot=200))
    assert "(subset)" in text2.split("## Upper bound")[0] and "preliminary" in text2
    pairs = {(t["a"], t["b"]) for t in rep["paired"]}
    assert ("agentbase_aci__qwen3.8-27b__r0", "agentbase__qwen3.8-27b__r0") in pairs
    assert ("agentbase_aci__qwen3.8-27b__r0", "none") in pairs
    assert not any("oracle" in a or "oracle" in b for a, b in pairs)


def test_report_writes_files_and_warns_on_different_ocr_settings(filled, capsys):
    path, m, aci, plain = filled
    write_baseline(m, "fixed", {p: {} for p in PHOTOS}, settings={**ENGINE, "gpu": False})
    rep = ex.cmd_report(argparse.Namespace(manifest=path, main_model=None, n_boot=100))
    assert rep["ocr_settings_differ"]
    out = Path(m["report_out"])
    assert (out / "report.md").exists() and (out / "results.csv").exists() and (out / "report.json").exists()
    assert "different OCR settings" in (out / "report.md").read_text()


def test_collect_does_not_mix_other_runs(filled):
    path, m, aci, plain = filled
    refs = refs_of(m)
    # a record of another condition placed in this cell's path is not used
    pdir = ex.photo_dir(m["out"], aci.condition, aci.model_id, aci.engine, 0, "pd")
    write_record(pdir, {**key_for(m, aci, "pd", "h1"), "condition": "agentbase"}, "submitted",
                 line_ids=[lid("pd", "l0000")], preds=perfect("pd"))
    row = ex.collect_agent_row(m, aci, refs)
    assert row.records["pd"] is None and row.meta["foreign_records"] == 1
    # rep 1 of the same condition and model is a separate row with no records
    rep1 = ex.collect_agent_row(m, cell(m, rep=1), refs)
    assert all(r is None for r in rep1.records.values())


def test_report_flags_mixed_config_hashes(filled):
    path, m, aci, plain = filled
    refs = refs_of(m)
    fill_cell(m, aci, {"pd": ("submitted", perfect("pd"), {})}, h="h2")
    rep = ex.build_report(m, refs, ex.collect_rows(m, refs), n_boot=100)
    assert "mixes config_hash" in ex.render_report(rep)


# --- statistics ------------------------------------------------------------

def test_paired_test_and_holm():
    a = {f"p{i}": (1, 10, 1, 2) for i in range(12)}
    b = {f"p{i}": (3, 10, 1, 2) for i in range(12)}
    t = ex.paired_test(a, b, n_boot=500)
    assert t["n_photos"] == 12 and (t["better"], t["worse"], t["tie"]) == (12, 0, 0)
    assert t["cer_diff"] == pytest.approx(-0.2) and t["cer_ci95"] == pytest.approx([-0.2, -0.2])
    assert t["wilcoxon_p"] < 0.01 and t["wer_diff"] == 0
    same = ex.paired_test(a, a, n_boot=100)
    assert same["wilcoxon_p"] == 1.0 and same["tie"] == 12
    # only common photos are paired
    assert ex.paired_test(a, {"p0": (0, 10, 0, 2)}, n_boot=50)["n_photos"] == 1
    assert ex.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_spearman():
    assert ex.spearman([1, 2, 3], [10, 20, 30]) == pytest.approx(1.0)
    assert ex.spearman([1, 2, 3], [3, 2, 1]) == pytest.approx(-1.0)


def test_spearman_uses_average_ranks_for_ties():
    # the old argsort ranks gave 1.0 here and a different value after reordering the tie
    assert ex.spearman([1, 1, 2], [1, 2, 3]) == pytest.approx(0.8660254)
    assert ex.spearman([1, 1, 2], [2, 1, 3]) == pytest.approx(0.8660254)
    assert list(ex._average_ranks([3, 1, 3, 2])) == [3.5, 1.0, 3.5, 2.0]
    assert np_isnan(ex.spearman([5, 5, 5], [1, 2, 3]))  # constant score: undefined, not 0 or 1


def np_isnan(x):
    return x != x


# --- failures and RQ2 ------------------------------------------------------

def test_failures_include_failed_tasks_with_status_and_history(filled):
    path, m, aci, plain = filled
    refs = refs_of(m)
    pdir = ex.photo_dir(m["out"], aci.condition, aci.model_id, aci.engine, 0, "pb")
    (pdir / "attempts.jsonl").write_text(json.dumps({"attempt": 1, "plan": "otsu:2", "status": "kept", "score": 0.6}))
    rows = ex.collect_rows(m, refs)
    ref = next(r for r in rows if r.name == "none")
    a = next(r for r in rows if r.row_id == "agentbase_aci__qwen3.8-27b__r0")
    fr, s = ex.failure_rows(a, ref, refs)
    by = {f["photo_id"]: f for f in fr}
    assert set(by) == {"pb", "pc", "pd"}  # pa perfect, others lose lines
    assert by["pc"]["status"] == "turn_limit" and by["pd"]["status"] == "missing"
    assert by["pb"]["choice"] == "otsu:2" and "otsu:2 kept 0.6" in by["pb"]["history"]
    assert s["worse_failed_tasks"] == 2 and s["photos"] == 4
    summary = ex.cmd_failures(argparse.Namespace(manifest=path, main_model=None, reference="none", margin=0.0))
    assert any(x["row"] == "agentbase__qwen3.8-27b__r0" for x in summary)
    assert (Path(m["report_out"]) / "failures" / "agentbase_aci__qwen3.8-27b__r0.csv").exists()


def test_rq2_analysis_evaluates_frozen_config_by_difficulty():
    from test_signals import synthetic_records
    cfg = sig.ScoreConfig(0.5, True, 0.0)
    frozen = dict(cfg.__dict__)
    res = ex.rq2_analysis(synthetic_records(), cfg, {"p1": "easy", "p2": "hard"})
    assert set(res) == {"all", "easy", "hard"}
    assert res["all"]["pairwise_agreement"] == 1.0 and res["all"]["mean_within_photo_spearman"] > 0.9
    assert cfg.__dict__ == frozen


# --- CLI ---------------------------------------------------------------------

def test_cli_has_no_self_loop_entry(monkeypatch):
    import sys
    from preocragent.run import evaluate
    monkeypatch.setattr(sys, "argv", ["preocragent", "agent", "--out", "x"])
    with pytest.raises(SystemExit) as e:
        evaluate.main()
    assert e.value.code == 2  # argparse: invalid choice
    monkeypatch.setattr(sys, "argv", ["preocragent", "experiment", "run", "--help"])
    with pytest.raises(SystemExit) as e:
        evaluate.main()
    assert e.value.code == 0


# --- W2 runner connection (tasks 161) ---------------------------------------
def _w2_fake_run(calls):
    """Stands in for W2 run_photo: writes record.json with W2's own make_key at W2's path."""
    from preocragent.runners import run as R
    from preocragent.runners import task as T

    def run_fn(condition, model, engine, rep, photo_id, split, out_root, *, data_root):
        calls.append((condition, photo_id))
        key = R.make_key(condition, model, engine, rep, photo_id)
        pdir = T.photo_dir(Path(out_root).resolve(), condition, model, engine, rep, photo_id)
        write_record(pdir, key, "not_submitted", line_ids=[])
    return run_fn


RUNNER_INPUTS = {"judgment": "config/judgment/easyocr.yaml", "task": "config/runners/task_v2.md",
                 "aci": {"instructions": "config/aci/instructions_v1.md", "config": "config/aci/default.yaml"},
                 "frameworks": {"agent-base": {"config": "config/runners/agent_base.yaml"},
                                "openhands": {"config": "config/runners/openhands.yaml"},
                                "smolagents": {"config": "config/runners/smolagents.yaml"}}}


def with_runner_inputs(path, **override):
    """Point the manifest's input files at the repo files the W2 runner reads (absolute paths)."""
    m = yaml.safe_load(Path(path).read_text())
    absd = lambda d: {k: absd(v) if isinstance(v, dict) else str(REPO / v) for k, v in d.items()}
    m.update(absd(RUNNER_INPUTS))
    for k, v in override.items():
        if k == "framework_config":
            m["frameworks"]["agent-base"]["config"] = v
        elif k in ("instructions", "aci_config"):
            m["aci"]["instructions" if k == "instructions" else "config"] = v
        else:
            m[k] = v
    Path(path).write_text(yaml.safe_dump(m))
    return path


def test_w2_real_config_hash_and_w3_resume_use_the_same_key(setup):
    """W2 cell_config_hash (no LLM, no OCR model) keys the records; W3 resume then skips them."""
    from preocragent.runners import run as R

    path, m = setup
    path = with_runner_inputs(path)
    calls = []
    fr = ex.FunctionRunner(_w2_fake_run(calls), lambda d, **k: None, m["out"], refused=(R.ConfigHashMismatch,))
    st = ex.cmd_run(run_ns(path, only=["agentbase", "agentbase_aci"]), runners={"agent-base": fr},
                    baseline_fn=lambda ns: None)  # default hash_of = W2 cell_config_hash
    assert len(calls) == 16 and all(s[3] == "ok" for s in st if s[0].startswith("agentbase"))
    for cond in ("agentbase", "agentbase_aci"):
        h, _ = R.cell_config_hash(cond, "qwen3.8:27b", "easyocr")
        pdir = ex.photo_dir(m["out"], cond, "qwen3.8:27b", "easyocr", 0, "pa")
        key = ex.read_record(pdir)["key"]
        assert key["config_hash"] == h
        assert ex.resume_action(pdir, key) == ("skip", 1) and R.resume_action(pdir, key) == "skip"
    calls.clear()
    st = ex.cmd_run(run_ns(path, only=["agentbase", "agentbase_aci"]), runners={"agent-base": fr},
                    baseline_fn=lambda ns: None)
    assert calls == [] and all("skip=4" in s[4] for s in st if s[0].startswith("agentbase"))


def test_config_hash_mismatch_from_runner_is_counted_not_overwritten(setup):
    from preocragent.runners.run import ConfigHashMismatch

    path, m = setup

    def run_fn(condition, model, engine, rep, photo_id, *a, **k):
        if photo_id == "pa":
            raise ConfigHashMismatch("other hash")
        pdir = ex.photo_dir(m["out"], condition, model, engine, rep, photo_id)
        write_record(pdir, {"condition": condition, "model": model, "engine": engine, "config_hash": "h",
                            "rep": rep, "photo_id": photo_id}, "submitted", line_ids=[])
    fr = ex.FunctionRunner(run_fn, lambda d, **k: None, m["out"], refused=(ConfigHashMismatch,))
    st = ex.cmd_run(run_ns(path, only=["agentbase"]), runners={"agent-base": fr}, baseline_fn=lambda ns: None,
                    hash_of=lambda mm, c: ("h", {}))
    row = [s for s in st if s[0] == "agentbase" and s[1] == "qwen3.8:27b"][0]
    assert "refused_by_runner=1" in row[4] and "ran=3" in row[4]
    assert ex.read_record(ex.photo_dir(m["out"], "agentbase", "qwen3.8:27b", "easyocr", 0, "pa")) is None


def test_frameworks_without_runner_block_only_their_cells(setup):
    path, m = setup

    def cell_hash(condition, model, engine):
        if condition.startswith("openhands"):
            raise FileNotFoundError("config/runners/openhands.yaml")
        return "h" + condition[:3], {"task_version": 2, "instructions_version": 1}
    runner = FakeRunner()
    st = ex.cmd_run(run_ns(path), runners={"agent-base": runner}, baseline_fn=lambda ns: None,
                    hash_of=ex.runner_hash_of(cell_hash, paths_of=None))
    by = {(s[0], s[1]): s[3] for s in st}
    assert by[("openhands", "qwen3.8:27b")].startswith("blocked: run settings")
    assert by[("agentbase", "qwen3.8:27b")] == "ok" and len(runner.calls) == 16

    class NotWired(FakeRunner):
        def run_photo(self, task):
            raise NotImplementedError("runner for 'openhands' is not implemented yet")
    m_out = Path(m["out"])
    st = ex.cmd_run(run_ns(path, only=["openhands"]), runners={"openhands": NotWired()},
                    baseline_fn=lambda ns: None, hash_of=lambda mm, c: ("h", {}))
    assert st[0][3].startswith("blocked: runner for openhands not implemented")
    assert not (m_out / "openhands").exists()  # no error records burnt


def test_manifest_versions_must_match_runner_config(setup):
    path, m = setup
    hash_of = ex.runner_hash_of(lambda c, mo, e: ("h", {"task_version": 3, "instructions_version": 1}),
                                paths_of=None)
    res = ex.run_cell(m, cell(m), refs_of(m), FakeRunner(), hash_of=hash_of)
    assert res["status"].startswith("blocked: run settings") and "task_version" in res["status"]


@pytest.mark.parametrize("field,aci_only", [("task", False), ("framework_config", False), ("judgment", False),
                                            ("instructions", True), ("aci_config", True)])
def test_manifest_input_path_other_than_runner_file_is_refused(setup, tmp_path, field, aci_only):
    """tasks 164 결함: the runner reads fixed files, so another manifest path must not be silently ignored."""
    from preocragent.runners import run as R

    path, m = setup
    src = {"task": "config/runners/task_v2.md", "framework_config": "config/runners/agent_base.yaml",
           "judgment": "config/judgment/easyocr.yaml", "instructions": "config/aci/instructions_v1.md",
           "aci_config": "config/aci/default.yaml"}[field]
    copy = tmp_path / "copy" / Path(src).name   # same name and content, another file
    copy.parent.mkdir()
    copy.write_bytes((REPO / src).read_bytes())
    with_runner_inputs(path, **{field: str(copy)})
    for dry in (True, False):
        calls = []
        fr = ex.FunctionRunner(_w2_fake_run(calls), lambda d, **k: None, m["out"], refused=(R.ConfigHashMismatch,))
        st = ex.cmd_run(run_ns(path, only=["agentbase", "agentbase_aci"], dry_run=dry), runners={"agent-base": fr},
                        baseline_fn=lambda ns: None)
        by = {(s[0], s[1]): s[3] for s in st}
        aci_st, plain_st = by[("agentbase_aci", "qwen3.8:27b")], by[("agentbase", "qwen3.8:27b")]
        assert aci_st.startswith("refused: manifest input files differ") and field in aci_st and str(copy) in aci_st
        if aci_only:  # rows without OCR-ACI do not read instructions / aci config
            assert plain_st == ("dry-run" if dry else "ok")
        else:
            assert plain_st.startswith("refused: manifest input files differ")
        assert all(c[0] == "agentbase" for c in calls) and (aci_only or not calls)
        assert not (Path(m["out"]) / "agentbase_aci").exists()


def test_manifest_input_paths_equal_to_runner_files_pass(setup, monkeypatch, tmp_path):
    path, m = setup
    with_runner_inputs(path)
    # relative paths from the repo root (as in config/experiments/*.yaml) are the same files
    rel = yaml.safe_load(Path(path).read_text())
    rel.update(RUNNER_INPUTS)
    rel_path = tmp_path / "rel.yaml"
    rel_path.write_text(yaml.safe_dump(rel))
    monkeypatch.chdir(REPO)
    for p in (path, rel_path):
        st = ex.cmd_run(run_ns(p, only=["agentbase", "agentbase_aci", "openhands"], dry_run=True),
                        runners={}, baseline_fn=lambda ns: None)
        assert all(s[3] == "dry-run" for s in st if s[0] != "ablations"), st
    # the same relative paths from another working directory are other files: refused
    monkeypatch.chdir(tmp_path)
    st = ex.cmd_run(run_ns(rel_path, only=["agentbase"], dry_run=True), runners={}, baseline_fn=lambda ns: None)
    assert st[0][3].startswith("refused: manifest input files differ")


def test_runner_input_paths_are_the_files_w2_reads():
    """runner_input_paths mirrors runners/run.py: framework config, task/instructions versions, aci config, judgment."""
    from preocragent.runners import task as T

    cfg = T.framework_config("agent-base")
    p = ex.runner_input_paths("agent-base", True, "easyocr")
    assert p["framework_config"] == T.FRAMEWORK_CONFIG["agent-base"]
    assert p["task"] == T.task_prompt_path(int(cfg["task_version"]))
    assert p["instructions"] == T.instructions_path(int(cfg["instructions_version"]))
    assert p["aci_config"] == T.ACI_CONFIG and p["judgment"] == REPO / "config/judgment/easyocr.yaml"
    assert set(ex.runner_input_paths("agent-base", False, "easyocr")) == {"task", "framework_config", "judgment"}


def test_resolve_runners_connects_w2_functions(setup):
    from preocragent.runners import run as R

    path, m = setup
    rs = ex.resolve_runners(m)
    assert rs["agent-base"].run_fn is R.run_photo and rs["agent-base"].regrade_fn is R.regrade_photo
    assert rs["agent-base"].out_root == m["out"] and rs["agent-base"].refused == (R.ConfigHashMismatch,)


# --- planned photo subsets and model on/off (2026-11-26 실험 축소) ------------

def with_subset(path, tmp_path, k=2, ids=None, disable_extra=False):
    """Put openhands on a planned subset (select_photos(valid, k, 0)) and optionally switch extra models off."""
    m = yaml.safe_load(Path(path).read_text())
    sub = tmp_path / f"sub{k}.txt"
    ex.write_photo_list(sub, ids if ids is not None else ex.select_photo_ids(m["root"], "valid", k, 0))
    m["photo_subsets"] = {"small": {"photos": str(sub), "selection": {"max_photos": k, "seed": 0}}}
    for c in m["conditions"]:
        if c["name"] == "openhands":
            c["photos"] = "small"
    m["conditions"].append({"name": "openhands_aci", "framework": "openhands", "aci": True, "models": ["main"],
                            "photos": "small"})
    m["comparisons"].append(["openhands_aci", "openhands"])
    if disable_extra:
        m["models"]["extra"] = [{**x, "run": False} for x in m["models"]["extra"]]
    Path(path).write_text(yaml.safe_dump(m))
    return ex.load_manifest(path)


@pytest.mark.skipif(not (REPO / "data/b-mod/valid.easy").exists(), reason="B-MOD lists not prepared")
def test_valid50_list_is_reproducible_and_inside_valid200():
    m = ex.load_manifest(REPO / "config/experiments/main.yaml")
    ids = ex.subset_photo_ids(m, "valid50")
    assert len(ids) == 50 and ids == ex.select_photo_ids(REPO / "data/b-mod", "valid", 50, 0)
    assert m["photo_subsets"]["valid50"]["selection"] == {"max_photos": 50, "seed": 0}
    main = ex.read_photo_list(REPO / m["photos"])
    assert set(ids) <= set(main)
    ex.check_photo_subsets({**m, "root": str(REPO / "data/b-mod"),
                            "photo_subsets": {"valid50": {**m["photo_subsets"]["valid50"],
                                                          "photos": str(REPO / "config/experiments/valid50_seed0.txt")}}},
                           main)


def test_main_manifest_reduced_matrix():
    m = ex.load_manifest(REPO / "config/experiments/main.yaml")
    cells = ex.expand_cells(m, main_model="qwen3.6:35b-a3b")
    for c in cells:
        assert c.photo_subset == (None if c.framework == "agent-base" else "valid50")
    # extra gateway models are defined (agent-base pair only) but switched off until their number is decided
    extra = [c for c in cells if c.model.get("endpoint") == "gateway"]
    assert {c.condition for c in extra} == {"agentbase", "agentbase_aci"} and not any(c.enabled for c in extra)
    assert {c.model_id for c in extra} == {"claude-haiku-5.5", "gpt-5-nano"}
    assert all(c.enabled for c in cells if c.model.get("endpoint") == "local")
    # run priority: agent-base core rows first
    assert [c["name"] for c in m["conditions"]][:2] == ["agentbase", "agentbase_aci"]


def test_subset_cells_run_and_resume_only_their_photos(setup, tmp_path):
    path, m = setup
    m = with_subset(path, tmp_path, k=2)
    sub = ex.subset_photo_ids(m, "small")
    assert len(sub) == 2 and set(sub) < set(ex.read_photo_list(m["photos"]))
    status = {(c, mdl): (s, d) for c, mdl, _, s, d in go(path, FakeRunner(), dry_run=True)}
    assert "run=2" in status[("openhands", "qwen3.8:27b")][1]
    assert "run=4" in status[("agentbase", "qwen3.8:27b")][1]
    r = FakeRunner()
    ex.cmd_run(run_ns(path, only=["openhands"]), runners={"openhands": r}, baseline_fn=lambda ns: None,
               version_of=versions, engine_settings_of=engine_settings)
    assert sorted(p for p, _ in r.calls) == sorted(sub)
    for p in set(ex.read_photo_list(m["photos"])) - set(sub):  # photos outside the subset are never touched
        assert not ex.photo_dir(m["out"], "openhands", "qwen3.8:27b", "easyocr", 0, p).exists()


def test_subset_list_must_match_select_photos_and_lie_inside_the_list(setup, tmp_path):
    path, m = setup
    photos = ex.read_photo_list(m["photos"])
    m = with_subset(path, tmp_path, k=2)
    ex.check_photo_subsets(m, photos)
    wrong = [p for p in photos if p not in ex.subset_photo_ids(m, "small")][:2]
    m2 = with_subset(path, tmp_path, k=2, ids=wrong)
    with pytest.raises(SystemExit, match="differs from select_photos"):
        ex.check_photo_subsets(m2, photos)
    with pytest.raises(SystemExit):
        go(path, FakeRunner())
    m3 = with_subset(path, tmp_path, k=2)
    with pytest.raises(SystemExit, match="not in"):
        ex.check_photo_subsets(m3, photos[:1])
    raw = yaml.safe_load(Path(path).read_text())
    raw["conditions"][0]["photos"] = "nope"
    Path(path).write_text(yaml.safe_dump(raw))
    with pytest.raises(SystemExit, match="photo subset 'nope'"):
        ex.load_manifest(path)


def test_disabled_models_are_neither_run_nor_reported(setup, tmp_path):
    path, m = setup
    m = with_subset(path, tmp_path, disable_extra=True)
    r = FakeRunner()
    status = {(c, mdl): s for c, mdl, _, s, _ in go(path, r)}
    assert status[("agentbase", "gpt-5-nano")].startswith("disabled")
    assert status[("agentbase", "qwen3.8:27b")] == "ok"
    assert not (Path(m["out"]) / "agentbase" / "gpt-5-nano").exists()
    rows = ex.collect_rows(m, refs_of(m))
    assert not any(row.model == "gpt-5-nano" for row in rows)
    # switching it on again makes it part of the matrix
    m["models"]["extra"] = [{**x, "run": True} for x in m["models"]["extra"]]
    assert any(c.model_id == "gpt-5-nano" and c.enabled for c in ex.expand_cells(m))


def test_report_scores_and_pairs_subset_rows_on_their_photos(filled, tmp_path):
    path, m, aci, plain = filled
    m = with_subset(path, tmp_path, k=2)
    sub = ex.subset_photo_ids(m, "small")
    oh, oha = cell(m, "openhands"), cell(m, "openhands_aci")
    fill_cell(m, oh, {p: ("submitted", perfect(p), {}) for p in sub})
    fill_cell(m, oha, {sub[0]: ("submitted", perfect(sub[0]), {}), sub[1]: ("not_submitted", None, {})})
    refs = refs_of(m)
    rows = ex.collect_rows(m, refs)
    by = {r.row_id: r for r in rows}
    o = by["openhands_aci__qwen3.8-27b__r0"]
    assert o.photos == sub and not o.subset and o.photo_subset == "small"
    st = ex.status_summary(o)
    assert (st["n_photos"], st["submitted"], st["not_submitted"], st["submission_rate"]) == (2, 1, 1, 0.5)
    rep = ex.build_report(m, refs, rows, n_boot=200)
    paired = {(t["a"], t["b"]): t for t in rep["paired"]}
    assert paired[("openhands_aci__qwen3.8-27b__r0", "openhands__qwen3.8-27b__r0")]["n_photos"] == 2
    assert paired[("openhands_aci__qwen3.8-27b__r0", "none")]["n_photos"] == 2
    assert paired[("agentbase_aci__qwen3.8-27b__r0", "none")]["n_photos"] == 4
    t = rep["photo_subsets"]["small"]
    ids = {r["row_id"] for r in t["rows"]}
    assert {"none", "agentbase_aci__qwen3.8-27b__r0", "openhands__qwen3.8-27b__r0"} <= ids
    agentbase_on_sub = next(r for r in t["rows"] if r["row_id"] == "agentbase__qwen3.8-27b__r0")
    n_sub = sum(len(gt) for p in sub for _, _, gt in PHOTOS[p])
    assert agentbase_on_sub["metrics"]["all"]["n_chars"] == n_sub
    text = ex.render_report(rep)
    assert "(small: 2 of 4 listed photos)" in text and "## Rows on the small photos" in text
    assert "(subset)" not in text and "preliminary" not in text


# --- AgenticIR model column (W4 stand-in marking) ---------------------------

def write_agenticir(m, describe):
    write_baseline(m, "agenticir", {p: {} for p in PHOTOS})
    out = ex.baseline_dir(m, "agenticir") / "metrics.json"
    doc = json.loads(out.read_text())
    doc["meta"].update(method="agenticir", describe=describe)
    out.write_text(json.dumps(doc))


def test_agenticir_model_column_reads_run_baseline_meta(setup):
    path, m = setup
    m["baselines"]["methods"] = ["none", "agenticir"]
    refs = refs_of(m)
    role = lambda model, stand_in: {"backend": "ollama", "model": model, "stand_in": stand_in}
    cases = [
        ({"vlm": role("qwen3.8:27b", True), "llm": role("qwen3.8:27b", True)}, "stand-in: qwen3.8:27b (VLM, LLM)"),
        ({"vlm": role("qwen3.8:27b", True), "llm": role("qwen3.6:35b-a3b", True)},
         "stand-in: VLM qwen3.8:27b, LLM qwen3.6:35b-a3b"),
        ({"vlm": role("depictqa", False), "llm": role("gpt-4", False)}, "original paper setting"),
        ({"vlm": role("depictqa", False), "llm": role("qwen3.8:27b", True)}, "stand-in flags"),
        ({"method": "agenticir"}, "unknown (models not recorded in metrics.json)"),
    ]
    for describe, expect in cases:
        write_agenticir(m, describe)
        row = ex.collect_baseline_row(m, "agenticir", refs, "baseline")
        assert row.model.startswith(expect), (describe, row.model)
        text = ex.render_report(ex.build_report(m, refs, ex.collect_rows(m, refs), n_boot=50))
        if expect == "original paper setting":
            assert "did not run with the original paper models" not in text
        else:
            assert "did not run with the original paper models" in text and row.model in text


# --- AgenticIR failed photos (run_baseline meta.failed_photos, C6) ----------

def write_failed_agenticir(m, ids, failed):
    """run_baseline (resume) output: failed photos left out of lines.jsonl, listed in meta.failed_photos."""
    write_baseline(m, "agenticir", {p: {} for p in ids if p not in failed})
    out = ex.baseline_dir(m, "agenticir") / "metrics.json"
    doc = json.loads(out.read_text())
    doc["meta"].update(method="agenticir", n_photos=len(ids), failed_photos={p: "RuntimeError: server down" for p in failed})
    out.write_text(json.dumps(doc))


def test_agenticir_failed_photo_is_scored_as_missing_not_subset(setup):
    path, m = setup
    m["baselines"]["methods"] = ["none", "agenticir"]
    refs = refs_of(m)
    ids = list(refs)
    write_baseline(m, "none", {p: {} for p in ids})
    write_failed_agenticir(m, ids, [ids[-1]])
    row = ex.collect_baseline_row(m, "agenticir", refs, "baseline")
    assert row.photos == ids and not row.subset and row.failed == [ids[-1]]
    rep = ex.build_report(m, refs, ex.collect_rows(m, refs), n_boot=50)
    r = next(x for x in rep["rows"] if x["name"] == "agenticir")
    n_lost = len(refs[ids[-1]])
    assert r["n_photos"] == len(ids) and not r["subset"]
    assert r["metrics"]["all"]["n_missing"] == n_lost
    assert r["metrics"]["all"]["char_errors"] == sum(len(l.text) for l in refs[ids[-1]])
    assert r["failed_photos"] == [ids[-1]] and r["completion_rate"] == pytest.approx(3 / 4)
    # the row stays in the paired comparisons against the reference (same photos)
    assert any(t["a"] == "agenticir" and t["n_photos"] == len(ids) for t in rep["paired"])
    text = ex.render_report(rep)
    main = [l for l in text.split("## Main table")[1].split("##")[0].splitlines() if "stand" in l or "unknown" in l]
    assert len(main) == 1 and "(subset)" not in main[0] and main[0].endswith("| 75.00% |")
    assert "failed photos (scored as missing)" in text and "| 4 | 1 (25.00%) |" in text
    # methods without failed_photos keep "−"
    none_row = next(x for x in rep["rows"] if x["name"] == "none")
    assert "failed_photos" not in none_row


def test_baseline_without_records_for_some_photos_stays_subset(setup):
    """Photos never run (neither in lines.jsonl nor failed) keep the row preliminary."""
    path, m = setup
    m["baselines"]["methods"] = ["none", "agenticir"]
    refs = refs_of(m)
    ids = list(refs)
    write_failed_agenticir(m, ids[:3], [ids[2]])  # ids[3] never run
    row = ex.collect_baseline_row(m, "agenticir", refs, "baseline")
    assert row.photos == ids[:3] and row.subset and row.failed == [ids[2]]


def test_failed_photo_outside_list_excludes_row(setup):
    path, m = setup
    refs = refs_of(m)
    ids = list(refs)
    write_failed_agenticir(m, ids, [])
    out = ex.baseline_dir(m, "agenticir") / "metrics.json"
    doc = json.loads(out.read_text())
    doc["meta"]["failed_photos"] = {"elsewhere": "x"}
    out.write_text(json.dumps(doc))
    assert ex.collect_baseline_row(m, "agenticir", refs, "baseline") is None


def test_baseline_run_retries_failed_photos_in_the_same_path(setup):
    path, m = setup
    photos = ex.read_photo_list(m["photos"])
    calls = []

    def run_fn(ns):  # W4 resume: reuse finished photos, retry the failed one (succeeds now)
        calls.append(ns)
        write_failed_agenticir(m, photos, [])

    write_failed_agenticir(m, photos, [photos[-1]])
    assert ex.run_baseline_method(m, "agenticir", photos, run_fn, dry_run=True) == "dry-run: would retry 1 failed photos"
    assert ex.run_baseline_method(m, "agenticir", photos, run_fn) == "ok (retried 1 failed photos)"
    assert len(calls) == 1 and calls[0].out == str(ex.baseline_dir(m, "agenticir")) and calls[0].method == "agenticir"
    assert ex.run_baseline_method(m, "agenticir", photos, run_fn) == "skipped (complete)"

    # still failing after the retry: reported, not hidden
    write_failed_agenticir(m, photos, [photos[0]])
    status = ex.run_baseline_method(m, "agenticir", photos, lambda ns: calls.append(ns))
    assert status == "ok (retried 1 failed photos); 1 photos failed (scored as missing, C6)" and len(calls) == 2


def test_baseline_run_refuses_other_photo_set_even_with_failed_photos(setup):
    path, m = setup
    photos = ex.read_photo_list(m["photos"])
    calls = []
    write_failed_agenticir(m, photos[:3], [photos[2]])  # covers 3 of 4 listed photos
    assert ex.run_baseline_method(m, "agenticir", photos, calls.append).startswith("refused")
    write_failed_agenticir(m, photos, [photos[0]])
    doc_path = ex.baseline_dir(m, "agenticir") / "metrics.json"
    doc = json.loads(doc_path.read_text())
    doc["meta"]["failed_photos"]["elsewhere"] = "x"  # failed photo outside the list
    doc_path.write_text(json.dumps(doc))
    assert ex.run_baseline_method(m, "agenticir", photos, calls.append).startswith("refused")
    assert calls == []


def test_subset_table_uses_completion_rate_key_for_comparison_methods(setup, tmp_path):
    """Subset table: comparison methods report completion_rate (output completion), agents submission_rate."""
    path, m = setup
    m = with_subset(path, tmp_path, k=2)
    m["baselines"]["methods"] = ["none", "agenticir"]
    refs = refs_of(m)
    ids = list(refs)
    sub = ex.subset_photo_ids(m, "small")
    write_baseline(m, "none", {p: {} for p in ids})
    write_failed_agenticir(m, ids, [sub[0]])
    c = next(x for x in ex.expand_cells(m) if x.condition == "openhands")
    fill_cell(m, c, {p: ("submitted", None, {}) for p in sub})
    rep = ex.build_report(m, refs, ex.collect_rows(m, refs), n_boot=50)
    t = rep["photo_subsets"]["small"]["rows"]
    a = next(x for x in t if x["row_id"] == "agenticir")
    assert "submission_rate" not in a and a["completion_rate"] == pytest.approx(1 / 2)
    none = next(x for x in t if x["row_id"] == "none")
    assert "submission_rate" not in none and "completion_rate" not in none
    oh = next(x for x in t if x["row_id"].startswith("openhands__"))
    assert oh["submission_rate"] == 1.0 and "completion_rate" not in oh
    text = ex.render_report(rep)
    assert text.count(ex.COMPLETION_NOTE) == 2  # under the main table and the subset table
    part = text.split("## Rows on the small photos")[1].split("\n## ")[0]
    assert any(l.startswith("| AgenticIR") or "agenticir" in l.lower() for l in part.splitlines() if l.endswith("| 50.00% |"))
