"""OCR-ACI tool client: the four tools the LLM calls (design 9 「도구 API」).

Standard library only, so any framework environment can import it. The server
address comes from the environment variable PREOCR_ACI_URL
(e.g. http://127.0.0.1:41234). Each function returns the server's JSON
response text unchanged; wrap them as tools in the framework of your choice.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

ENV_URL = "PREOCR_ACI_URL"
TIMEOUT_S = 600.0  # one try_plan runs OCR on every line of the photo
TOOL_NAMES = ("view_photo", "try_plan", "get_history", "submit")

# Never route 127.0.0.1 through an HTTP proxy from the environment.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _call(name: str, payload: dict | None = None) -> str:
    base = os.environ.get(ENV_URL)
    if not base:
        raise RuntimeError(f"{ENV_URL} is not set; the OCR-ACI server address is unknown")
    req = urllib.request.Request(
        base.rstrip("/") + "/" + name,
        data=json.dumps(payload or {}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with _OPENER.open(req, timeout=TIMEOUT_S) as resp:
            return resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:  # server error bodies are JSON too
        return e.read().decode("utf-8")
    except urllib.error.URLError as e:
        raise ConnectionError(f"OCR-ACI server at {base} is unreachable: {e.reason}") from None


def view_photo() -> str:
    """Show the current best state of the photo as JSON text (no image).

    Returns the per-line OCR text and confidence of the best state, the
    allowed preprocessing tools with the concrete values of levels 1-3, and the
    evaluation budget.
    """
    return _call("view_photo")


def try_plan(plan: str | list) -> str:
    """Apply a whole preprocessing plan to the original line images and run OCR.

    The state is kept only if the OCR judgement score improves; otherwise the
    best state is restored. Returns JSON text with the status
    (kept / rolled_back / rejected / finished), score and per-line OCR.

    Args:
        plan: Up to 3 steps, e.g. "resize:2,otsu:2" or
            [{"tool": "resize", "level": 2}, {"tool": "otsu", "level": 2}].
            "none" means no preprocessing.
    """
    return _call("try_plan", {"plan": plan})


def get_history() -> str:
    """Return the best state and a one-line summary of every attempt as JSON text."""
    return _call("get_history")


def submit() -> str:
    """Submit the current best state's plan as the final preprocessing result."""
    return _call("submit")
