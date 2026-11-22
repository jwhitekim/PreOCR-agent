"""VLM backends. The agent only needs `query(prompt, image_png) -> str`.

GeminiModel calls the Gemini API at temperature 0 and asks for JSON output.
OpenAICompatModel does the same through an OpenAI-compatible chat endpoint
(e.g. an inference gateway); select it with a model ID like "openai:<id>".
ScriptedModel replays fixed responses (tests, dry runs, trajectory replay).
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from typing import Protocol, Sequence


class Model(Protocol):
    model_id: str
    n_calls: int

    def query(self, prompt: str, image_png: bytes | None) -> str: ...


class ModelError(RuntimeError):
    pass


class GeminiModel:
    def __init__(self, model_id: str, temperature: float = 0.0, retries: int = 3,
                 reasoning_effort: str | None = None):
        if reasoning_effort not in (None, "none"):
            raise ModelError("GeminiModel supports reasoning_effort None or 'none' (thinking budget 0)")
        from google import genai

        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise ModelError("set GEMINI_API_KEY (or GOOGLE_API_KEY) to use Gemini")
        self._genai = genai
        self.client = genai.Client(api_key=key)
        self.model_id = model_id
        self.temperature = temperature
        self.reasoning_effort = reasoning_effort
        self.retries = retries
        self.n_calls = 0

    def query(self, prompt: str, image_png: bytes | None) -> str:
        types = self._genai.types
        contents: list = [prompt]
        if image_png is not None:
            contents.append(types.Part.from_bytes(data=image_png, mime_type="image/png"))
        thinking = types.ThinkingConfig(thinking_budget=0) if self.reasoning_effort == "none" else None
        config = types.GenerateContentConfig(
            temperature=self.temperature, response_mime_type="application/json", thinking_config=thinking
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


OPENAI_PREFIX = "openai:"


class OpenAICompatModel:
    """Chat Completions over HTTP (stdlib only).

    A gateway may route a model ID to a different upstream version, so the
    `model` field of every response is counted in `served` for the run record.
    """

    def __init__(self, model_id: str, temperature: float = 0.0, retries: int = 3,
                 base_url: str | None = None, timeout: float = 120.0, reasoning_effort: str | None = None):
        key = os.environ.get("OPENAI_API_KEY")
        base = base_url or os.environ.get("OPENAI_BASE_URL")
        if not key or not base:
            raise ModelError("set OPENAI_API_KEY and OPENAI_BASE_URL to use an OpenAI-compatible endpoint")
        self.url = base.rstrip("/") + "/chat/completions"
        self._key = key
        self.model_id = model_id
        self.temperature = temperature
        self.reasoning_effort = reasoning_effort
        self.retries = retries
        self.timeout = timeout
        self.n_calls = 0
        self.served: Counter = Counter()
        self.usage: Counter = Counter()  # summed token counts reported by the endpoint

    def query(self, prompt: str, image_png: bytes | None) -> str:
        content: list[dict] = [{"type": "text", "text": prompt}]
        if image_png is not None:
            b64 = base64.b64encode(image_png).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        payload = {
            "model": self.model_id, "temperature": self.temperature,
            "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
        }
        if self.reasoning_effort is not None:
            payload["reasoning"] = {"effort": self.reasoning_effort}  # gateway extension field
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, method="POST", headers={
            "Authorization": f"Bearer {self._key}", "Content-Type": "application/json"})
        for attempt in range(self.retries):
            try:
                self.n_calls += 1
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    doc = json.loads(resp.read())
                self.served[doc.get("model", "?")] += 1
                self.usage.update({k: v for k, v in (doc.get("usage") or {}).items() if isinstance(v, int)})
                return doc["choices"][0]["message"].get("content") or ""
            except Exception as e:  # network / quota / malformed response
                http = isinstance(e, urllib.error.HTTPError)
                detail = e.read().decode("utf-8", "replace")[:300] if http else ""
                # client errors (bad key, no balance, bad request) will not succeed on retry
                if attempt == self.retries - 1 or (http and 400 <= e.code < 500 and e.code != 429):
                    raise ModelError(f"{self.model_id} call failed: {e} {detail}".strip()) from e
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


def make_model(model_id: str, temperature: float = 0.0, reasoning_effort: str | None = None) -> Model:
    if model_id.startswith(OPENAI_PREFIX):
        return OpenAICompatModel(model_id[len(OPENAI_PREFIX):], temperature, reasoning_effort=reasoning_effort)
    return GeminiModel(model_id, temperature, reasoning_effort=reasoning_effort)
