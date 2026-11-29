"""Helpers shared by the framework children that run INSIDE the bwrap sandbox.

Standard library only. The OpenHands and smolagents runners pass
`child_common.py` + `<framework>_child.py` as one `python -I -c` source, so the
sandbox needs no repository file (design 9 「격리 실행」). Tests import this
module normally.

`RequestLog` records every model request at the HTTP-client boundary of the
framework (the keyword arguments handed to `litellm.completion` or to
`openai...chat.completions.create`), with image data replaced by its size and
md5, so the log shows exactly where images sit in each request.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

DATA_URL_PREFIX = "data:image"


def enable_aci_import(repo_root: str | None) -> None:
    """Make `preocragent.aci` importable in `.tools/venvs/*` (+ OCR-ACI rows only).

    Those environments have no install of this repository; the sandbox binds
    only `preocragent/__init__.py` and `preocragent/aci/` at their original
    paths, so putting the repository root on `sys.path` exposes nothing else.
    """
    import sys

    if repo_root and repo_root not in sys.path:
        sys.path.insert(0, repo_root)


def submission_present(task_dir: Path, aci: bool) -> bool:
    """design 9 「제출과 종료 상태」: submission.json (+ OCR-ACI) or out/SUBMIT."""
    task_dir = Path(task_dir)
    return (task_dir / "submission.json").exists() if aci else (task_dir / "out" / "SUBMIT").exists()


def _plain(x):
    """pydantic / openai objects -> plain JSON values."""
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    for attr in ("model_dump", "dict"):
        f = getattr(x, attr, None)
        if callable(f):
            try:
                return _plain(f())
            except Exception:  # noqa: BLE001
                pass
    return repr(x)


def scrub_images(messages) -> tuple[list, list[dict]]:
    """Replace inline image data by a placeholder; return (scrubbed, images).

    `images` lists one entry per image: message index, role and byte size.
    """
    images: list[dict] = []

    def walk(x, msg_idx, role):
        if isinstance(x, dict):
            return {k: walk(v, msg_idx, role) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v, msg_idx, role) for v in x]
        if isinstance(x, str) and x.startswith(DATA_URL_PREFIX):
            payload = x.split(",", 1)[-1]
            info = {"message": msg_idx, "role": role, "b64_chars": len(payload),
                    "md5": hashlib.md5(payload.encode()).hexdigest()}
            images.append(info)
            return f"<image {info['b64_chars']} b64 chars md5 {info['md5']}>"
        return x

    out = []
    for i, m in enumerate(_plain(messages) or []):
        role = m.get("role") if isinstance(m, dict) else None
        out.append(walk(m, i, role))
    return out, images


TOOL_IMAGE_PLACEHOLDER = ("[image omitted: in this task only the first message carries an image; "
                          "tool results are text only]")


def keep_first_user_images(messages) -> tuple[list, int]:
    """Keep inline images only in the first user message; replace the others by a text part.

    design 9 「이미지·피드백 전달」: the montage is attached once to the task
    message and tool feedback is text only. OpenHands' `file_editor view` returns
    an `ImageContent` for image files whenever vision is on (needed for the
    montage), so processed images would otherwise reach the model. Returns the
    filtered messages (input left untouched) and the number of images dropped.
    """
    if not isinstance(messages, list):
        return messages, 0
    first_user = next((i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "user"), None)
    dropped = 0

    def is_image_part(p) -> bool:
        return isinstance(p, dict) and (p.get("type") in ("image_url", "image") or "image_url" in p)

    out = []
    for i, m in enumerate(messages):
        content = m.get("content") if isinstance(m, dict) else None
        if i == first_user or not isinstance(content, list) or not any(is_image_part(p) for p in content):
            out.append(m)
            continue
        parts = []
        for p in content:
            if is_image_part(p):
                dropped += 1
                parts.append({"type": "text", "text": TOOL_IMAGE_PLACEHOLDER})
            else:
                parts.append(p)
        out.append({**m, "content": parts})
    return out, dropped


def usage_of(response) -> dict:
    """prompt / completion / cached tokens of one OpenAI-style response (None when absent)."""
    u = getattr(response, "usage", None)
    if u is None and isinstance(response, dict):
        u = response.get("usage")
    if u is None:
        return {"prompt": None, "completion": None, "cached_prompt": None}
    get = (lambda k: u.get(k)) if isinstance(u, dict) else (lambda k: getattr(u, k, None))
    details = get("prompt_tokens_details")
    cached = None
    if details is not None:
        cached = details.get("cached_tokens") if isinstance(details, dict) else getattr(details, "cached_tokens", None)
    return {"prompt": get("prompt_tokens"), "completion": get("completion_tokens"), "cached_prompt": cached}


class RequestLog:
    """Append-only JSONL log of model requests (`<agent_log>/llm_calls.jsonl`)."""

    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        self.n = 0
        self.totals = {"prompt": 0, "completion": 0, "cached_prompt": None}
        self.last_error: str | None = None
        self.images_dropped = 0          # images removed by drop_later_images (all requests)
        self._pending_dropped = 0

    def wrap(self, fn, role: str = "agent"):
        """Wrap the framework's request function; log, then delegate."""

        def logged(*args, **kwargs):
            return self.call(fn, role, *args, **kwargs)

        return logged

    def drop_later_images(self, fn):
        """Wrap a request function so that only the first user message keeps its images.

        Put it outside `wrap` so the log shows what the model actually received.
        """

        def filtered(*args, **kwargs):
            if "messages" in kwargs:
                kwargs["messages"], n = keep_first_user_images(kwargs["messages"])
                self.images_dropped += n
                self._pending_dropped = n
            return fn(*args, **kwargs)

        return filtered

    def call(self, fn, role, *args, **kwargs):
        self.n += 1
        t0 = time.time()
        msgs, images = scrub_images(kwargs.get("messages") or [])
        rec = {"n": self.n, "role": role, "n_images": len(images), "images": images,
               "images_dropped": self._pending_dropped,
               "request": {k: (_plain(v) if k != "messages" else msgs) for k, v in kwargs.items()
                           if k not in ("api_key", "extra_headers", "headers", "tools")},
               "tool_names": [((t.get("function") or {}).get("name") if isinstance(t, dict) else None)
                              for t in _plain(kwargs.get("tools") or [])]}
        try:
            resp = fn(*args, **kwargs)
            usage = usage_of(resp)
            rec["usage"] = usage
            for k in ("prompt", "completion"):
                if usage[k] is not None:
                    self.totals[k] += usage[k]
            if usage["cached_prompt"] is not None:
                self.totals["cached_prompt"] = (self.totals["cached_prompt"] or 0) + usage["cached_prompt"]
            try:
                rec["response"] = _plain(resp.choices[0].message)
            except Exception:  # noqa: BLE001
                rec["response"] = None
            self.last_error = None
            return resp
        except BaseException as e:
            rec["error"] = f"{type(e).__name__}: {e}"
            self.last_error = rec["error"]
            raise
        finally:
            rec["seconds"] = round(time.time() - t0, 3)
            rec["usage_total"] = dict(self.totals, calls=self.n)
            if self.path:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False, default=repr) + "\n")


def write_result(path: str | Path, out: dict) -> None:
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=repr), "utf-8")


def read_text_tool_result(x) -> str:
    """ACI client functions already return the server JSON text; keep it verbatim."""
    return x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
