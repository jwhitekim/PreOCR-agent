"""OCR-ACI portability across agent-base, OpenHands and smolagents (AciFrameworkPortability).

The same photo and the same sequence of tool calls go through the three
framework paths (real sandbox, scripted LLM, real ACI server with EasyOCR) and
through the ACI client called directly. The server answers, the attempt records,
the submitted plan and the graded lines must be identical, and each framework
must hand the server's JSON text to the model unchanged. No real LLM is called.
"""

from __future__ import annotations

import ast
import json
import shutil
import uuid
from pathlib import Path

import cv2
import numpy as np
import pytest

from preocragent.aci import client
from preocragent.environment import bmod
from preocragent.environment.engines import OcrResult
from preocragent.runners import run as R
from preocragent.runners import task as T

needs_bwrap = pytest.mark.skipif(shutil.which("bwrap") is None, reason="bwrap not installed")
REPO = T.REPO
PID = "A" * 32
MODEL = "qwen3.8:27b"
FRAMEWORKS = {"agentbase_aci": "agent-base", "openhands_aci": "openhands", "smolagents_aci": "smolagents"}

# The tool-call sequence: invalid plan (format error), list plan, the same plan as a
# string (duplicate), a further string plan, history, submit.
CALLS = [
    ("view_photo", None),
    ("try_plan", "blur:9"),
    ("try_plan", [{"tool": "otsu", "level": 2}]),
    ("try_plan", "otsu:2"),
    ("try_plan", "resize:2"),
    ("get_history", None),
    ("submit", None),
]


def _line_image(text: str, w: int = 260) -> np.ndarray:
    img = np.full((48, w, 3), 235, np.uint8)
    cv2.putText(img, text, (6, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (20, 20, 20), 2)
    return img


@pytest.fixture
def data_root(tmp_path):
    root = tmp_path / "bmod"
    (root / "lines").mkdir(parents=True)
    listing = []
    for i, t in enumerate(["Total amount due", "Invoice number", "Thank you"]):
        lid = f"{PID}.jpg_rec_l{i:04d}.jpg"
        cv2.imwrite(str(root / "lines" / lid), _line_image(t))
        listing.append(f"{lid} {t}")
    (root / "train.easy").write_text("\n".join(listing) + "\n")
    for s in bmod.SPLITS:
        for d in bmod.DIFFICULTIES:
            (root / f"{s}.{d}").touch(exist_ok=True)
    T._split_lines.cache_clear()
    return root


class FakeGrader:
    """Grading engine (outside the ACI); identical for every framework."""

    def settings(self):
        return {"engine": "fake", "version": "0"}

    def __call__(self, image):
        return OcrResult(f"{image.shape[0]}x{image.shape[1]}", [0.9])


# --- scripted responses per framework ------------------------------------------------

def _agent_base(calls):
    plans = [{"subgoals": [], "rationale": "", "done": False,
              "action": {"tool": n, "args": {} if a is None else {"plan": a}}} for n, a in calls]
    plans.append({"subgoals": [], "rationale": "", "done": True, "action": None})
    return {"kind": "scripted", "responses": {"perception": ["state"] * 30, "planning": plans}}


def _openhands(calls, cfg):
    from preocragent.runners import openhands as OHR

    rs = [{"content": "", "tool_calls": [{"name": n, "arguments": {} if a is None else {"plan": a}}]}
          for n, a in calls]
    rs.append({"content": "", "tool_calls": [{"name": "finish", "arguments": {"message": "done"}}]})
    return {**OHR.llm_spec(MODEL, cfg), "kind": "scripted", "responses": rs}


def _smolagents(calls, cfg):
    from preocragent.runners import smolagents as SMR

    rs = [f"Thought: step.\n<code>\nprint({n}({'' if a is None else repr(a)}))\n</code>" for n, a in calls]
    rs.append("Thought: done.\n<code>\nfinal_answer('done')\n</code>")
    return {**SMR.llm_spec(MODEL, cfg), "kind": "scripted", "responses": rs}


def _strings(x):
    """Every string inside a logged LLM call (prompt text, message contents)."""
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


def _run(condition, data_root, out_root, seq=CALLS):
    framework = FRAMEWORKS[condition]
    override = {"max_steps": 12, "time_limit_s": 600}
    cfg = {**T.framework_config(framework), **override}
    llm = {"agent-base": lambda: _agent_base(seq), "openhands": lambda: _openhands(seq, cfg),
           "smolagents": lambda: _smolagents(seq, cfg)}[framework]()
    rec = R.run_photo(condition, MODEL, "easyocr", 0, PID, "train", out_root, data_root=data_root,
                      ocr=FakeGrader(), llm=llm, config_override=override)
    pdir = T.photo_dir(Path(out_root).resolve(), condition, MODEL, "easyocr", 0, PID)
    calls = [json.loads(l) for l in (pdir / "agent_log/llm_calls.jsonl").read_text().splitlines()]
    return rec, pdir, calls


def _direct(data_root, tmp_path, monkeypatch, seq=CALLS):
    """Reference: the same calls through `preocragent.aci.client` against a fresh server."""
    lines = T.photo_lines(data_root, "train", PID)
    td = T.prepare_task(lines, data_root, f"portability-direct-{uuid.uuid4().hex[:8]}",
                        montage_lines=R._montage_lines())
    pdir = tmp_path / "direct"
    pdir.mkdir(exist_ok=True)
    server = T.AciServer(td.task, pdir, "easyocr", REPO / "config/judgment/easyocr.yaml", T.ACI_CONFIG)
    try:
        monkeypatch.setenv(client.ENV_URL, server.url)
        outs = [getattr(client, n)() if a is None else getattr(client, n)(a) for n, a in seq]
        submission = json.loads((td.task / "submission.json").read_text())
    finally:
        server.stop()
        shutil.rmtree(td.root, ignore_errors=True)
    attempts = [json.loads(l) for l in (pdir / "attempts.jsonl").read_text().splitlines()]
    return outs, attempts, submission


# --- tests ---------------------------------------------------------------------------

def _aci_wrapper_calls(path: Path) -> set[str]:
    """Names called as `client.<name>(...)` in a runner child file."""
    tree = ast.parse(path.read_text("utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "client":
            names.add(node.attr)
    return names


def test_three_children_wrap_the_same_aci_client():
    """Each child imports only `preocragent.aci.client` and exposes exactly its four functions."""
    for child in ("agent_base_child.py", "openhands_child.py", "smolagents_child.py"):
        src = (REPO / "preocragent/runners" / child).read_text("utf-8")
        assert "from preocragent.aci import client" in src, child
        assert "preocragent.aci.session" not in src and "preocragent.aci.server" not in src, child
        assert _aci_wrapper_calls(REPO / "preocragent/runners" / child) == set(client.TOOL_NAMES), child


@needs_bwrap
def test_same_inputs_give_same_tool_outputs_and_decisions(data_root, tmp_path, monkeypatch):
    ref_outs, ref_attempts, ref_sub = _direct(data_root, tmp_path, monkeypatch)
    # the sequence exercises every decision path once
    tried = [json.loads(o) for o in ref_outs[1:5]]
    assert (tried[0]["status"], tried[0]["error"]) == ("rejected", "invalid_plan")
    assert tried[1]["status"] in ("kept", "rolled_back")
    assert (tried[2]["status"], tried[2]["error"]) == ("rejected", "duplicate_plan")

    runs = {c: _run(c, data_root, tmp_path / "runs") for c in FRAMEWORKS}
    instructions = T.instructions_text(1)
    first_instruction = None
    graded = {}
    aci_end = set()     # best attempt/score, finished reason, attempts used, submitted plan
    for cond, (rec, pdir, calls) in runs.items():
        assert rec["status"] == "submitted", (cond, rec.get("error"), rec.get("agent_end"))
        # 1. identical decisions: every attempt record (plan, status, error, score, signals, lines)
        attempts = [json.loads(l) for l in (pdir / "attempts.jsonl").read_text().splitlines()]
        assert attempts == ref_attempts, cond
        # 2. identical submitted plan and end state
        assert json.loads((pdir / "submission/submission.json").read_text()) == ref_sub, cond
        aci_end.add(json.dumps(rec["aci"], sort_keys=True))
        graded[cond] = (pdir / "lines.jsonl").read_text()
        # 3. each server answer reaches the model verbatim (submit ends the episode, so not logged)
        seen = "\n".join(s for c in calls for s in _strings(c))
        for (name, _), out in zip(CALLS[:-1], ref_outs[:-1]):
            assert out in seen, (cond, name, out[:200])
        # 4. the same instructions text, appended to the same task text
        text = (pdir / "agent_log/instruction.txt").read_text("utf-8")
        assert text.endswith(instructions), cond
        first_instruction = first_instruction or text
        assert text == first_instruction, cond
    # 5. common grading gives the same lines
    assert len(set(graded.values())) == 1
    assert len(aci_end) == 1, aci_end
    assert ref_sub["kind"] == "plan"


# Plans of a type the server rejects: a single dict, a list of strings, a number. Every
# framework must forward them to the server (no framework-side type check), so the
# format-error guardrail counts them the same way and ends the search on the third.
MALFORMED = [
    ("view_photo", None),
    ("try_plan", {"tool": "resize", "level": 2}),
    ("try_plan", ["resize:2"]),
    ("try_plan", 5),
    ("submit", None),
]


@needs_bwrap
def test_malformed_plan_types_reach_the_server_in_every_framework(data_root, tmp_path, monkeypatch):
    ref_outs, ref_attempts, ref_sub = _direct(data_root, tmp_path, monkeypatch, MALFORMED)
    tried = [json.loads(o) for o in ref_outs[1:4]]
    assert [(t["status"], t["error"]) for t in tried] == [("rejected", "invalid_plan")] * 3
    assert tried[-1]["finished_reason"] == "format_errors"
    assert [(a.get("status"), a.get("error")) for a in ref_attempts[1:]] == [("rejected", "invalid_plan")] * 3

    aci_end = set()
    for cond in FRAMEWORKS:
        rec, pdir, calls = _run(cond, data_root, tmp_path / "runs_malformed", MALFORMED)
        assert rec["status"] == "submitted", (cond, rec.get("error"), rec.get("agent_end"))
        attempts = [json.loads(l) for l in (pdir / "attempts.jsonl").read_text().splitlines()]
        assert attempts == ref_attempts, cond
        assert json.loads((pdir / "submission/submission.json").read_text()) == ref_sub, cond
        assert rec["aci"]["finished_reason"] == "format_errors", (cond, rec["aci"])
        aci_end.add(json.dumps(rec["aci"], sort_keys=True))
        seen = "\n".join(s for c in calls for s in _strings(c))
        for out in ref_outs[1:4]:
            assert out in seen, (cond, out[:200])
    assert len(aci_end) == 1, aci_end
