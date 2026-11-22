import json
from pathlib import Path

import pytest
import yaml

from preocragent.agent import signals as sig
from preocragent.agent.agent import AgentConfig
from preocragent.run import experiment as ex

from test_agent import CONFIG, lines, make_agent, plan  # noqa: E402


def write_root(root: Path, n_photos=4):
    for s in ("train", "valid", "test"):
        for d in ("easy", "medium", "hard"):
            rows = [f"p{i}.jpg_rec_l0000.jpg text" for i in range(n_photos)] if (s, d) == ("valid", "easy") else []
            (root / f"{s}.{d}").write_text("\n".join(rows))


def write_run(out: Path, cer: float, n_photos: int, settings=None, gt=False, ocr=10, vlm=0):
    out.mkdir(parents=True, exist_ok=True)
    agg = {"cer": cer, "wer": cer * 2, "n_lines": n_photos, "n_missing": 0}
    meta = {"n_photos": n_photos, "split": "valid", "ocr_calls": ocr * n_photos, "vlm_calls": vlm * n_photos,
            "seconds": 2.0 * n_photos, "engine_settings": settings or {"psm": 7}, "uses_ground_truth": gt}
    (out / "metrics.json").write_text(json.dumps({"easy": agg, "all": agg, "meta": meta}))


@pytest.fixture
def manifest(tmp_path):
    root = tmp_path / "bmod"
    root.mkdir()
    write_root(root)
    m = {"split": "valid", "max_photos": None, "seed": 0, "engines": ["fake"], "root": str(root),
         "out": str(tmp_path / "exp"),
         "runs": [{"name": "none", "kind": "baseline", "method": "none"},
                  {"name": "agent", "kind": "agent", "config": "c.yaml"},
                  {"name": "agent_no_reflection", "kind": "agent", "config": "c.yaml", "ablation": True},
                  {"name": "oracle", "kind": "baseline", "method": "oracle", "max_photos": 2}]}
    path = tmp_path / "m.yaml"
    path.write_text(yaml.safe_dump(m))
    return path, m


def test_report_separates_sections_and_flags_subsets(manifest):
    path, m = manifest
    write_run(ex.run_dir(m, "fake", "none"), 0.30, 4)
    write_run(ex.run_dir(m, "fake", "agent"), 0.25, 4, vlm=3)
    write_run(ex.run_dir(m, "fake", "agent_no_reflection"), 0.28, 4, vlm=1)
    write_run(ex.run_dir(m, "fake", "oracle"), 0.10, 2, gt=True, ocr=400)
    rows = ex.collect(ex.load_manifest(path))
    by = {r["run"]: r for r in rows}
    assert by["oracle"]["upper_bound"] and by["oracle"]["subset"] and not by["agent"]["subset"]
    assert by["agent"]["vlm_per_photo"] == 3 and by["oracle"]["ocr_per_photo"] == 400
    text = ex.render_report(rows)
    rq1 = text.split("### Ablations")[0]
    assert "| agent |" in rq1 and "oracle" not in rq1 and "agent_no_reflection" not in rq1
    assert "oracle (subset)" in text.split("Upper bound")[1] and "preliminary" in text
    assert "Warning" not in text


def test_report_warns_when_ocr_settings_differ(manifest):
    path, m = manifest
    write_run(ex.run_dir(m, "fake", "none"), 0.3, 4, settings={"psm": 7})
    write_run(ex.run_dir(m, "fake", "agent"), 0.2, 4, settings={"psm": 6})
    assert "different OCR settings" in ex.render_report(ex.collect(ex.load_manifest(path)))


def test_run_skips_finished_and_records_failures(manifest, monkeypatch, capsys):
    path, m = manifest
    write_run(ex.run_dir(m, "fake", "none"), 0.3, 4)
    from preocragent.run import run_agent, run_baseline
    called = []
    monkeypatch.setattr(run_baseline, "cmd_run", lambda ns: called.append(("baseline", ns.method, ns.max_photos)))

    def no_key(ns):
        raise SystemExit("set GEMINI_API_KEY")
    monkeypatch.setattr(run_agent, "cmd_agent", no_key)
    ex.cmd_run(type("A", (), {"manifest": path, "only": None, "force": False})())
    out = capsys.readouterr().out
    assert "skipped (exists)" in out and "failed: set GEMINI_API_KEY" in out
    assert called == [("baseline", "oracle", 2)]


def test_failures_lists_photos_worse_than_reference(tmp_path):
    def jsonl(path, rows):
        path.write_text("\n".join(json.dumps(r) for r in rows))
    base, meth = tmp_path / "b.jsonl", tmp_path / "m.jsonl"
    jsonl(base, [{"photo_id": "a", "char_errors": 2, "n_chars": 10, "difficulty": "easy"},
                 {"photo_id": "b", "char_errors": 5, "n_chars": 10, "difficulty": "hard"}])
    jsonl(meth, [{"photo_id": "a", "char_errors": 4, "n_chars": 10, "difficulty": "easy", "plan": "otsu:2"},
                 {"photo_id": "b", "char_errors": 1, "n_chars": 10, "difficulty": "hard", "plan": "resize:2"}])
    rows = ex.failures(ex.photo_cer(base), ex.photo_cer(meth))
    assert [(r["photo_id"], r["choice"]) for r in rows] == [("a", "otsu:2")]
    assert rows[0]["delta"] == pytest.approx(0.2)


def test_rq2_analysis_evaluates_frozen_config_by_difficulty():
    from test_signals import synthetic_records
    cfg = sig.ScoreConfig(0.5, True, 0.0)
    frozen = dict(cfg.__dict__)
    res = ex.rq2_analysis(synthetic_records(), cfg, {"p1": "easy", "p2": "hard"})
    assert set(res) == {"all", "easy", "hard"}
    assert res["all"]["pairwise_agreement"] == 1.0 and res["all"]["mean_within_photo_spearman"] > 0.9
    assert cfg.__dict__ == frozen


def test_spearman():
    assert ex.spearman([1, 2, 3], [10, 20, 30]) == pytest.approx(1.0)
    assert ex.spearman([1, 2, 3], [3, 2, 1]) == pytest.approx(-1.0)


def test_no_reflection_ablation_takes_first_plan_without_signal_check():
    # median:1 does not improve the signals, yet it is kept and the loop stops
    agent, model, _ = make_agent([plan(("median", 1)), plan(("resize", 2))], reflection=False)
    res = agent.run("p1", lines())
    assert res.best.plan_name == "median:1" and res.trajectory["stop_reason"] == "single_decision"
    assert model.n_calls == 1


def test_ablation_configs_exist_and_differ_only_where_intended():
    d = Path(CONFIG).parent
    base = AgentConfig.load(d / "default.yaml")
    nr, io = AgentConfig.load(d / "no_reflection.yaml"), AgentConfig.load(d / "image_only.yaml")
    assert (nr.reflection, nr.include_ocr) == (False, True)
    assert (io.reflection, io.include_ocr) == (True, False)
    for other in (nr, io):
        assert other.max_evaluations == base.max_evaluations and other.model_id == base.model_id
