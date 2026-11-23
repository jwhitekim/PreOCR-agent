"""Fixed OCR engines run on single text-line images.

Both engines return the text and word-level confidences in [0, 1], which the
agent later uses as a ground-truth-free judgement signal.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

_PROJECT_TESSERACT = Path(__file__).resolve().parents[2] / ".tools/tesseract/bin/tesseract"


@dataclass
class OcrResult:
    text: str
    confidences: list[float] = field(default_factory=list)

    @property
    def mean_confidence(self) -> float:
        return float(np.mean(self.confidences)) if self.confidences else 0.0


class EasyOcrEngine:
    """EasyOCR recogniser (CRNN) applied to the whole line crop.

    B-MOD images are already cropped lines, so CRAFT detection is skipped and
    the full image is passed as one horizontal box.
    """

    name = "easyocr"

    def __init__(self, lang: str = "en", gpu: bool = True):
        import easyocr

        self.reader = easyocr.Reader([lang], gpu=gpu, verbose=False)
        self._settings = self.static_settings(lang, gpu)

    @classmethod
    def static_settings(cls, lang: str = "en", gpu: bool = True) -> dict:
        """settings() without loading the model (used for run identifiers)."""
        import easyocr

        return {"engine": cls.name, "version": easyocr.__version__, "lang": lang,
                "gpu": gpu, "detector": None, "recognizer": "english_g2"}

    def settings(self) -> dict:
        return dict(self._settings)

    def __call__(self, image: np.ndarray) -> OcrResult:
        h, w = image.shape[:2]
        gray = image if image.ndim == 2 else _to_gray(image)
        res = self.reader.recognize(
            gray, horizontal_list=[[0, w, 0, h]], free_list=[], detail=1
        )
        texts = [t for _, t, _ in res]
        confs = [float(c) for _, _, c in res]
        return OcrResult(" ".join(texts), confs)


class TesseractEngine:
    """Tesseract LSTM in single-line mode (--psm 7)."""

    name = "tesseract"

    def __init__(self, lang: str = "eng", psm: int = 7, cmd: str | None = None):
        import pytesseract

        cmd = cmd or os.environ.get("TESSERACT_CMD")
        if not cmd:
            cmd = str(_PROJECT_TESSERACT) if _PROJECT_TESSERACT.exists() else shutil.which("tesseract")
        if not cmd:
            raise RuntimeError("tesseract binary not found; set TESSERACT_CMD")
        pytesseract.pytesseract.tesseract_cmd = cmd
        self._pt = pytesseract
        self.config = f"--psm {psm}"
        self.lang = lang
        self._settings = {"engine": self.name, "version": str(pytesseract.get_tesseract_version()),
                          "lang": lang, "config": self.config, "cmd": cmd}

    def settings(self) -> dict:
        return dict(self._settings)

    def __call__(self, image: np.ndarray) -> OcrResult:
        data = self._pt.image_to_data(
            image, lang=self.lang, config=self.config, output_type=self._pt.Output.DICT
        )
        words, confs = [], []
        for text, conf in zip(data["text"], data["conf"]):
            if text.strip() and float(conf) >= 0:
                words.append(text)
                confs.append(float(conf) / 100.0)
        return OcrResult(" ".join(words), confs)


def _to_gray(image: np.ndarray) -> np.ndarray:
    import cv2

    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


ENGINES = {"easyocr": EasyOcrEngine, "tesseract": TesseractEngine}


def make_engine(name: str, **kwargs):
    return ENGINES[name](**kwargs)


def engine_settings(name: str, **kwargs) -> dict:
    """Same dict as make_engine(name, **kwargs).settings(), without loading OCR
    models where possible (EasyOCR). Tesseract still queries its binary."""
    cls = ENGINES[name]
    if hasattr(cls, "static_settings"):
        return cls.static_settings(**kwargs)
    return make_engine(name, **kwargs).settings()
