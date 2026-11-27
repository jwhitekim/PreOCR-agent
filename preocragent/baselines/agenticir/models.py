"""VLM and LLM roles of AgenticIR with the prompts of paper Tab. 7 (p18).

Paper models: fine-tuned DepictQA (VLM) and GPT-4 gpt-4-1106-preview (LLM),
A.1 p17. Neither is used here. `OllamaVlm` / `OllamaLlm` are local stand-ins
for the applicability check only (marked `stand_in: true` in every record);
choosing a replacement for the paper models is a user decision.

Only images and the Tab. 7 prompts reach the VLM; the LLM sees degradation
names, the experience text and failed tries. No transcription is ever sent.
"""

from __future__ import annotations

import base64
import json
import re
import time
from typing import Any

import cv2
import numpy as np
import requests

SEVERITIES = ("very low", "low", "medium", "high", "very high")

EVAL_PROMPT = ("What's the severity of {degradation} in this image? Answer the question using a single word or "
               "phrase in the followings: very low, low, medium, high, very high.")
COMPARE_PROMPT = ("Which of the two images, Image A or Image B, do you consider to be of better quality? Answer the "
                  "question using a single word or phrase.")
SCHEDULE_PROMPT = (
    "There's an image suffering from degradations {degradations}. We will invoke dedicated tools to address these "
    "degradations, i.e., we will conduct these tasks: {agenda}. Now we need to determine the order of these "
    "unordered tasks. For your information, based on past trials, we have the following experience:\n"
    "{experience}\n"
    "Based on this experience, please give the correct order of the tasks. Your output must be a JSON object with "
    "two fields: \"thought\" and \"order\", where \"order\" must be a permutation of {agenda} in the order you "
    "determine."
)
RESCHEDULE_SUFFIX = ("\n(Besides, in attempts just now, we found the result is unsatisfactory if {failed} is "
                     "conducted first. Remember not to arrange {failed} in the first place.)")

# GPT-4's summary of the paper's exploration statistics, "which directly serves
# as experience in Tab. 7" (B.1, p21). Natural-image experience, used verbatim.
PAPER_EXPERIENCE = """Based on the collected experience, we can distill the following knowledge to guide the order of tasks for image restoration:
1. **Dark + Noise**: It is slightly better to denoise before brightening (32% total fail rate) than to brighten before denoising (35% total fail rate).
2. **Defocus Blur + Haze**: Defocus deblurring should be done before dehazing, as it results in a lower total fail rate (18% vs. 20%).
3. **Defocus Blur + JPEG Compression Artifact**: Removing JPEG compression artifacts before defocus deblurring leads to a lower total fail rate (20% vs. 28%).
4. **Motion Blur + Dark**: Motion deblurring should be done before brightening, as it results in a lower total fail rate (23% vs. 26%).
5. **Motion Blur + Low Resolution**: Motion deblurring should be done before super-resolution, as it results in a lower total fail rate (16% vs. 19%).
6. **Noise + JPEG Compression Artifact**: The order of denoising and JPEG compression artifact removal does not significantly affect the total fail rate (both 26%).
7. **Rain + Haze**: Deraining should be done before dehazing, as it results in a lower total fail rate (21% vs. 24%).
8. **Rain + Low Resolution**: Deraining should be done before super-resolution, as it results in a significantly lower total fail rate (14% vs. 32%).
From these observations, we can infer that generally, it is more effective to address blurring issues (motion blur, defocus blur) before addressing issues related to image content enhancement (super-resolution, brightening, dehazing). Additionally, it is often better to remove artifacts (rain, JPEG compression) before improving the image's content or quality. However, the impact of the order may vary, and in some cases, such as noise and JPEG compression artifact, the order does not significantly affect the outcome.
When dealing with more complex degradations, these guidelines can serve as a starting point, but it may be necessary to conduct additional trials to determine the most effective order of tasks."""


def parse_severity(text: str) -> str | None:
    t = text.lower()
    hits = [(m.start(), s) for s in SEVERITIES for m in re.finditer(rf"(?<!very )\b{s}\b" if " " not in s
                                                                   else rf"\b{s}\b", t)]
    return min(hits)[1] if hits else None


def parse_choice(text: str) -> str | None:
    m = re.search(r"\bimage\s*([ab])\b", text.lower()) or re.fullmatch(r"\W*([ab])\W*", text.lower())
    return m.group(1).upper() if m else None


def _png_b64(img: np.ndarray) -> str:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("PNG encoding failed")
    return base64.b64encode(buf.tobytes()).decode()


class OllamaClient:
    """Ollama native /api/chat, thinking off, temperature 0 (not in paper, implementation choice)."""

    def __init__(self, model: str, url: str = "http://127.0.0.1:11434", timeout: float = 300.0,
                 retries: int = 2, retry_wait: float = 10.0):
        self.model, self.url, self.timeout = model, url.rstrip("/"), timeout
        self.retries, self.retry_wait = retries, retry_wait  # transient server errors (implementation choice)
        self.log: list[dict[str, Any]] = []

    def _post(self, body: dict) -> str:
        for attempt in range(self.retries + 1):
            try:
                r = requests.post(f"{self.url}/api/chat", json=body, timeout=self.timeout)
                r.raise_for_status()
                return r.json()["message"]["content"]
            except (requests.RequestException, KeyError, ValueError):
                if attempt == self.retries:
                    raise
                time.sleep(self.retry_wait)
        raise AssertionError("unreachable")

    def chat(self, role: str, prompt: str, images: list[np.ndarray] | None = None, fmt: str | dict | None = None) -> str:
        msg: dict[str, Any] = {"role": "user", "content": prompt}
        if images:
            msg["images"] = [_png_b64(im) for im in images]
        body = {"model": self.model, "messages": [msg], "stream": False, "think": False,
                "options": {"temperature": 0, "seed": 0}}
        if fmt:
            body["format"] = fmt
        t0 = time.time()
        try:
            text = self._post(body)
        except (requests.RequestException, KeyError, ValueError) as e:
            self.log.append({"role": role, "model": self.model, "stand_in": True, "prompt": prompt,
                             "n_images": len(images or []), "error": f"{type(e).__name__}: {e}",
                             "seconds": round(time.time() - t0, 2)})
            raise
        self.log.append({"role": role, "model": self.model, "stand_in": True, "prompt": prompt,
                         "n_images": len(images or []), "image_shapes": [list(im.shape) for im in images or []],
                         "response": text, "seconds": round(time.time() - t0, 2)})
        return text

    def digest(self) -> str | None:
        """Model digest from the local server's /api/tags (no generation call)."""
        if not hasattr(self, "_digest"):
            try:
                tags = requests.get(f"{self.url}/api/tags", timeout=10).json().get("models", [])
                self._digest = next((m.get("digest") for m in tags if m.get("name") == self.model), None)
            except (requests.RequestException, ValueError):
                self._digest = None
        return self._digest

    def describe(self) -> dict:
        return {"backend": "ollama", "model": self.model, "digest": self.digest(), "url": self.url, "think": False, "temperature": 0,
                "seed": 0, "retries": self.retries, "stand_in": True}


class OllamaVlm(OllamaClient):
    """DepictQA role: degradation severity and pairwise quality comparison."""

    def severity(self, img: np.ndarray, degradation: str) -> str | None:
        return parse_severity(self.chat("vlm_severity", EVAL_PROMPT.format(degradation=degradation), [img]))

    def compare(self, a: np.ndarray, b: np.ndarray) -> str | None:
        return parse_choice(self.chat("vlm_compare", COMPARE_PROMPT, [a, b]))


def schedule_schema(agenda: list[str]) -> dict:
    """JSON schema for the Tab. 7 answer: both fields required, `order` items restricted to the
    agenda's task names and of the agenda's length. Decoding constraint only, the prompt is
    unchanged (not in paper, implementation choice; 2026-11-26 leader decision)."""
    return {"type": "object",
            "properties": {"thought": {"type": "string"},
                           "order": {"type": "array", "items": {"type": "string", "enum": list(agenda)},
                                     "minItems": len(agenda), "maxItems": len(agenda)}},
            "required": ["thought", "order"]}


class OllamaLlm(OllamaClient):
    """GPT-4 role: (re)scheduling the agenda."""

    def __init__(self, *args, response_format: str = "json_schema", **kw):
        super().__init__(*args, **kw)
        if response_format not in ("json", "json_schema"):
            raise ValueError(response_format)
        self.response_format = response_format

    def describe(self) -> dict:
        return {**super().describe(), "response_format": self.response_format}

    def schedule(self, degradations: list[str], agenda: list[str], experience: str,
                 failed: list[str] | None = None) -> tuple[list[str] | None, str]:
        prompt = SCHEDULE_PROMPT.format(degradations=degradations, agenda=agenda, experience=experience)
        if failed:
            prompt += RESCHEDULE_SUFFIX.format(failed=failed)
        try:  # server error = invalid response -> caller retries once, then agenda order (implementation choice)
            fmt = schedule_schema(agenda) if self.response_format == "json_schema" else "json"
            text = self.chat("llm_schedule", prompt, fmt=fmt)
        except (requests.RequestException, KeyError, ValueError) as e:
            return None, f"{type(e).__name__}: {e}"
        try:
            order = json.loads(text).get("order")
        except (json.JSONDecodeError, AttributeError):
            order = None
        if not isinstance(order, list) or sorted(order) != sorted(agenda):
            return None, text
        return order, text
