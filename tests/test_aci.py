"""OCR-ACI session, guardrails, server and client (docs/specs/ocr-aci, design 9).

A fake OCR engine keeps these tests fast and GPU-free. Its confidence depends
only on how much a line was upscaled (output width / 100 px), so plans with
`resize` give controllable scores and other single tools tie with no
preprocessing.
"""

from __future__ import annotations

import ast
import inspect
import json
import os
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from preocragent.agent import signals as sig
from preocragent.aci import client, montage
from preocragent.aci.montage import make_montage, montage_indices
from preocragent.aci.server import make_server, photo_id_of
from preocragent.aci.session import AciConfig, Components, PhotoSession, resolve_plan
from preocragent.environment.engines import OcrResult
from preocragent.tools import filters

ROOT = Path(__file__).resolve().parents[1]
PHOTO = "6e0c439b6ee91bfd606bcee3d3649505"
WIDTH = 100
SCORE_CFG = sig.ScoreConfig(weight_confidence=0.5, coverage=True, min_gain=0.0)
TRY_KEYS = {"status", "attempt", "plan", "applied", "score", "best_score", "best_attempt", "improved",
            "signals", "lines", "budget", "finished", "finished_reason", "error", "message"}


class FakeEngine:
    """Confidence by upscale factor; text 'hello world' unless `erase` is hit."""

    def __init__(self, conf=None, erase=()):
        self.conf = conf or {1.0: 0.50, 1.5: 0.60, 2.0: 0.70, 3.0: 0.40}
        self.erase = set(erase)
        self.calls: list[tuple[int, ...]] = []

    def __call__(self, image):
        self.calls.append(image.shape)
        scale = round(image.shape[1] / WIDTH, 2)
        if scale in self.erase:
            return OcrResult("hello", [self.conf.get(scale, 0.5)])
        return OcrResult("hello world", [self.conf.get(scale, 0.5)])


def line_ids(n, photo=PHOTO):
    return [f"{photo}.jpg_rec_l{i:04d}.jpg" for i in range(1, n + 1)]


def line_images(n):
    out = []
    for i in range(n):
        img = np.full((48, WIDTH, 3), 230, np.uint8)
        cv2.putText(img, f"L{i}", (5, 35), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (30, 30, 30), 2)
        out.append(img)
    return out


def make_session(n=9, cfg=None, engine=None, tmp_path=None, **kw):
    engine = engine or FakeEngine()
    sub = (tmp_path / "submission.json") if tmp_path is not None else None
    s = PhotoSession(line_ids(n), line_images(n), engine, SCORE_CFG, cfg or AciConfig(),
                     submission_path=sub, **kw)
    return s, engine


# --- config ----------------------------------------------------------------

def test_default_yaml_matches_first_values():
    cfg = AciConfig.load(ROOT / "config/aci/default.yaml")
    assert cfg == AciConfig()
    assert (cfg.attempts_max, cfg.max_no_improve, cfg.max_format_errors, cfg.montage_lines,
            cfg.max_plan_steps) == (6, 2, 2, 6, 3)
    assert cfg.components == Components(True, True, True, True)
    assert cfg.enabled_tools() == ["view_photo", "try_plan", "get_history", "submit"]


def test_config_rejects_unknown_keys():
    with pytest.raises(ValueError):
        AciConfig.from_dict({"components": {"feedbak": False}})
    with pytest.raises(ValueError):
        AciConfig.from_dict({"budget": {"attempts": 5}})


def test_client_and_package_init_use_stdlib_only():
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    for rel in ("preocragent/aci/__init__.py", "preocragent/aci/client.py"):
        tree = ast.parse((ROOT / rel).read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"{rel} uses a relative import"
                mods = [node.module]
            else:
                continue
            for m in mods:
                assert m.split(".")[0] in stdlib, f"{rel} imports {m}"


# --- 1. view_photo and montage (AciPhotoObservation) -----------------------

def test_montage_indices_follow_linspace_rule():
    assert montage_indices(9, 6) == [0, 2, 3, 5, 6, 8]  # design 9 example l0001,l0003,...,l0009
    assert montage_indices(3, 6) == [0, 1, 2]
    assert montage_indices(1, 6) == [0]
    assert montage_indices(20, 6) == [0, 4, 8, 11, 15, 19]
    assert montage_indices(0, 6) == []


def test_make_montage_stacks_with_white_gap():
    imgs = [np.zeros((48, 100), np.uint8), np.zeros((40, 150, 3), np.uint8), np.zeros((48, 120), np.uint8)]
    png, idx = make_montage(imgs, 6)
    assert idx == [0, 1, 2]
    out = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
    assert out.shape == (48 + 8 + 40 + 8 + 48, 150, 3)
    assert (out[48:56] == 255).all()  # gap
    assert (out[:48, 100:] == 255).all()  # right padding
    assert (out[:48, :100] == 0).all()
    gray_png, _ = make_montage([np.zeros((10, 20), np.uint8)] * 9, 6)
    g = cv2.imdecode(np.frombuffer(gray_png, np.uint8), cv2.IMREAD_UNCHANGED)
    assert g.ndim == 2 and g.shape == (6 * 10 + 5 * 8, 20)


def test_view_photo_is_json_text_with_all_lines_and_tools():
    s, eng = make_session(n=9)
    v = s.view_photo()
    text = json.dumps(v)  # JSON-serialisable, no bytes
    assert "base64" not in text and "png" not in text.lower()
    assert v["photo_id"] == PHOTO and v["n_lines"] == 9
    assert v["montage_line_ids"] == [line_ids(9)[i] for i in (0, 2, 3, 5, 6, 8)]
    assert [l["line_id"] for l in v["best"]["lines"]] == line_ids(9)  # all 9 lines, not just 6
    assert v["best"]["lines"][0] == {"line_id": line_ids(9)[0], "text": "hello world", "confidence": 0.5}
    assert v["best"]["attempt"] == 0 and v["best"]["plan"] == "none"
    assert {t["tool"] for t in v["tools"]} == set(filters.TOOLS)
    resize = next(t for t in v["tools"] if t["tool"] == "resize")
    assert resize["levels"] == {"1": {"scale": 1.5}, "2": {"scale": 2.0}, "3": {"scale": 3.0}}
    assert set(resize) == {"tool", "category", "description", "levels"}
    assert v["budget"] == {"attempts_used": 1, "attempts_max": 6, "no_improve_streak": 0, "format_errors": 0}
    assert v["finished"] is False and v["finished_reason"] is None
    assert len(eng.calls) == 9  # attempt 0 OCR'd every line once; view_photo itself runs no OCR
    s.view_photo()
    assert len(eng.calls) == 9


def test_view_photo_lines_follow_line_id_order_even_if_given_unsorted():
    ids, imgs = line_ids(4), line_images(4)
    s = PhotoSession(ids[::-1], imgs[::-1], FakeEngine(), SCORE_CFG)
    assert [l["line_id"] for l in s.view_photo()["best"]["lines"]] == ids


# --- 2. try_plan: plan check and feedback (AciPlanAction) -------------------

def test_try_plan_runs_whole_plan_and_returns_structured_feedback():
    s, eng = make_session(n=9)
    r = s.try_plan([{"tool": "resize", "level": 2}, {"tool": "otsu", "level": 3}])
    assert set(r) == TRY_KEYS
    assert len(eng.calls) == 18  # 9 lines x (attempt 0 + this plan)
    assert r["status"] == "kept" and r["attempt"] == 1 and r["plan"] == "resize:2,otsu:3"
    assert r["applied"] == [{"tool": "resize", "level": 2, "params": {"scale": 2.0}},
                            {"tool": "otsu", "level": 3, "params": {"offset": 1.1}}]
    assert r["improved"] is True and r["score"] == r["best_score"] == 0.85 and r["best_attempt"] == 1
    assert r["signals"] == {"confidence": 0.7, "n_chars": 90, "n_tokens": 18, "n_dict": 18, "dict_ratio": 1.0}
    assert len(r["lines"]) == 9 and r["lines"][0]["confidence"] == 0.7
    assert r["budget"] == {"attempts_used": 2, "attempts_max": 6, "no_improve_streak": 0, "format_errors": 0}
    assert r["error"] is None and r["finished"] is False
    json.dumps(r)


@pytest.mark.parametrize("plan", ["resize:2", "resize:2 ", [{"tool": "resize", "level": 2}],
                                  [{"tool": "resize", "level": "2"}], '[{"tool": "resize", "level": 2}]'])
def test_try_plan_accepts_list_and_string_forms(plan):
    s, _ = make_session(n=2)
    assert s.try_plan(plan)["plan"] == "resize:2"


@pytest.mark.parametrize("plan", [
    "unknown:2",                                   # unknown tool
    [{"tool": "resize", "level": 4}],              # unknown level
    [{"tool": "resize", "level": 0}],
    "resize:x",                                    # malformed level
    [{"tool": "resize", "level": 2.5}],
    [{"tool": "resize", "level": True}],
    "resize:1,otsu:2,median:1,deskew:1",           # 4 steps
    [{"tool": "resize"}],                          # missing level
    {"tool": "resize", "level": 2},                # not a list
    None, 3, ["resize:2"],                         # wrong types
    "[{bad json",
    [{"tool": "resize", "level": 2, "why": "x"}],  # unknown key
    [{"tool": "resize", "params": {"scale": 2.0}}],  # free params need discrete_levels off
])
def test_invalid_plans_are_rejected_without_ocr(plan):
    s, eng = make_session(n=3)
    before = len(eng.calls)
    r = s.try_plan(plan)
    assert len(eng.calls) == before  # no preprocessing, no OCR
    assert set(r) == TRY_KEYS
    assert r["status"] == "rejected" and r["error"] == "invalid_plan"
    assert r["attempt"] is None and r["score"] is None and r["signals"] is None and r["lines"] is None
    assert r["applied"] is None and r["improved"] is None
    assert r["budget"] == {"attempts_used": 1, "attempts_max": 6, "no_improve_streak": 0, "format_errors": 1}
    assert r["best_attempt"] == 0 and r["finished"] is False
    assert "Invalid plan" in r["message"]


def test_three_steps_are_allowed():
    s, _ = make_session(n=2)
    assert s.try_plan("resize:1,otsu:2,median:1")["status"] in ("kept", "rolled_back")


@pytest.mark.parametrize("plan", ["none", "NONE", "", [], "  "])
def test_no_preprocessing_aliases_are_attempt_zero(plan):
    s, eng = make_session(n=2)
    r = s.try_plan(plan)
    assert r["status"] == "rejected" and r["error"] == "duplicate_plan" and r["plan"] == "none"
    assert len(eng.calls) == 2


# --- 3. keep / rollback guardrail (AciSignalRollback) ------------------------

def test_rollback_restores_best_plan_lines_signals_score(tmp_path):
    s, eng = make_session(n=5, tmp_path=tmp_path)
    kept = s.try_plan("resize:2")  # conf 0.7
    view_after_keep = s.view_photo()
    worse = s.try_plan("resize:3")  # conf 0.4
    assert worse["status"] == "rolled_back" and worse["improved"] is False
    assert worse["score"] == 0.7 and worse["best_score"] == kept["score"] == 0.85
    assert worse["best_attempt"] == 1 and worse["lines"][0]["confidence"] == 0.4  # feedback is of the attempt
    assert worse["message"] == "Score did not improve. The best state (attempt 1) is kept."
    assert s.view_photo()["best"] == view_after_keep["best"]
    assert s.best.plan.key == "resize:2" and s.best.signals.confidence == pytest.approx(0.7)
    assert [r.mean_confidence for r in s.best.results] == [pytest.approx(0.7)] * 5
    s.submit()
    assert json.loads((tmp_path / "submission.json").read_text()) == {
        "kind": "plan", "plan": [{"tool": "resize", "level": 2}], "attempt": 1}


def test_keep_replaces_state_consistently():
    s, _ = make_session(n=3)
    s.try_plan("resize:1")  # 0.6
    r = s.try_plan("resize:2")  # 0.7
    assert r["status"] == "kept" and r["best_attempt"] == 2
    v = s.view_photo()["best"]
    assert v["plan"] == "resize:2" and v["score"] == r["score"]
    assert [l["confidence"] for l in v["lines"]] == [0.7] * 3


def test_decision_uses_signals_improved_with_attempt0_reference(monkeypatch):
    seen = []
    real = sig.improved

    def spy(new, current, cfg, reference=None):
        seen.append(reference)
        return real(new, current, cfg, reference)

    monkeypatch.setattr(sig, "improved", spy)
    s, _ = make_session(n=2)
    s.try_plan("resize:2")
    s.try_plan("resize:3")
    assert seen == [s.reference, s.reference] and s.reference is s.states[0].signals


def test_coverage_term_is_active_through_reference():
    # resize:2 has higher confidence but erases a token; coverage must penalise it.
    eng = FakeEngine(conf={1.0: 0.5, 2.0: 0.9}, erase={2.0})
    s, _ = make_session(n=2, engine=eng)
    r = s.try_plan("resize:2")
    assert r["signals"]["n_tokens"] == 2  # half of attempt 0
    assert r["score"] == pytest.approx(round((0.5 * 0.9 + 0.5 * 1.0) * 0.5, 4))
    assert r["status"] == "rolled_back"


def test_model_explanations_cannot_change_the_decision():
    params = inspect.signature(PhotoSession.try_plan).parameters
    assert list(params) == ["self", "plan"]  # no channel for a self-assessment
    s, _ = make_session(n=2)
    with serve(s) as url:
        os.environ[client.ENV_URL] = url
        try:
            body = json.dumps({"plan": "resize:3", "improved": True, "reason": "much sharper now"}).encode()
            import urllib.request
            req = urllib.request.Request(url + "/try_plan", data=body, method="POST")
            r = json.loads(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req).read())
        finally:
            del os.environ[client.ENV_URL]
    assert r["status"] == "rolled_back" and r["best_attempt"] == 0


# --- 4. history and duplicates (AciHistorySummary) ---------------------------

def test_get_history_returns_summary_only():
    s, _ = make_session(n=3)
    s.try_plan("resize:2")
    s.try_plan("resize:3")
    h = s.get_history()
    assert set(h) == {"best", "attempts", "budget", "finished", "finished_reason"}
    assert h["best"] == {"attempt": 1, "plan": "resize:2", "score": 0.85}
    assert h["attempts"] == [
        {"attempt": 0, "plan": "none", "status": "kept", "score": 0.75},
        {"attempt": 1, "plan": "resize:2", "status": "kept", "score": 0.85},
        {"attempt": 2, "plan": "resize:3", "status": "rolled_back", "score": 0.7},
    ]
    assert "lines" not in json.dumps(h) and "signals" not in json.dumps(h)


def test_duplicate_plan_is_no_improvement_without_ocr():
    s, eng = make_session(n=3)
    s.try_plan("resize:2")
    n = len(eng.calls)
    r = s.try_plan([{"tool": "resize", "level": 2}])  # same plan, other form
    assert len(eng.calls) == n
    assert r["status"] == "rejected" and r["error"] == "duplicate_plan" and r["plan"] == "resize:2"
    assert r["budget"]["no_improve_streak"] == 1 and r["budget"]["attempts_used"] == 2
    assert r["budget"]["format_errors"] == 0
    assert "attempt 1" in r["message"]
    assert [a["attempt"] for a in s.get_history()["attempts"]] == [0, 1]


# --- 5. termination (AciTermination) -----------------------------------------

def test_budget_ends_search_and_later_plans_run_no_ocr():
    eng = FakeEngine(conf={1.0: 0.1, 1.5: 0.2, 2.0: 0.3, 3.0: 0.4})
    s, _ = make_session(n=2, engine=eng)
    seq = ["resize:1", "resize:2", "resize:3", "resize:1,resize:1", "resize:2,resize:1"]
    rs = [s.try_plan(p) for p in seq]
    assert [r["finished"] for r in rs] == [False] * 4 + [True]
    assert rs[-1]["finished_reason"] == "budget" and rs[-1]["budget"]["attempts_used"] == 6
    assert "submit()" in rs[-1]["message"]
    n, best = len(eng.calls), s.best
    r = s.try_plan("median:1")
    assert len(eng.calls) == n and s.best is best
    assert r["status"] == "finished" and r["finished_reason"] == "budget" and r["attempt"] is None
    assert r["plan"] == "median:1" and set(r) == TRY_KEYS and "submit()" in r["message"]
    assert s.try_plan("bogus:9")["status"] == "finished"  # not counted as a format error any more
    assert s.format_errors == 0


def test_no_improvement_streak_ends_search():
    s, eng = make_session(n=2)
    a = s.try_plan("resize:3")  # worse
    b = s.try_plan("median:1")  # tie -> not improved
    assert a["status"] == b["status"] == "rolled_back"
    assert b["finished"] and b["finished_reason"] == "no_improvement"
    n = len(eng.calls)
    assert s.try_plan("resize:2")["status"] == "finished" and len(eng.calls) == n


def test_kept_resets_streak_and_duplicates_count_towards_it():
    s, _ = make_session(n=2)
    assert s.try_plan("resize:3")["budget"]["no_improve_streak"] == 1
    assert s.try_plan("resize:2")["budget"]["no_improve_streak"] == 0
    r = s.try_plan("resize:2")
    assert r["error"] == "duplicate_plan" and not r["finished"]
    r = s.try_plan("none")
    assert r["error"] == "duplicate_plan" and r["finished_reason"] == "no_improvement"


def test_third_format_error_ends_search():
    s, _ = make_session(n=2)
    r1, r2 = s.try_plan("x:1"), s.try_plan("y:1")
    assert not r1["finished"] and not r2["finished"]
    r3 = s.try_plan("z:1")
    assert r3["status"] == "rejected" and r3["finished"] and r3["finished_reason"] == "format_errors"
    assert r3["budget"]["format_errors"] == 3
    assert s.try_plan("resize:2")["status"] == "finished"


def test_tie_keeps_first_reached_state():
    eng = FakeEngine(conf={1.0: 0.5, 1.5: 0.7, 2.0: 0.7})
    s, _ = make_session(n=2, engine=eng)
    s.try_plan("resize:1")
    r = s.try_plan("resize:2")  # same score
    assert r["status"] == "rolled_back" and r["best_attempt"] == 1


def test_submit_confirms_best_and_is_idempotent(tmp_path):
    s, eng = make_session(n=2, tmp_path=tmp_path)
    s.try_plan("resize:2")
    s.try_plan("resize:3")
    r = s.submit()
    assert r == {"status": "submitted", "attempt": 1, "plan": "resize:2"}
    assert json.loads((tmp_path / "submission.json").read_text()) == {
        "kind": "plan", "plan": [{"tool": "resize", "level": 2}], "attempt": 1}
    assert s.submit() == r
    n = len(eng.calls)
    after = s.try_plan("resize:1")
    assert after["status"] == "finished" and after["finished_reason"] == "submitted" and len(eng.calls) == n
    assert s.view_photo()["finished_reason"] == "submitted"
    # the submitted plan reproduces the best state through the shared filter code
    plan = filters.parse_plan(json.loads((tmp_path / "submission.json").read_text())["plan"])
    out, _ = filters.apply_plan(line_images(1)[0], plan)
    assert out.shape[1] == 2 * WIDTH


def test_submit_without_attempts_submits_no_preprocessing(tmp_path):
    s, _ = make_session(n=2, tmp_path=tmp_path)
    assert s.submit() == {"status": "submitted", "attempt": 0, "plan": "none"}
    assert json.loads((tmp_path / "submission.json").read_text()) == {"kind": "plan", "plan": [], "attempt": 0}


def test_submit_after_budget_keeps_first_finish_reason():
    s, _ = make_session(n=2)
    s.try_plan("resize:3")
    s.try_plan("median:1")
    s.submit()
    assert s.view_photo()["finished_reason"] == "no_improvement"


def test_attempt_records_have_design_fields():
    recs = []
    s, _ = make_session(n=2, on_record=recs.append)
    s.try_plan("resize:2")
    s.try_plan("bogus:1")
    s.try_plan("resize:2")
    assert [(r["attempt"], r["status"], r["error"]) for r in recs] == [
        (0, "kept", None), (1, "kept", None), (None, "rejected", "invalid_plan"), (None, "rejected", "duplicate_plan")]
    for r in recs:
        assert set(r) == {"attempt", "plan", "status", "error", "score", "signals", "lines"}
    assert recs[1]["lines"][0] == {"line_id": line_ids(2)[0], "text": "hello world", "confidence": 0.7}
    assert recs[1]["signals"]["n_tokens"] == 4


# --- 6. one photo, one plan for all lines (AciPhotoPolicy) -------------------

def test_every_line_gets_the_same_plan():
    s, eng = make_session(n=9)
    eng.calls.clear()
    s.try_plan("resize:3,otsu:2")
    assert len(eng.calls) == 9
    assert all(shape == (144, 300) for shape in eng.calls)  # 48x100 lines, all upscaled x3, gray


def test_session_ocr_input_equals_grader_apply_plan():
    """The judged image is exactly what the grader makes from the submitted plan."""
    seen = []

    class Recorder(FakeEngine):
        def __call__(self, image):
            seen.append(image.copy())
            return super().__call__(image)

    imgs = line_images(2)
    s = PhotoSession(line_ids(2), imgs, Recorder(), SCORE_CFG, AciConfig())
    s.try_plan("resize:2,otsu:2")
    for plan, start in (([], 0), (filters.parse_plan("resize:2,otsu:2"), 2)):
        for i, im in enumerate(imgs):
            expected, _ = filters.apply_plan(im, plan)
            assert np.array_equal(seen[start + i], expected)


def test_server_refuses_lines_from_two_photos():
    assert photo_id_of(line_ids(2)) == PHOTO
    with pytest.raises(SystemExit):
        photo_id_of(line_ids(2) + line_ids(1, photo="other"))


# --- 7. component toggles (AciComponentToggles) ------------------------------

SCRIPT = [("view_photo", None), ("try_plan", "resize:3"), ("try_plan", "bogus:2"), ("try_plan", "resize:2"),
          ("try_plan", "resize:2"), ("get_history", None), ("try_plan", "resize:1"), ("try_plan", "median:1"),
          ("view_photo", None), ("try_plan", "resize:1,otsu:1"), ("submit", None), ("get_history", None)]


def run_script(cfg, tmp_path, script=SCRIPT):
    s, eng = make_session(n=3, cfg=cfg, tmp_path=tmp_path)
    out = [getattr(s, name)(*(() if arg is None else (arg,))) for name, arg in script]
    return out, json.loads((tmp_path / "submission.json").read_text()), len(eng.calls)


def with_components(**kw):
    return replace(AciConfig(), components=replace(Components(), **kw))


def test_all_on_equals_default(tmp_path):
    a = run_script(AciConfig(), tmp_path)
    b = run_script(AciConfig.load(ROOT / "config/aci/default.yaml"), tmp_path)
    assert a == b


def test_feedback_off_only_hides_lines_and_signals(tmp_path):
    base, base_sub, base_ocr = run_script(AciConfig(), tmp_path)
    off, off_sub, off_ocr = run_script(with_components(feedback=False), tmp_path)
    expected = []
    for r in base:
        r = json.loads(json.dumps(r))
        if "status" in r and "budget" in r:  # try_plan
            r.pop("lines"), r.pop("signals")
        if "tools" in r:  # view_photo
            r["best"].pop("lines")
        expected.append(r)
    assert off == expected and off_sub == base_sub and off_ocr == base_ocr
    assert "score" in off[1] and off[1]["score"] is not None


def test_guardrail_off_adopts_first_valid_plan_and_ends(tmp_path):
    cfg = with_components(guardrail=False)
    base, _, _ = run_script(AciConfig(), tmp_path)
    off, sub, ocr = run_script(cfg, tmp_path)
    assert off[0] == base[0]  # view_photo before any attempt is unchanged
    first = off[1]
    assert first["status"] == "kept" and first["improved"] is None  # worse plan adopted without a check
    assert first["best_attempt"] == 1 and first["finished"] and first["finished_reason"] == "budget"
    assert all(r["status"] == "finished" for r in off[2:5] + off[6:8] + off[9:10])
    assert sub == {"kind": "plan", "plan": [{"tool": "resize", "level": 3}], "attempt": 1}
    assert ocr == 3 * 2
    # plan check still applies before the first valid plan
    s, _ = make_session(n=2, cfg=cfg)
    r = s.try_plan("bogus:1")
    assert r["status"] == "rejected" and r["error"] == "invalid_plan" and not r["finished"]


def test_discrete_levels_off_accepts_params_within_level_range(tmp_path):
    base = run_script(AciConfig(), tmp_path)
    cfg = with_components(discrete_levels=False)
    assert run_script(cfg, tmp_path) == base  # level plans behave the same
    s, eng = make_session(n=2, cfg=cfg)
    r = s.try_plan([{"tool": "resize", "params": {"scale": 2.5}}, {"tool": "median", "params": {"ksize": 5}}])
    assert r["status"] in ("kept", "rolled_back") and r["plan"] == "resize{scale=2.5},median{ksize=5}"
    assert r["applied"][0] == {"tool": "resize", "level": None, "params": {"scale": 2.5}}
    assert eng.calls[-1] == (120, 250)
    for bad in ([{"tool": "resize", "params": {"scale": 3.5}}],     # above level-3 value
                [{"tool": "median", "params": {"ksize": 4}}],       # kernel must stay odd
                [{"tool": "median", "params": {"ksize": 5.5}}],     # integer parameter
                [{"tool": "resize", "params": {"angle": 1}}],       # unknown parameter
                [{"tool": "resize", "level": 2, "params": {"scale": 2.0}}]):
        fresh, fe = make_session(n=2, cfg=cfg)
        assert fresh.try_plan(bad)["error"] == "invalid_plan" and len(fe.calls) == 2
    sub = tmp_path / "free.json"
    s2 = PhotoSession(line_ids(2), line_images(2), FakeEngine(), SCORE_CFG, cfg, submission_path=sub)
    s2.try_plan([{"tool": "resize", "params": {"scale": 2.0}}])
    s2.submit()
    assert json.loads(sub.read_text())["plan"] == [{"tool": "resize", "params": {"scale": 2.0}}]


def test_history_summary_off_disables_only_get_history(tmp_path):
    base, base_sub, base_ocr = run_script(AciConfig(), tmp_path)
    cfg = with_components(history_summary=False)
    off, off_sub, off_ocr = run_script(cfg, tmp_path)
    for i, (name, _) in enumerate(SCRIPT):
        if name == "get_history":
            assert off[i] == {"error": "disabled"}
        else:
            assert off[i] == base[i]
    assert (off_sub, off_ocr) == (base_sub, base_ocr)
    assert cfg.enabled_tools() == ["view_photo", "try_plan", "submit"]


def test_free_param_ranges_span_level_values():
    r = filters.param_ranges("adaptive")
    assert r["block"] == {"min": 11, "max": 41, "integer": True, "odd": True}
    assert r["c"] == {"min": 5, "max": 10, "integer": True, "odd": False}
    assert filters.param_ranges("unsharp")["sigma"]["integer"] is False
    assert filters.check_params("clahe", {}) == {"clip": 2.0, "tile": 8}
    with pytest.raises(filters.PlanError):
        filters.check_params("clahe", {"tile": 16})


def test_resolve_plan_keys_are_canonical():
    assert resolve_plan("resize:2, otsu:3").key == "resize:2,otsu:3"
    assert resolve_plan([]).key == "none"
    assert resolve_plan("resize").key == "resize:2"  # parse_plan default level


# --- HTTP server and client ----------------------------------------------------

class serve:
    def __init__(self, session):
        self.server = make_server(session)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def test_client_round_trip_over_http(tmp_path, monkeypatch):
    s, _ = make_session(n=3, tmp_path=tmp_path)
    with serve(s) as url:
        monkeypatch.setenv(client.ENV_URL, url)
        v = client.view_photo()
        assert isinstance(v, str) and json.loads(v) == s.view_photo()
        r = json.loads(client.try_plan([{"tool": "resize", "level": 2}]))
        assert r["status"] == "kept" and r["plan"] == "resize:2"
        assert json.loads(client.try_plan("bogus:2"))["error"] == "invalid_plan"
        assert json.loads(client.try_plan(None))["error"] == "invalid_plan"
        h = json.loads(client.get_history())
        assert h == s.get_history()
        assert json.loads(client.submit()) == {"status": "submitted", "attempt": 1, "plan": "resize:2"}
        assert (tmp_path / "submission.json").exists()


def test_server_errors_are_json(monkeypatch):
    s, _ = make_session(n=2, cfg=with_components(history_summary=False))
    with serve(s) as url:
        monkeypatch.setenv(client.ENV_URL, url)
        assert json.loads(client.get_history()) == {"error": "disabled"}
        assert json.loads(client._call("nope"))["error"] == "not_found"

        def boom():
            raise RuntimeError("kaput")

        monkeypatch.setattr(s, "view_photo", boom)
        assert json.loads(client.view_photo()) == {"error": "internal", "message": "RuntimeError: kaput"}
        assert json.loads(client.submit())["status"] == "submitted"  # still serving


def test_client_without_url_or_server(monkeypatch):
    monkeypatch.delenv(client.ENV_URL, raising=False)
    with pytest.raises(RuntimeError):
        client.view_photo()
    monkeypatch.setenv(client.ENV_URL, "http://127.0.0.1:9")
    with pytest.raises(ConnectionError):
        client.view_photo()


# --- real server process (EasyOCR on GPU 1); opt-in -----------------------------

@pytest.mark.skipif(os.environ.get("PREOCR_ACI_REAL") != "1", reason="set PREOCR_ACI_REAL=1 (GPU, ~1 min)")
def test_real_server_process_round_trip(tmp_path, monkeypatch):
    from preocragent.environment import bmod

    root = ROOT / "data/b-mod"
    lines = bmod.select_photos(bmod.load_split(root, "train"), max_photos=1, seed=0)
    task = tmp_path / "task"
    (task / "lines").mkdir(parents=True)
    for l in lines:
        (task / "lines" / l.line_id).write_bytes(bmod.image_path(root, l).read_bytes())
    port_file = tmp_path / "aci_port"
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": os.environ.get("CUDA_VISIBLE_DEVICES", "1")}
    proc = subprocess.Popen([sys.executable, "-m", "preocragent.aci.server", "--task-dir", str(task),
                             "--engine", "easyocr", "--signals", str(ROOT / "config/judgment/easyocr.yaml"),
                             "--config", str(ROOT / "config/aci/default.yaml"), "--port-file", str(port_file)],
                            cwd=ROOT, env=env)
    try:
        import time
        for _ in range(600):
            if port_file.exists() or proc.poll() is not None:
                break
            time.sleep(0.5)
        assert port_file.exists()
        monkeypatch.setenv(client.ENV_URL, f"http://127.0.0.1:{port_file.read_text()}")
        v = json.loads(client.view_photo())
        assert v["n_lines"] == len(lines)
        json.loads(client.try_plan("bg_normalize:2"))
        assert json.loads(client.submit())["status"] == "submitted"
    finally:
        proc.terminate()
        proc.wait(30)
    recs = [json.loads(r) for r in (tmp_path / "attempts.jsonl").read_text().splitlines()]
    assert recs[0]["attempt"] == 0 and len(recs) == 2
    assert json.loads((task / "submission.json").read_text())["kind"] == "plan"


def test_run_record_marks_submit_after_automatic_finish():
    """Train pilot 2026-11-25: the search ended by no_improvement, then the agent called submit().

    finished_reason keeps the first reason; run_record()["submitted"] carries the plan, also with
    the history summary switched off (C-history ablation).
    """
    for cfg in (AciConfig(), with_components(history_summary=False)):
        s, _ = make_session(n=2, cfg=cfg)
        s.try_plan("resize:3")
        s.try_plan("median:1")
        assert s.run_record()["finished_reason"] == "no_improvement" and s.run_record()["submitted"] is None
        s.submit()
        rec = s.run_record()
        assert rec["finished_reason"] == "no_improvement"
        assert rec["submitted"] == {"status": "submitted", "attempt": 0, "plan": "none"}
