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
