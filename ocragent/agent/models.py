"""VLM backends. The agent only needs `query(prompt, image_png) -> str`.

GeminiModel calls the Gemini API at temperature 0 and asks for JSON output.
ScriptedModel replays fixed responses (tests, dry runs, trajectory replay).
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Protocol, Sequence


class Model(Protocol):
    model_id: str
    n_calls: int

    def query(self, prompt: str, image_png: bytes | None) -> str: ...


class ModelError(RuntimeError):
    pass


class GeminiModel:
    def __init__(self, model_id: str, temperature: float = 0.0, retries: int = 3):
        from google import genai

        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise ModelError("set GEMINI_API_KEY (or GOOGLE_API_KEY) to use Gemini")
        self._genai = genai
        self.client = genai.Client(api_key=key)
        self.model_id = model_id
        self.temperature = temperature
        self.retries = retries
        self.n_calls = 0

    def query(self, prompt: str, image_png: bytes | None) -> str:
        types = self._genai.types
        contents: list = [prompt]
        if image_png is not None:
            contents.append(types.Part.from_bytes(data=image_png, mime_type="image/png"))
        config = types.GenerateContentConfig(
            temperature=self.temperature, response_mime_type="application/json"
        )
        for attempt in range(self.retries):
            try:
                self.n_calls += 1
                resp = self.client.models.generate_content(
                    model=self.model_id, contents=contents, config=config
                )
                return resp.text or ""
            except Exception as e:  # network / quota errors
                if attempt == self.retries - 1:
                    raise ModelError(f"Gemini call failed: {e}") from e
                time.sleep(2 ** attempt)
        raise AssertionError("unreachable")


@dataclass
class ScriptedModel:
    responses: Sequence[str | dict]
    model_id: str = "scripted"
    n_calls: int = 0
    prompts: list[str] = field(default_factory=list)

    def query(self, prompt: str, image_png: bytes | None) -> str:
        self.prompts.append(prompt)
        if self.n_calls >= len(self.responses):
            r: str | dict = {"stop": True, "reason": "script exhausted"}
        else:
            r = self.responses[self.n_calls]
        self.n_calls += 1
        return r if isinstance(r, str) else json.dumps(r)


def parse_json_reply(text: str) -> dict:
    """Parse a JSON object, tolerating ```json fences or surrounding prose."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("reply contains no JSON object") from None
        obj = json.loads(text[start : end + 1])
    if not isinstance(obj, dict):
        raise ValueError("reply JSON is not an object")
    return obj


def make_model(model_id: str, temperature: float = 0.0) -> Model:
    return GeminiModel(model_id, temperature)
