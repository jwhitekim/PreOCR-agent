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
