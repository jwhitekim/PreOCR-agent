"""CER/WER as defined by this project (docs/contract.md, C6).

The metrics follow the usual definitions also reported for B-MOD
(Kišš et al., ICDAR 2019), which is cited as a metric reference only; this
module does not claim to reproduce the official B-MOD evaluation procedure.

C6: prediction and ground truth are only stripped and whitespace-collapsed
(case and punctuation are kept).
CER = sum of per-line character edit errors / total ground-truth characters.
WER = sum of per-line word edit errors / total ground-truth words.
Errors are Levenshtein distances computed line by line, so aggregation is
micro-averaged over the whole subset, not a mean of per-line rates. A line
without a prediction is scored as an empty string (full deletion).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

try:
    from rapidfuzz.distance import Levenshtein as _rf_lev
except ImportError:  # pragma: no cover - exercised only without rapidfuzz
    _rf_lev = None


def normalize(text: str) -> str:
    """Strip and collapse whitespace. Case and punctuation are kept."""
    return " ".join(text.split())


def _levenshtein_dp(a: Sequence, b: Sequence) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def levenshtein(a: Sequence, b: Sequence) -> int:
    if _rf_lev is not None:
        return _rf_lev.distance(a, b)
    return _levenshtein_dp(a, b)


@dataclass
class LineScore:
    char_errors: int
    n_chars: int
    word_errors: int
    n_words: int


def score_line(pred: str, gt: str) -> LineScore:
    pred, gt = normalize(pred), normalize(gt)
    pred_words, gt_words = pred.split(), gt.split()
    return LineScore(
        char_errors=levenshtein(pred, gt),
        n_chars=len(gt),
        word_errors=levenshtein(pred_words, gt_words),
        n_words=len(gt_words),
    )


@dataclass
class Aggregate:
    n_lines: int = 0
    char_errors: int = 0
    n_chars: int = 0
    word_errors: int = 0
    n_words: int = 0
    n_missing: int = 0

    def add(self, s: LineScore, missing: bool = False) -> None:
        self.n_lines += 1
        self.char_errors += s.char_errors
        self.n_chars += s.n_chars
        self.word_errors += s.word_errors
        self.n_words += s.n_words
        self.n_missing += int(missing)

    @property
    def cer(self) -> float:
        return self.char_errors / self.n_chars if self.n_chars else 0.0

    @property
    def wer(self) -> float:
        return self.word_errors / self.n_words if self.n_words else 0.0

    def as_dict(self) -> dict:
        return {
            "n_lines": self.n_lines,
            "n_missing": self.n_missing,
            "cer": self.cer,
            "wer": self.wer,
            "char_errors": self.char_errors,
            "n_chars": self.n_chars,
            "word_errors": self.word_errors,
            "n_words": self.n_words,
        }


@dataclass
class Report:
    by_difficulty: dict[str, Aggregate] = field(default_factory=dict)
    total: Aggregate = field(default_factory=Aggregate)

    def as_dict(self) -> dict:
        out = {k: v.as_dict() for k, v in self.by_difficulty.items()}
        out["all"] = self.total.as_dict()
        return out


def score_corpus(
    items: Iterable[tuple[str, str, str]], predictions: dict[str, str]
) -> Report:
    """Score (line_id, difficulty, gt) items against {line_id: prediction}.

    A line without a prediction is scored as an empty string, so skipped
    lines count as full deletions instead of silently improving the score.
    """
    report = Report()
    for line_id, difficulty, gt in items:
        missing = line_id not in predictions
        s = score_line(predictions.get(line_id, ""), gt)
        report.by_difficulty.setdefault(difficulty, Aggregate()).add(s, missing)
        report.total.add(s, missing)
    return report
