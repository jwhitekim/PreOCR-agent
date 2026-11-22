"""Ground-truth-free judgement signals for comparing preprocessing states.

Inputs are OCR outputs only (text + engine confidences). Nothing here may
read ground-truth transcriptions or CER; calibration against CER happens in
preocragent.run.calibrate on a validation split, and its chosen ScoreConfig is
then frozen for the test split.

Per line we measure the engine confidence and the share of alphabetic tokens
found in an English dictionary. Lines of one photo are pooled into a single
state signal, because the agent applies one plan to the whole photo.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable

import yaml

from ..environment.engines import OcrResult

DEFAULT_DICTIONARY = "/usr/share/dict/american-english"

_TOKEN = re.compile(r"[A-Za-z]+")
_SINGLE_LETTER_WORDS = {"a", "i"}


@lru_cache(maxsize=4)
def load_dictionary(path: str = DEFAULT_DICTIONARY) -> frozenset[str]:
    words = set()
    for w in Path(path).read_text("utf-8", errors="ignore").split():
        w = w.lower()
        if w.endswith("'s"):
            w = w[:-2]
        if w.isalpha():
            words.add(w)
    return frozenset(words)


def dictionary_fingerprint(path: str = DEFAULT_DICTIONARY) -> str:
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def tokenize(text: str) -> list[str]:
    """Lower-cased alphabetic runs; single letters other than a/I are noise."""
    toks = [t.lower() for t in _TOKEN.findall(text)]
    return [t for t in toks if len(t) > 1 or t in _SINGLE_LETTER_WORDS]


@dataclass(frozen=True)
class Signals:
    confidence: float  # character-weighted mean engine confidence in [0, 1]
    n_chars: int  # non-space characters in the OCR output
    n_tokens: int  # alphabetic tokens
    n_dict: int  # tokens found in the dictionary

    @property
    def dict_ratio(self) -> float:
        return self.n_dict / self.n_tokens if self.n_tokens else 0.0

    def as_dict(self) -> dict:
        return {**asdict(self), "dict_ratio": self.dict_ratio}


EMPTY = Signals(0.0, 0, 0, 0)


def line_signals(result: OcrResult, vocab: frozenset[str]) -> Signals:
    n_chars = len("".join(result.text.split()))
    if n_chars == 0:
        return EMPTY
    toks = tokenize(result.text)
    return Signals(
        confidence=result.mean_confidence,
        n_chars=n_chars,
        n_tokens=len(toks),
        n_dict=sum(t in vocab for t in toks),
    )


def aggregate(signals: Iterable[Signals]) -> Signals:
    """Pool line signals: confidence weighted by characters, tokens summed."""
    signals = list(signals)
    n_chars = sum(s.n_chars for s in signals)
    if n_chars == 0:
        return EMPTY
    return Signals(
        confidence=sum(s.confidence * s.n_chars for s in signals) / n_chars,
        n_chars=n_chars,
        n_tokens=sum(s.n_tokens for s in signals),
        n_dict=sum(s.n_dict for s in signals),
    )


@dataclass(frozen=True)
class ScoreConfig:
    """Combination rule chosen on the validation split.

    score = w * confidence + (1 - w) * dict_ratio, optionally multiplied by
    min(1, n_tokens / reference n_tokens) so that a filter which erases text
    cannot win by leaving only a few confident words. The reference is the
    unprocessed state of the same photo. A new state counts as improved only
    if its score exceeds the current one by more than `min_gain`.
    """

    weight_confidence: float = 0.5
    coverage: bool = True
    min_gain: float = 0.0
    dictionary: str = DEFAULT_DICTIONARY

    def save(self, path: str | Path, meta: dict | None = None) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        doc = {"score": asdict(self), **({"calibration": meta} if meta else {})}
        Path(path).write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), "utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "ScoreConfig":
        doc = yaml.safe_load(Path(path).read_text("utf-8"))
        return cls(**doc["score"])


def score(s: Signals, cfg: ScoreConfig, reference: Signals | None = None) -> float:
    if s.n_chars == 0:
        return 0.0
    w = cfg.weight_confidence
    value = w * s.confidence + (1 - w) * s.dict_ratio
    if cfg.coverage and reference is not None and reference.n_tokens > 0:
        value *= min(1.0, s.n_tokens / reference.n_tokens)
    return value


def improved(
    new: Signals, current: Signals, cfg: ScoreConfig, reference: Signals | None = None
) -> bool:
    """Keep `new` only if it beats the current state by more than min_gain."""
    return score(new, cfg, reference) > score(current, cfg, reference) + cfg.min_gain
