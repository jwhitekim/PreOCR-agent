import pytest

from preocragent.environment import bmod
from preocragent.run import metrics
from preocragent.run.metrics import score_corpus, score_line


def test_normalize_keeps_case_and_punctuation():
    assert metrics.normalize("  Hello,   World. ") == "Hello, World."


def test_perfect_line():
    s = score_line("the pose of the object", "the pose of the object")
    assert (s.char_errors, s.word_errors) == (0, 0)
    assert (s.n_chars, s.n_words) == (22, 5)


def test_substitution_insertion_deletion():
    s = score_line("tha pose of object!", "the pose of the object")
    # e->a, delete "the ", insert "!"
    assert s.char_errors == 6
    # tha (sub), the (del), object! (sub)
    assert s.word_errors == 3


def test_dp_fallback_matches_rapidfuzz():
    pairs = [("kitten", "sitting"), ("", "abc"), ("flaw", "lawn"), (["a", "b"], ["b"])]
    for a, b in pairs:
        assert metrics._levenshtein_dp(a, b) == metrics.levenshtein(a, b)


def test_corpus_is_micro_averaged_and_missing_counts_as_deletion():
    items = [("a", "easy", "abcd"), ("b", "hard", "xy")]
    rep = score_corpus(items, {"a": "abcd"})
    d = rep.as_dict()
    # "b" missing -> 2 char errors over 6 gt chars overall
    assert d["all"]["cer"] == pytest.approx(2 / 6)
    assert d["easy"]["cer"] == 0
    assert d["hard"]["cer"] == 1
    assert d["all"]["n_missing"] == 1


def test_parse_list_and_photo_grouping():
    raw = (
        "045d.jpg_rec_l0000.jpg 17th International Conference\n"
        "045d.jpg_rec_l0001.jpg  leading space kept\n"
        "6c23.jpg_rec_l0050.jpg\n"
    )
    lines = bmod.parse_list(raw, "easy")
    assert lines[0].text == "17th International Conference"
    assert lines[1].text == " leading space kept"
    assert lines[2].text is None
    groups = bmod.group_by_photo(lines)
    assert sorted(groups) == ["045d", "6c23"] and len(groups["045d"]) == 2


def test_whitespace_counts_as_char_and_empty_denominator_is_zero():
    s = score_line("ab cd", "  ab   cd ")
    assert (s.char_errors, s.n_chars, s.n_words) == (0, 5, 2)  # the inner space is a character
    rep = score_corpus([("a", "easy", "")], {"a": "x"}).as_dict()
    assert rep["all"]["n_chars"] == 0 and rep["all"]["cer"] == 0.0 and rep["all"]["wer"] == 0.0
    assert "medium" not in rep  # no key for difficulties that do not occur


def test_empty_ocr_output_is_deletion_but_not_missing():
    d = score_corpus([("a", "easy", "abc")], {"a": ""}).as_dict()
    assert d["all"]["char_errors"] == 3 and d["all"]["n_missing"] == 0


def _lines(n_photos=30, per_photo=(1, 2, 3)):
    raw = "\n".join(f"ph{i:02d}.jpg_rec_l{j:04d}.jpg t{i}-{j}"
                    for i in range(n_photos) for j in range(per_photo[i % len(per_photo)]))
    return bmod.parse_list(raw, "easy")


def test_select_photos_is_reproducible_whole_photo_and_nested():
    lines = _lines()
    groups = bmod.group_by_photo(lines)
    a, b = bmod.select_photos(lines, 10, seed=0), bmod.select_photos(lines, 10, seed=0)
    assert a == b
    chosen = bmod.group_by_photo(a)
    assert len(chosen) == 10 and all(len(chosen[p]) == len(groups[p]) for p in chosen)
    # a smaller selection with the same seed is contained in a larger one (Oracle 100 within the 200)
    assert set(bmod.group_by_photo(bmod.select_photos(lines, 5, 0))) <= set(chosen)
    assert set(bmod.group_by_photo(bmod.select_photos(lines, 10, 1))) != set(chosen)


def test_select_photos_without_limit_returns_everything():
    lines = _lines()
    assert bmod.select_photos(lines, None) == lines and bmod.select_photos(lines, 0) == lines


def test_run_scores_unreadable_image_as_missing(tmp_path, monkeypatch):
    import argparse
    import json

    import cv2
    import numpy as np

    from preocragent.environment.engines import OcrResult
    from preocragent.run import evaluate

    root = tmp_path / "bmod"
    (root / "lines").mkdir(parents=True)
    rows = {"easy": "ph.jpg_rec_l0000.jpg hello\nph.jpg_rec_l0001.jpg world", "medium": "", "hard": ""}
    for s in bmod.SPLITS:
        for d in bmod.DIFFICULTIES:
            (root / f"{s}.{d}").write_text(rows[d] if s == "valid" else "")
    cv2.imwrite(str(root / "lines" / "ph.jpg_rec_l0000.jpg"), np.full((48, 100), 255, np.uint8))

    class Fake:
        def settings(self):
            return {"engine": "fake"}

        def __call__(self, image):
            return OcrResult("hello", [0.9])

    monkeypatch.setattr(evaluate, "make_engine", lambda name: Fake())
    out = tmp_path / "out"
    evaluate.cmd_run(argparse.Namespace(root=str(root), split="valid", plan="", engine="easyocr",
                                        max_photos=None, seed=0, out=str(out)))
    assert (out / "predictions.txt").read_text() == "ph.jpg_rec_l0000.jpg hello\n"  # filename transcription
    assert len((out / "lines.jsonl").read_text().splitlines()) == 1
    m = json.loads((out / "metrics.json").read_text())
    assert m["all"]["n_missing"] == 1 and m["all"]["char_errors"] == 5 and m["meta"]["engine_settings"] == {"engine": "fake"}


def test_run_refuses_split_without_ground_truth(tmp_path):
    import argparse

    from preocragent.run import evaluate

    root = tmp_path / "bmod"
    root.mkdir()
    for s in bmod.SPLITS:
        for d in bmod.DIFFICULTIES:
            (root / f"{s}.{d}").write_text("ph.jpg_rec_l0000.jpg" if (s, d) == ("test", "easy") else "")
    with pytest.raises(SystemExit, match="evaluation server"):
        evaluate.cmd_run(argparse.Namespace(root=str(root), split="test", plan="", engine="easyocr",
                                            max_photos=None, seed=0, out=str(tmp_path / "o")))


def test_metrics_docstring_does_not_claim_official_procedure():
    from preocragent.run import evaluate

    assert "C6" in metrics.__doc__ and "does not claim" in metrics.__doc__
    assert "official" not in evaluate.__doc__ and "filename transcription" in evaluate.__doc__
