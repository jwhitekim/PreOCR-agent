import ast
import inspect
from pathlib import Path

import pytest

from preocragent.agent import signals as sig
from preocragent.environment.engines import OcrResult
from preocragent.run import calibrate as cal

VOCAB = frozenset({"the", "pose", "of", "object", "a", "i", "frame"})


def test_tokenize_keeps_words_and_drops_noise():
    assert sig.tokenize("The pose, of 3D-object; x a I") == ["the", "pose", "of", "object", "a", "i"]


def test_line_signals_dict_ratio_and_confidence():
    s = sig.line_signals(OcrResult("the pose of obiect", [0.8]), VOCAB)
    assert (s.n_tokens, s.n_dict) == (4, 3)
    assert s.dict_ratio == pytest.approx(0.75)
    assert s.confidence == pytest.approx(0.8)


def test_empty_output_scores_zero():
    s = sig.line_signals(OcrResult("   ", []), VOCAB)
    assert s == sig.EMPTY
    assert sig.score(s, sig.ScoreConfig()) == 0.0


def test_aggregate_weights_confidence_by_characters():
    a = sig.Signals(1.0, 30, 6, 6)
    b = sig.Signals(0.0, 10, 2, 0)
    agg = sig.aggregate([a, b, sig.EMPTY])
    assert agg.confidence == pytest.approx(0.75)
    assert (agg.n_tokens, agg.n_dict) == (8, 6)


def test_score_combination_weight():
    s = sig.Signals(0.4, 20, 10, 8)
    assert sig.score(s, sig.ScoreConfig(1.0, False)) == pytest.approx(0.4)
    assert sig.score(s, sig.ScoreConfig(0.0, False)) == pytest.approx(0.8)
    assert sig.score(s, sig.ScoreConfig(0.5, False)) == pytest.approx(0.6)


def test_coverage_penalises_erased_text():
    ref = sig.Signals(0.6, 200, 40, 30)
    erased = sig.Signals(0.95, 20, 4, 4)  # few confident words left after a harsh filter
    with_cov, without = sig.ScoreConfig(0.5, True), sig.ScoreConfig(0.5, False)
    assert sig.improved(erased, ref, without, ref)
    assert not sig.improved(erased, ref, with_cov, ref)


def test_min_gain_requires_margin():
    cur = sig.Signals(0.50, 100, 20, 10)
    new = sig.Signals(0.51, 100, 20, 10)
    assert sig.improved(new, cur, sig.ScoreConfig(1.0, False, 0.0))
    assert not sig.improved(new, cur, sig.ScoreConfig(1.0, False, 0.02))


def test_config_roundtrip(tmp_path):
    cfg = sig.ScoreConfig(0.25, True, 0.01)
    path = tmp_path / "judgment.yaml"
    cfg.save(path, meta={"n_photos": 3})
    assert sig.ScoreConfig.load(path) == cfg


def test_signals_module_never_touches_ground_truth():
    """Inference-time scoring must not import scoring or dataset code."""
    tree = ast.parse(Path(inspect.getfile(sig)).read_text())
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not any(m and ("metrics" in m or "bmod" in m or "calibrate" in m) for m in imported)
    for fn in (sig.line_signals, sig.score, sig.improved, sig.aggregate):
        params = set(inspect.signature(fn).parameters)
        assert not params & {"gt", "ground_truth", "text_gt", "cer"}


def _rec(photo, plan, conf, n_tok, n_dict, errors, chars=100):
    return {"photo_id": photo, "plan": plan, "n_lines": 1, "char_errors": errors, "n_chars": chars,
            "signals": {"confidence": conf, "n_chars": n_tok * 5, "n_tokens": n_tok, "n_dict": n_dict}}


def synthetic_records():
    # In both photos the confidence tracks CER, the dictionary ratio does not,
    # and "otsu:2" erases text while staying confident.
    return [
        _rec("p1", "none", 0.5, 20, 15, 30), _rec("p1", "resize:2", 0.7, 20, 12, 10),
        _rec("p1", "otsu:2", 0.9, 4, 4, 80),
        _rec("p2", "none", 0.6, 20, 10, 20), _rec("p2", "resize:2", 0.8, 20, 9, 5),
        _rec("p2", "otsu:2", 0.95, 3, 3, 90),
    ]


def test_pairwise_agreement_prefers_signal_that_tracks_cer():
    photos = cal.by_photo(synthetic_records())
    conf_cov, _ = cal.pairwise_agreement(photos, sig.ScoreConfig(1.0, True))
    conf_nocov, _ = cal.pairwise_agreement(photos, sig.ScoreConfig(1.0, False))
    dict_only, n = cal.pairwise_agreement(photos, sig.ScoreConfig(0.0, False))
    assert n == 6
    assert conf_cov == 1.0 and conf_nocov < 1.0 and dict_only < conf_cov


def test_calibrate_selects_best_config_and_reports_selection():
    cfg, report = cal.calibrate(synthetic_records())
    # ties at full agreement are broken toward coverage and w closest to 0.5
    assert cfg.coverage and cfg.weight_confidence == 0.5
    dict_only = next(g for g in report["grid"] if g["weight_confidence"] == 0.0 and not g["coverage"])
    assert dict_only["pairwise_agreement"] < 1.0
    sel = report["chosen"]
    assert sel["pairwise_agreement"] == 1.0 and sel["cer_selected"] == sel["cer_oracle"]


def test_calibration_refuses_held_out_splits():
    class A:
        split = "valid"
    with pytest.raises(SystemExit, match="held out"):
        cal.cmd_calibrate(A())
