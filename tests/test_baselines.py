import argparse
import ast
from pathlib import Path

import numpy as np
import pytest

from preocragent.baselines import bui, fixed, oracle
from preocragent.baselines.base import PlanBaseline, Unprocessed
from preocragent.environment.bmod import Line
from preocragent.environment.engines import OcrResult
from preocragent.run import run_baseline as rb
from preocragent.tools import filters

GOOD, BAD = "the pose of the object", "tha pnse uf tbe ohject"


class FakeEngine:
    """Correct text only for upscaled grayscale input; counts calls."""

    name = "fake"

    def __init__(self):
        self.calls = 0

    def settings(self):
        return {"engine": "fake", "psm": 7}

    def __call__(self, img):
        self.calls += 1
        return OcrResult(GOOD if img.shape[1] >= 800 else BAD, [0.9])


def photos(n_photos=2, n_lines=3):
    rng = np.random.default_rng(0)
    out, lines = [], []
    for p in range(n_photos):
        group = [Line(f"p{p}.jpg_rec_l{i:04d}.jpg", "easy", GOOD) for i in range(n_lines)]
        ims = [(rng.random((48, 400, 3)) * 255).astype(np.uint8) for _ in group]
        out.append((f"p{p}", group, ims))
        lines += group
    return lines, out


def test_unprocessed_returns_input_and_fixed_pipeline_has_no_step_limit():
    ims = photos()[1][0][2]
    assert Unprocessed().process("p", ims) is ims
    plan = fixed.to_plan(fixed.DEFAULT)
    assert len(plan) == 5
    out = PlanBaseline("fixed", plan).process("p", ims)
    assert out[0].ndim == 2 and out[0].shape[1] == 800


def test_fixed_stage_order_follows_tesseract_docs():
    assert [s for s, _ in fixed.STAGES] == ["resize", "binarize", "denoise", "morphology", "deskew"]
    for (stage, options), default in zip(fixed.STAGES, fixed.DEFAULT):
        assert default in options


def test_fixed_coordinate_descent_finds_optimum_and_caches():
    target = ("resize:3", "adaptive:2", "median:1", "morph_close:2", "deskew:1")
    calls = []

    def cer_of(plan):
        calls.append(filters.format_plan(plan))
        names = filters.format_plan(plan).split(",")
        return sum(a != b for a, b in zip(names, target)) / 10

    choice, history = fixed.fit(cer_of)
    assert choice == target
    assert len(calls) == len(set(calls)) == len(history)


def _records():
    # p0: resize:2 best; p1: none best (ties broken to the earlier candidate)
    recs = []
    for pid, best in (("p0", "resize:2"), ("p1", "none")):
        for plan in bui.CANDIDATES:
            recs.append({"photo_id": pid, "plan": plan, "char_errors": 1 if plan == best else 5, "n_chars": 10})
    return recs


def test_bui_labels_and_candidates():
    assert bui.CANDIDATES[0] == "none" and len(bui.CANDIDATES) == 1 + len(filters.TOOLS)
    photos_ = {}
    for r in _records():
        photos_.setdefault(r["photo_id"], {})[r["plan"]] = r
    assert bui.best_plan_labels(photos_) == {"p0": "resize:2", "p1": "none"}


def test_bui_cnn_trains_and_selects_one_candidate(tmp_path):
    rng = np.random.default_rng(1)
    dark = [(rng.random((48, 400)) * 60).astype(np.uint8) for _ in range(8)]
    light = [(200 + rng.random((48, 400)) * 55).astype(np.uint8) for _ in range(8)]
    model, info = bui.train({"d": dark, "l": light}, {"d": "clahe:2", "l": "none"}, epochs=30, device="cpu")
    sel = bui.BuiSelector(model, device="cpu")
    assert sel.choose(dark) == "clahe:2" and sel.choose(light) == "none"
    out = sel.process("d", dark)
    assert sel.last_choice == "clahe:2" and len(out) == len(dark)
    sel.save(tmp_path / "m.pt")
    assert bui.BuiSelector.load(tmp_path / "m.pt").choose(light) == "none"
    assert info["n_lines"] == 16


def test_oracle_search_range_and_tie_break():
    assert len(oracle.CANDIDATES) == 1 + 3 * len(filters.TOOLS)
    assert oracle.select({"median:1": (2, 10), "none": (2, 10), "resize:2": (5, 10)}) == "none"
    assert oracle.select({"none": (5, 10), "resize:3": (1, 10)}) == "resize:3"


def test_all_methods_share_engine_settings_and_count_ocr_calls(tmp_path):
    lines, ph = photos()
    engine = FakeEngine()
    sel = bui.BuiSelector(bui.SelectorCNN(), device="cpu")
    metas = {}
    for name, base in [("none", Unprocessed()), ("fixed", PlanBaseline("fixed", filters.parse_plan("resize:2"))),
                       ("bui", sel), ("oracle", None)]:
        before = engine.calls
        m = rb.run_method(name, base, engine, "fake", lines, ph, tmp_path / name)
        metas[name] = m["meta"]
        assert m["meta"]["ocr_calls"] == engine.calls - before
    assert len({str(m["engine_settings"]) for m in metas.values()}) == 1
    assert metas["oracle"]["ocr_calls"] == len(lines) * len(oracle.CANDIDATES)
    assert metas["oracle"]["uses_ground_truth"] and not metas["fixed"]["uses_ground_truth"]
    assert m["all"]["cer"] == 0.0  # oracle finds the upscaling plans
    assert (tmp_path / "fixed" / "predictions.txt").exists()


def test_fit_refuses_held_out_split():
    a = argparse.Namespace(split="valid", method="fixed")
    with pytest.raises(SystemExit, match="held out"):
        rb.cmd_fit(a)


def test_docres_offers_only_in_scope_tasks_and_safe_loading():
    src = Path(rb.__file__).resolve().parents[1] / "baselines" / "docres.py"
    tree = ast.parse(src.read_text())
    tasks = next(n.value for n in ast.walk(tree)
                 if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "TASKS")
    assert {e.value for e in tasks.elts} == {"deshadowing", "appearance", "deblurring"}
    assert "weights_only=True" in src.read_text() and "MBD" not in src.read_text().split('"""')[2]


class SpyBaseline:
    """Records exactly what the runner hands to a baseline."""

    name = "spy"

    def __init__(self):
        self.seen = []

    def process(self, photo_id, images):
        self.seen.append((photo_id, images))
        return images

    def describe(self):
        return {"method": self.name}


def test_runner_gives_baselines_only_photo_id_and_images(tmp_path):
    lines, ph = photos()
    spy = SpyBaseline()
    m = rb.run_method("spy", spy, FakeEngine(), "fake", lines, ph, tmp_path / "spy")
    assert len(spy.seen) == len(ph)
    for (pid, ims), (exp_pid, group, _) in zip(spy.seen, ph):
        assert pid == exp_pid and isinstance(pid, str)
        assert all(isinstance(im, np.ndarray) for im in ims)
        assert all(l.text not in pid for l in group)
    assert m["meta"]["uses_ground_truth"] is False
    assert m["meta"]["ocr_calls"] == len(lines)


def test_saved_configs_record_their_own_engine_and_share_settings_per_engine():
    root = Path(rb.__file__).resolve().parents[2]
    by_engine = {}
    for path in sorted((root / "config/baselines").glob("*.yaml")):
        engine = path.stem.rsplit("_", 1)[1]
        settings = rb.load_yaml(path)["fit"]["engine_settings"]
        assert settings["engine"] == engine, path.name
        assert rb.load_yaml(path)["fit"]["split"] == "train", path.name
        by_engine.setdefault(engine, []).append(settings)
    for engine, all_settings in by_engine.items():
        assert all(s == all_settings[0] for s in all_settings), engine
    assert "easyocr" in by_engine


def test_docres_provenance_records_code_commit_and_weights_path():
    from preocragent.baselines import docres

    info = docres.provenance()
    assert info["weights"] == ".tools/DocRes/checkpoints/docres.pkl"
    if (docres.DOCRES_DIR / ".git").exists():
        assert len(info["code_commit"]) == 40


# --- AgenticIR re-implementation (paper-only, minimal) ----------------------

from preocragent.baselines.agenticir import models as air_models  # noqa: E402
from preocragent.baselines.agenticir import tools as air_tools  # noqa: E402
from preocragent.baselines.agenticir import workflow as air  # noqa: E402


class FakeVlm:
    """Severity from a table keyed by (degradation, how many tools applied)."""

    def __init__(self, table):
        self.table, self.prompts, self.images = table, [], []

    def severity(self, img, degradation):
        self.prompts.append(air_models.EVAL_PROMPT.format(degradation=degradation))
        self.images.append(img)
        return self.table.get((degradation, int(img[0, 0, 0])), "very low")

    def compare(self, a, b):
        self.prompts.append(air_models.COMPARE_PROMPT)
        return "B" if b[0, 0, 1] > a[0, 0, 1] else "A"

    def describe(self):
        return {"model": "fake-vlm", "stand_in": True}


class FakeLlm:
    def __init__(self):
        self.calls = []

    def schedule(self, degradations, agenda, experience, failed=None):
        self.calls.append((list(agenda), failed))
        return list(agenda), "{}"

    def describe(self):
        return {"model": "fake-llm", "stand_in": True}


def fake_run_tool(spec, img):
    """Channel 0 counts applied tools; channel 1 encodes the tool's index (quality for PickBest)."""
    out = img.copy()
    out[..., 0] = min(int(img[0, 0, 0]) + 1, 255)
    out[..., 1] = air_tools.TOOLBOX.index(spec)
    return out


def _agent(table, **kw):
    return air.AgenticIR(FakeVlm(table), FakeLlm(), run_tool=fake_run_tool, **kw)


def _img(h=200, w=200):
    return np.zeros((h, w, 3), np.uint8)


def test_agenticir_parses_tab7_answers():
    assert air_models.parse_severity("Very low.") == "very low"
    assert air_models.parse_severity("low") == "low"
    assert air_models.parse_severity("The severity is very high") == "very high"
    assert air_models.parse_severity("medium, not high") == "medium"
    assert air_models.parse_severity("unclear") is None
    assert air_models.parse_choice("Image B") == "B" and air_models.parse_choice("A") == "A"


def test_agenticir_accepts_very_low_immediately_and_low_after_pick_best():
    # noise present in the input (0 tools applied); after one tool: low; after another: very low never
    agent = _agent({("noise", 0): "high", ("noise", 1): "low"})
    tr = air.Trace()
    agent.restore(_img(), tr)
    tools = [e for e in tr.events if e["event"] == "tool"]
    assert [e["tool"] for e in tools] == ["swinir_dn15", "swinir_dn50", "restormer_dn"]  # all tried, none very low
    assert any(e["event"] == "pick_best" for e in tr.events)
    assert tr.events[-1]["applied"] == ["denoising"]


def test_agenticir_rolls_back_and_reschedules_with_failed_tries():
    # dark+noise; denoising first never succeeds from the input, so the agent must reschedule
    table = {("noise", 0): "high", ("dark", 0): "high", ("noise", 1): "high", ("dark", 1): "very low",
             ("noise", 2): "very low"}
    agent = _agent(table)
    tr = air.Trace()
    agent.restore(_img(), tr)
    assert agent.llm.calls[0][1] is None
    assert any(failed for _, failed in agent.llm.calls[1:])
    assert any(e["event"] == "rollback" for e in tr.events)


def test_agenticir_low_resolution_is_judged_by_size_not_vlm():
    agent = _agent({})
    tr = air.Trace()
    found = agent.evaluate(_img(48, 400), tr)
    assert found == ["low resolution"]
    assert not any("low resolution" in p for p in agent.vlm.prompts)


def test_agenticir_respects_tool_call_budget():
    table = {(d, n): "very high" for d in air_tools.DEGRADATIONS for n in range(50)}
    agent = _agent(table, max_tool_calls=5)
    tr = air.Trace()
    agent.restore(_img(), tr)
    assert tr.events[-1]["tool_calls"] <= 5


def test_agenticir_stack_roundtrip_with_upscaling():
    ims = [np.full((48, w, 3), i * 40, np.uint8) for i, w in enumerate((100, 300, 250))]
    page, spans = air.stack(ims)
    back = air.unstack(page, page.shape, spans)
    assert [b.shape for b in back] == [i.shape for i in ims] and all((b == i).all() for b, i in zip(back, ims))
    big = cv2_resize4(page)
    back4 = air.unstack(big, page.shape, spans)
    assert [b.shape[:2] for b in back4] == [(192, 400), (192, 1200), (192, 1000)]


def cv2_resize4(img):
    import cv2

    return cv2.resize(img, (img.shape[1] * 4, img.shape[0] * 4), interpolation=cv2.INTER_NEAREST)


def test_agenticir_gets_only_images_and_never_sends_transcriptions(tmp_path):
    lines, ph = photos(n_photos=1, n_lines=3)
    agent = _agent({("noise", 0): "high"}, input_mode="line")
    m = rb.run_method("agenticir", agent, FakeEngine(), "fake", lines, ph, tmp_path / "air")
    texts = agent.vlm.prompts + [str(c) for c in agent.llm.calls] + [agent.experience]
    assert not any(l.text in t or l.line_id in t for l in lines for t in texts)
    assert m["meta"]["uses_ground_truth"] is False and m["meta"]["ocr_calls"] == 3
    assert m["meta"]["describe"]["reimplementation"] is True
    assert (tmp_path / "air" / "predictions.txt").exists()
    assert len(agent.traces) == 3


def test_agenticir_toolbox_follows_paper_tab9_tasks():
    tasks = {t.task for t in air_tools.TOOLBOX} | set(air_tools.MISSING)
    assert tasks == set(air_tools.TASK_OF.values())
    assert {t.paper_entry for t in air_tools.tools_for("brightening")} == {
        "Constant shift (+40)", "Gamma correction (2/3)", "CLAHE"}
    img = np.full((10, 10, 3), 100, np.uint8)
    assert air_tools.brighten(img, "shift").max() > img.max()


def test_agenticir_llm_server_error_falls_back_to_agenda_order(monkeypatch):
    import requests

    from preocragent.baselines.agenticir.models import OllamaLlm

    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise requests.HTTPError("500 Server Error")

    monkeypatch.setattr(requests, "post", boom)
    llm = OllamaLlm("stand-in")
    order, raw = llm.schedule(["noise"], ["denoising"], "exp", failed=["denoising"])
    assert order is None and "HTTPError" in raw
    assert llm.log[-1]["error"].startswith("HTTPError")
