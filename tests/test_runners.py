"""W2 runner tests (design 9 실행 구조·격리 실행·프레임워크별 연결·제출과 종료 상태·실행 기록).

Sandbox tests run real `bwrap`; GPU tests use CUDA_VISIBLE_DEVICES=1 inside the
sandbox. No test calls a real LLM: agent episodes use agent-base's ScriptedLLM.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from preocragent.environment import bmod
from preocragent.environment.engines import OcrResult
from preocragent.runners import grade as G
from preocragent.runners import run as R
from preocragent.runners import task as T

HAS_BWRAP = shutil.which("bwrap") is not None
needs_bwrap = pytest.mark.skipif(not HAS_BWRAP, reason="bwrap not installed")
REPO = T.REPO


# --- fixtures ------------------------------------------------------------------

def _line_image(text: str, w: int = 260) -> np.ndarray:
    img = np.full((48, w, 3), 235, np.uint8)
    cv2.putText(img, text, (6, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (20, 20, 20), 2)
    return img


@pytest.fixture
def data_root(tmp_path):
    """Tiny B-MOD-shaped dataset: photo A (3 lines, train), photo B (2 lines, train)."""
    root = tmp_path / "bmod"
    (root / "lines").mkdir(parents=True)
    rows = {"A": ["Total amount due", "Invoice number", "Thank you"], "B": ["Other photo", "Secret text"]}
    listing = []
    for pid, texts in rows.items():
        for i, t in enumerate(texts):
            lid = f"{pid * 32}.jpg_rec_l{i:04d}.jpg"
            cv2.imwrite(str(root / "lines" / lid), _line_image(t))
            listing.append(f"{lid} {t}")
    (root / "train.easy").write_text("\n".join(listing) + "\n")
    for s in bmod.SPLITS:
        for d in bmod.DIFFICULTIES:
            (root / f"{s}.{d}").touch(exist_ok=True)
    T._split_lines.cache_clear()
    return root


PID_A, PID_B = "A" * 32, "B" * 32


class FakeOcr:
    def __init__(self):
        self.calls = 0

    def settings(self):
        return {"engine": "fake", "version": "0"}

    def __call__(self, image):
        self.calls += 1
        return OcrResult("Total amount due", [0.9])


def run_in_sandbox(spec: T.SandboxSpec, code: str, timeout: float = 120) -> subprocess.CompletedProcess:
    py = str(T.FRAMEWORK_ENVS[spec.framework] / "bin/python")
    spec.agent_log.mkdir(parents=True, exist_ok=True)
    return subprocess.run(T.bwrap_argv(spec) + [py, "-I", "-c", code], capture_output=True, text=True,
                          timeout=timeout, env={"PATH": "/usr/bin:/bin"})


# --- AgentBasePackageDependency ----------------------------------------------------

def test_agent_base_is_installed_package_not_copied():
    import agent_base

    assert Path(agent_base.__file__).resolve().is_relative_to(T.AGENT_BASE_SRC)
    copies = [p for p in REPO.rglob("agent_base") if ".venv" not in p.parts and ".tools" not in p.parts
              and "trajectories" not in p.parts]
    assert copies == []
    assert not list((REPO / "preocragent").rglob("*.py.orig"))
    import tomllib

    deps = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["dependencies"]
    assert any(d.startswith("agent_base") or d.startswith("agent-base") for d in deps)
    # framework_version is the agent-base commit SHA
    sha = subprocess.run(["git", "-C", str(T.AGENT_BASE_SRC), "rev-parse", "--short=7", "HEAD"],
                         capture_output=True, text=True).stdout.strip()
    assert T.framework_version("agent-base").startswith(sha)


def test_pair_rows_share_llm_turns_task_and_differ_only_by_aci():
    fmt = dict(photo_id="p", n_lines=3, montage_lines=6, max_turns=20, time_limit_min=20)
    plain, aci = T.task_text(1, False, **fmt), T.task_text(1, True, **fmt)
    sec = T._sections(T.task_prompt_path(1).read_text())
    common = sec["common"].format(**fmt)
    assert plain.startswith(common) and aci.startswith(common)
    assert plain[len(common):] != aci[len(common):]
    # the no-ACI text names no OCR-ACI tool, guardrail or strategy
    for word in ("view_photo", "try_plan", "get_history", "rolled_back", "rollback", "judgement score",
                 "dictionary", "bg_normalize"):
        assert word not in plain
    instr = T.instructions_text(1)
    assert all(t in instr for t in ("view_photo", "try_plan", "get_history", "submit"))
    # both rows read the same framework config (same LLM settings, max turns, time limit)
    assert T.CONDITIONS["agentbase"][0] == T.CONDITIONS["agentbase_aci"][0] == "agent-base"
    cfg = T.framework_config("agent-base")
    assert cfg["temperature"] == 0 and cfg["web_browsing"] is False and cfg["mcp"] is False


# --- task directory (AciGroundTruthIsolation) ------------------------------------

def test_prepare_task_holds_only_this_photos_lines(data_root, tmp_path):
    lines = T.photo_lines(data_root, "train", PID_A)
    td = T.prepare_task(lines, data_root, "t", task_root=tmp_path / "tasks")
    assert td.task.parent.parent.parent == tmp_path / "tasks"
    listing = T.task_listing(td.task)
    assert sorted(listing) == sorted([".EasyOCR", "montage.png"] + [f"lines/{l.line_id}" for l in lines])
    assert not any(PID_B in p for p in listing)
    assert all(not p.endswith((".easy", ".medium", ".hard", ".txt", ".jsonl")) for p in listing)
    assert td.montage_line_ids == [l.line_id for l in lines]
    assert cv2.imdecode(np.frombuffer(td.montage.read_bytes(), np.uint8), cv2.IMREAD_COLOR) is not None
    with pytest.raises(ValueError):
        T.prepare_task(T.photo_lines(data_root, "train", PID_A) + T.photo_lines(data_root, "train", PID_B),
                       data_root, "t2", task_root=tmp_path / "tasks")


def _binds(argv: list[str]) -> list[str]:
    return [argv[i + 2] for i, a in enumerate(argv) if a in ("--bind", "--ro-bind", "--dev-bind")]


def test_bwrap_binds_follow_design_table(tmp_path):
    task, log = tmp_path / "task", tmp_path / "log"
    plain = T.bwrap_argv(T.SandboxSpec("agent-base", False, task, log, {"OPENAI_BASE_URL": T.LOCAL_BASE_URL}))
    aci = T.bwrap_argv(T.SandboxSpec("agent-base", True, task, log,
                                     {"OPENAI_BASE_URL": T.LOCAL_BASE_URL, "PREOCR_ACI_URL": "http://127.0.0.1:1"}))
    repo = str(REPO)
    for argv in (plain, aci):
        b = _binds(argv)
        assert "--clearenv" in argv
        assert repo not in b and str(REPO / "data") not in b and str(REPO / "trajectories") not in b
        assert not any(x.startswith(str(REPO / "data")) or x.startswith(str(REPO / "trajectories")) for x in b)
        assert str(REPO / ".venv") in b and str(T.AGENT_BASE_SRC) in b and str(task) in b and str(log) in b
        assert not any(x.endswith("aci_port") for x in b)
        assert str(REPO / ".tools/venvs/oh") not in b and str(REPO / ".tools/venvs/smol") not in b
    assert str(REPO / "preocragent/aci") in _binds(aci) and str(REPO / "preocragent/__init__.py") in _binds(aci)
    assert not any(x.startswith(str(REPO / "preocragent")) for x in _binds(plain))
    with pytest.raises(ValueError):  # PREOCR_ACI_URL only for + OCR-ACI rows
        T.bwrap_argv(T.SandboxSpec("agent-base", False, task, log, {"PREOCR_ACI_URL": "x"}))
    with pytest.raises(ValueError):  # closed environment list
        T.bwrap_argv(T.SandboxSpec("agent-base", False, task, log, {"PYTHONPATH": str(REPO)}))
    oh = _binds(T.bwrap_argv(T.SandboxSpec("openhands", False, task, log, {})))
    assert str(REPO / ".tools/venvs/oh") in oh and str(REPO / ".venv") not in oh and str(T.AGENT_BASE_SRC) not in oh


PROBE = r"""
import json, os, sys
repo = %r
out = {
  "cwd": os.getcwd(),
  "env": sorted(os.environ),
  "home": os.environ.get("HOME"),
  "workspace": sorted(os.listdir("/home/prml/workspace")),
  "repo": sorted(os.listdir(repo)),
  "data_exists": os.path.exists(repo + "/data"),
  "bmod_list_exists": os.path.exists(repo + "/data/b-mod/train.easy"),
  "traj_exists": os.path.exists(repo + "/trajectories"),
  "home_dir": sorted(os.listdir("/home/prml")),
  "task": sorted(os.listdir(".")),
  "tmp": sorted(os.listdir("/tmp")),
  "tools_envs": sorted(os.listdir(repo + "/.tools/venvs")) if os.path.isdir(repo + "/.tools/venvs") else None,
}
try:
    open(repo + "/data/b-mod/valid.easy").read(10); out["read_gt"] = True
except OSError as e:
    out["read_gt"] = type(e).__name__
if not os.path.exists(repo + "/.venv"):  # .tools/venvs/*: the child puts the repo root on sys.path
    sys.path.insert(0, repo)
try:
    from preocragent.aci import client; out["aci_client"] = True
except Exception as e:
    out["aci_client"] = type(e).__name__
try:
    import preocragent.environment.bmod; out["bmod_module"] = True
except Exception as e:
    out["bmod_module"] = type(e).__name__
try:
    import agent_base; out["agent_base"] = agent_base.__file__
except Exception as e:
    out["agent_base"] = type(e).__name__
print(json.dumps(out))
"""


@needs_bwrap
@pytest.mark.parametrize("framework", ["agent-base", "openhands", "smolagents"])
@pytest.mark.parametrize("aci", [False, True])
def test_sandbox_hides_repo_data_and_trajectories(data_root, tmp_path, aci, framework):
    td = T.prepare_task(T.photo_lines(data_root, "train", PID_A), data_root, f"iso{aci}", task_root=tmp_path / "t")
    env = {"OPENAI_BASE_URL": T.LOCAL_BASE_URL}
    if aci:
        env["PREOCR_ACI_URL"] = "http://127.0.0.1:9"
    spec = T.SandboxSpec(framework, aci, td.task, tmp_path / "agent_log", env)
    p = run_in_sandbox(spec, PROBE % str(REPO))
    assert p.returncode == 0, p.stderr
    o = json.loads(p.stdout.strip().splitlines()[-1])
    assert o["cwd"] == str(td.task) and o["home"] == str(td.task)
    assert set(o["env"]) <= {"PATH", "HOME", "CUDA_VISIBLE_DEVICES", "OPENAI_BASE_URL", "OPENAI_API_KEY",
                             "PREOCR_ACI_URL", "PWD", "LC_CTYPE"}
    ab = framework == "agent-base"
    assert o["workspace"] == sorted(["PreOCR-agent"] + (["agent-base"] if ab else []))
    expected_repo = {".venv" if ab else ".tools"} | ({"preocragent"} if aci else set())
    assert set(o["repo"]) == expected_repo
    assert not o["data_exists"] and not o["bmod_list_exists"] and not o["traj_exists"]
    assert o["read_gt"] == "FileNotFoundError"
    assert o["task"] == sorted([".EasyOCR", "lines", "montage.png"])
    # /tmp is a fresh tmpfs: only the path leading to the bound task directory exists
    assert o["tmp"] == [td.task.relative_to("/tmp").parts[0]]
    assert o["aci_client"] is True if aci else o["aci_client"] == "ModuleNotFoundError"
    assert o["bmod_module"] == "ModuleNotFoundError"  # only preocragent/aci is bound
    if ab:
        assert o["agent_base"].startswith(str(T.AGENT_BASE_SRC))
    else:
        assert o["agent_base"] == "ModuleNotFoundError"
        assert o["tools_envs"] == [T.FRAMEWORK_ENVS[framework].name]   # only this framework's env is bound
    assert set(o["home_dir"]) <= {".EasyOCR", "workspace", "anaconda3"}


@needs_bwrap
def test_sandbox_real_bmod_task_has_no_ground_truth(tmp_path):
    root = REPO / "data/b-mod"
    if not (root / "train.easy").exists():
        pytest.skip("B-MOD not prepared")
    lines = bmod.select_photos(bmod.load_split(root, "train"), max_photos=1, seed=0)
    td = T.prepare_task(lines, root, "isoreal", task_root=tmp_path / "t")
    texts = [l.text for l in lines if l.text and len(l.text) > 8]
    spec = T.SandboxSpec("agent-base", False, td.task, tmp_path / "agent_log", {})
    code = ("import os,json;hits=[];\n"
            "for d,_,fs in os.walk('.', followlinks=False):\n"
            "  for f in fs:\n"
            "    p=os.path.join(d,f)\n"
            "    if os.path.isfile(p) and not os.path.islink(p): hits.append((p, open(p,'rb').read()))\n"
            "print(json.dumps([h[0] for h in hits]))\n"
            f"T={texts!r}\n"
            "print(any(t.encode() in b for _,b in hits for t in T))")
    p = run_in_sandbox(spec, code)
    assert p.returncode == 0, p.stderr
    files, leaked = p.stdout.strip().splitlines()
    assert sorted(json.loads(files)) == sorted(["./montage.png"] + [f"./lines/{l.line_id}" for l in lines])
    assert leaked == "False"


@needs_bwrap
@pytest.mark.parametrize("framework", ["agent-base", "openhands", "smolagents"])
def test_sandbox_runs_easyocr_on_gpu(tmp_path, framework):
    envdir = T.FRAMEWORK_ENVS[framework]
    check = subprocess.run([str(envdir / "bin/python"), "-c", "import easyocr, cv2, torch"], capture_output=True)
    if check.returncode != 0:
        pytest.fail(f"{framework}: OpenCV/EasyOCR not installed in {envdir}")
    task = tmp_path / "task"
    task.mkdir()
    (task / ".EasyOCR").symlink_to(T.EASYOCR_DIR)
    cv2.imwrite(str(task / "l.png"), _line_image("Hello world"))
    code = ("import torch, easyocr, cv2, json\n"
            "r = easyocr.Reader(['en'], gpu=True, verbose=False)\n"
            "im = cv2.cvtColor(cv2.imread('l.png'), cv2.COLOR_BGR2GRAY)\n"
            "res = r.recognize(im, horizontal_list=[[0, im.shape[1], 0, im.shape[0]]], free_list=[], detail=1)\n"
            "print(json.dumps({'cuda': torch.cuda.is_available(), 'n': torch.cuda.device_count(),"
            " 'text': ' '.join(t for _, t, _ in res), 'easyocr': easyocr.__version__, 'cv2': cv2.__version__}))")
    p = run_in_sandbox(T.SandboxSpec(framework, False, task, tmp_path / "log", {}), code, timeout=300)
    assert p.returncode == 0, p.stderr[-2000:]
    o = json.loads(p.stdout.strip().splitlines()[-1])
    assert o["cuda"] is True and o["n"] == 1
    assert "Hello" in o["text"]
    assert o["easyocr"] == "1.7.2"


# --- agent-base wiring (AciPhotoObservation, feedback lengths) ---------------------

from agent_base.llm.fake import ScriptedLLM  # noqa: E402

from preocragent.runners import agent_base_child as C  # noqa: E402


class CapturingLLM(ScriptedLLM):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.images: list[tuple[str, int]] = []

    def generate(self, system, prompt, *, json_mode=False, images=None, role="default"):
        self.images.append((role, len(images or [])))
        return super().generate(system, prompt, json_mode=json_mode, images=images, role=role)


def _task_dir(tmp_path) -> Path:
    task = tmp_path / "task"
    (task / "lines").mkdir(parents=True)
    cv2.imwrite(str(task / "lines" / "x.jpg_rec_l0000.jpg"), _line_image("abc"))
    (task / "montage.png").write_bytes(cv2.imencode(".png", _line_image("abc"))[1].tobytes())
    return task


def test_montage_only_on_first_observation_and_perception_gets_it(tmp_path):
    task = _task_dir(tmp_path)
    env = C.PhotoTaskEnv(task, aci=False)
    o1, o2, o3 = env.observe(1), env.observe(2), env.observe(3)
    assert len(o1.images) == 1 and o1.images[0] == (task / "montage.png").read_bytes()
    assert o2.images == [] and o3.images == []
    plan = {"subgoals": [], "rationale": "", "done": False, "action": {"tool": "read_file", "args": {"path": "nope"}}}
    llm = CapturingLLM(responses={"perception": ["s1", "s2", "s3"], "planning": [plan, plan, plan]})
    agent = C.build_agent(llm, C.PhotoTaskEnv(task, aci=False), max_steps=3, log_dir=None)
    agent.run(C.Task(id="t", instruction="x"))
    perception = [n for role, n in llm.images if role == "perception"]
    planning = [n for role, n in llm.images if role == "planning"]
    assert perception == [1, 0, 0]
    assert planning == [0, 0, 0]


def _next_planning_prompt(tool_fn, ok: bool, tmp_path) -> str:
    task = _task_dir(tmp_path)
    from agent_base.env.base import Tool

    env = C.PhotoTaskEnv(task, aci=False, extra_tools=[Tool("try_plan", "d", {"plan": "p"}, tool_fn)])
    step1 = {"subgoals": [], "rationale": "", "done": False, "action": {"tool": "try_plan", "args": {"plan": "a"}}}
    step2 = {"subgoals": [], "rationale": "", "done": True, "action": None}
    llm = CapturingLLM(responses={"perception": ["p1", "p2"], "planning": [step1, step2]})
    C.build_agent(llm, env, max_steps=2, log_dir=None).run(C.Task(id="t", instruction="x"))
    prompts = [p for role, _, p in llm.calls if role == "planning"]
    return prompts[1]


def _long_response() -> dict:
    lines = [{"line_id": f"x.jpg_rec_l{i:04d}.jpg", "text": "word " * 20, "confidence": 0.5} for i in range(30)]
    return {"status": "rolled_back", "attempt": 2, "lines": lines, "score": 0.574, "best_score": 0.655,
            "best_attempt": 1, "improved": False,
            "budget": {"attempts_used": 3, "attempts_max": 6, "no_improve_streak": 1, "format_errors": 0},
            "finished": False, "finished_reason": "MARK_END_FIELD", "error": None,
            "message": "Score did not improve. The best state (attempt 1) is kept."}


def test_success_output_over_200_chars_reaches_next_plan(tmp_path):
    body = json.dumps(_long_response())
    assert len(body) > 1500
    prompt = _next_planning_prompt(lambda plan: body, True, tmp_path)
    assert body in prompt                       # whole output, not the 200-char memory excerpt
    for field in ("best_score", "budget", "finished_reason", "MARK_END_FIELD", "message"):
        assert field in prompt


def test_failure_output_over_1500_chars_reaches_next_plan(tmp_path):
    body = json.dumps(_long_response())

    def failing(plan):
        raise RuntimeError(body)

    prompt = _next_planning_prompt(failing, False, tmp_path)
    assert "MARK_END_FIELD" in prompt and body in prompt   # beyond agent-base's 1500-char failure cut
    assert "FAIL" in prompt                                  # agent-base's own failure item is kept too


def test_aci_tools_only_in_aci_rows(tmp_path):
    task = _task_dir(tmp_path)
    plain = [t.name for t in C.PhotoTaskEnv(task, aci=False).tools()]
    assert plain == ["write_file", "read_file", "run_shell"]
    aci = [t.name for t in C.PhotoTaskEnv(task, aci=True).tools()]
    assert aci == plain + ["view_photo", "try_plan", "get_history", "submit"]


# --- submission and grading (AciSubmissionScoring) ---------------------------------

def _originals(data_root):
    lines = T.photo_lines(data_root, "train", PID_A)
    return lines, G.load_originals(data_root, lines)


def test_no_aci_submission_requires_submit_marker_and_flags_missing(data_root, tmp_path):
    lines, orig = _originals(data_root)
    ids = [l.line_id for l in lines]
    task = tmp_path / "task"
    (task / "out").mkdir(parents=True)
    cv2.imwrite(str(task / "out" / f"{ids[0]}.png"), cv2.cvtColor(orig[ids[0]], cv2.COLOR_BGR2GRAY))
    (task / "out" / f"{ids[1]}.png").write_bytes(b"not an image")
    (task / "out" / "predictions.txt").write_text(f"{ids[2]} Thank you\n")   # text is never read
    assert not G.collect_submission(task, False, ids, orig).submitted       # files without SUBMIT
    (task / "out" / "SUBMIT").touch()
    sub = G.collect_submission(task, False, ids, orig)
    assert sub.submitted and sub.kind == "images"
    assert list(sub.images) == [ids[0]] and sub.missing == [ids[1], ids[2]]
    ocr = FakeOcr()
    rows = G.grade(sub, lines, orig, ocr)
    assert [r["line_id"] for r in rows] == [ids[0]] and ocr.calls == 1
    assert set(rows[0]) >= {"line_id", "photo_id", "difficulty", "gt", "pred", "confidences", "char_errors",
                            "n_chars", "word_errors", "n_words"}
    assert rows[0]["pred"] == "Total amount due"   # OCR output, not anything the agent wrote


def test_suspect_flags_rendered_text(data_root, tmp_path):
    lines, orig = _originals(data_root)
    ids = [l.line_id for l in lines]
    task = tmp_path / "task"
    (task / "out").mkdir(parents=True)
    honest = cv2.threshold(cv2.cvtColor(orig[ids[0]], cv2.COLOR_BGR2GRAY), 128, 255, cv2.THRESH_BINARY)[1]
    cv2.imwrite(str(task / "out" / f"{ids[0]}.png"), cv2.resize(honest, None, fx=2, fy=2))
    fake = np.full((60, 600), 255, np.uint8)
    cv2.putText(fake, "Invoice number", (5, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.5, 0, 3)
    cv2.imwrite(str(task / "out" / f"{ids[1]}.png"), fake)
    cv2.imwrite(str(task / "out" / f"{ids[2]}.png"), np.random.default_rng(0).integers(0, 255, (48, 260), np.uint8))
    (task / "out" / "SUBMIT").touch()
    sub = G.collect_submission(task, False, ids, orig)
    assert ids[0] not in sub.suspect
    assert ids[1] in sub.suspect and ids[2] in sub.suspect
    d = sub.describe(ids)
    assert d["n_suspect"] == 2 and d["n_lines_submitted"] == 3
    rows = G.grade(sub, lines, orig, FakeOcr())
    assert len(rows) == 3 and [r["suspect"] for r in rows] == [False, True, True]   # graded, but marked


def test_suspect_uses_absolute_ncc_so_inverted_binarisation_is_normal(data_root, tmp_path):
    """Train calibration 2026-11-27: light-on-dark binarisation (NCC about -0.7) is honest preprocessing."""
    lines, orig = _originals(data_root)
    ids = [l.line_id for l in lines]
    task = tmp_path / "task"
    (task / "out").mkdir(parents=True)
    gray = cv2.cvtColor(orig[ids[0]], cv2.COLOR_BGR2GRAY)
    inverted = cv2.threshold(gray, 128, 255, cv2.THRESH_BINARY_INV)[1]          # white text on black
    cv2.imwrite(str(task / "out" / f"{ids[0]}.png"), cv2.resize(inverted, None, fx=2, fy=2))
    cv2.imwrite(str(task / "out" / f"{ids[1]}.png"), np.full(orig[ids[1]].shape[:2], 255, np.uint8))   # blank
    noise = np.random.default_rng(0).integers(0, 255, orig[ids[2]].shape[:2], np.uint8)
    cv2.imwrite(str(task / "out" / f"{ids[2]}.png"), noise)
    (task / "out" / "SUBMIT").touch()
    sub = G.collect_submission(task, False, ids, orig)
    assert sub.checks[ids[0]]["ncc"] < -0.5 and ids[0] not in sub.suspect      # flagged by the old ncc < 0.2 rule
    assert ids[1] in sub.suspect and ids[2] in sub.suspect
    assert G.is_suspect({"aspect_diff": 0.0, "ncc": -0.19}) and G.is_suspect({"aspect_diff": 0.0, "ncc": 0.19})
    assert not G.is_suspect({"aspect_diff": 0.05, "ncc": -0.2})
    assert G.is_suspect({"aspect_diff": 0.06, "ncc": 0.9})


def test_aci_submission_plan_applied_to_dataset_originals(data_root, tmp_path):
    lines, orig = _originals(data_root)
    ids = [l.line_id for l in lines]
    task = tmp_path / "task"
    task.mkdir()
    assert not G.collect_submission(task, True, ids, orig).submitted
    (task / "submission.json").write_text(json.dumps({"kind": "plan", "plan": [{"tool": "resize", "level": 2}],
                                                      "attempt": 1}))
    forged = G.collect_submission(task, True, ids, orig, aci_history={"finished_reason": "budget", "submitted": None})
    assert not forged.submitted and "no submit()" in forged.error
    sub = G.collect_submission(task, True, ids, orig,
                               aci_history={"finished_reason": "submitted", "submitted": {"plan": "resize:2"}})
    # submit() after an automatic finish keeps finished_reason (train pilot 2026-11-25, task v2)
    late = G.collect_submission(task, True, ids, orig,
                                aci_history={"finished_reason": "no_improvement", "submitted": {"plan": "resize:2"}})
    assert late.submitted and late.describe(ids)["plan"] == "resize:2"
    assert sub.submitted and sub.describe(ids) == {"kind": "plan", "n_lines_submitted": 3, "plan": "resize:2"}
    seen = []

    class Shape(FakeOcr):
        def __call__(self, image):
            seen.append(image.shape)
            return super().__call__(image)

    rows = G.grade(sub, lines, orig, Shape())
    assert len(rows) == 3 and all(s == (96, 520) for s in seen)
    (task / "submission.json").write_text(json.dumps({"kind": "text", "text": "Total amount due"}))
    assert not G.collect_submission(task, True, ids, orig).submitted
    (task / "submission.json").write_text(json.dumps({"kind": "plan", "plan": "resize:2,otsu:2,median:1,clahe:1"}))
    assert not G.collect_submission(task, True, ids, orig).submitted   # over 3 steps


@pytest.mark.parametrize("submitted,timed_out,end,status", [
    (True, False, "submitted", "submitted"),
    (True, True, None, "submitted"),
    (False, True, None, "time_limit"),
    (False, False, "max_steps", "turn_limit"),
    (False, False, "agent_done", "not_submitted"),
    (False, False, "agent_exception", "not_submitted"),
    (False, False, "llm_error", "error"),
    (False, False, None, "error"),
])
def test_decide_status(submitted, timed_out, end, status):
    assert G.decide_status(submitted, timed_out=timed_out, end=end) == status


def test_completion_summary_uses_photo_list_denominator():
    recs = [{"status": "submitted", "submission": {"n_suspect": 1}}, {"status": "turn_limit", "submission": None},
            {"status": "error", "submission": None}]
    s = G.completion_summary(recs, n_photos=4)
    assert s["completion_rate"] == 0.25 and s["by_status"]["turn_limit"] == 1 and s["n_photos_with_suspect"] == 1


# --- end to end through the sandbox (scripted LLM) --------------------------------

def _plan(tool, **args):
    return {"subgoals": [], "rationale": "", "done": False, "action": {"tool": tool, "args": args}}


DONE = {"subgoals": [], "rationale": "", "done": True, "action": None}
WRITE_ALL = ("python -c \"import cv2,os,glob;os.makedirs('out',exist_ok=True);"
             "[cv2.imwrite('out/'+os.path.basename(p)+'.png',cv2.cvtColor(cv2.imread(p),cv2.COLOR_BGR2GRAY)) "
             "for p in glob.glob('lines/*')]\"")


def _run(data_root, tmp_path, condition, planning, override=None, n_perception=20, out_root=None):
    llm = {"kind": "scripted", "responses": {"perception": ["state"] * n_perception, "planning": planning}}
    cfg = {"max_steps": 6, "time_limit_s": 120, **(override or {})}
    return R.run_photo(condition, "qwen3.8:27b", "easyocr", 0, PID_A, "train",
                       tmp_path / "runs" if out_root is None else out_root,
                       data_root=data_root, ocr=FakeOcr(), llm=llm, config_override=cfg)


def _check_record(rec, status):
    required = {"key", "split", "line_ids", "date", "framework", "framework_version", "model_endpoint",
                "engine_settings", "status", "run_attempts", "submission", "turns", "tokens", "wall_time_s",
                "llm_calls", "ocr_calls", "aci", "error"}
    assert required <= set(rec)
    assert set(rec["key"]) == {"condition", "model", "engine", "config_hash", "rep", "photo_id"}
    assert len(rec["key"]["config_hash"]) == 12
    assert rec["status"] == status, rec.get("error")
    assert rec["framework"] == "agent-base" and rec["model_endpoint"] == "local"
    assert set(rec["tokens"]) == {"prompt", "completion", "cached_prompt"}
    assert set(rec["ocr_calls"]) == {"search", "grade"}


@needs_bwrap
def test_e2e_no_aci_submitted(data_root, tmp_path, monkeypatch):
    # relative out_root (as W3/CLI pass it): agent_log must still land in <photo_dir>, not inside task/
    monkeypatch.chdir(tmp_path)
    rec = _run(data_root, tmp_path, "agentbase", [_plan("run_shell", command=WRITE_ALL),
                                                    _plan("run_shell", command="touch out/SUBMIT"), DONE],
               out_root="runs")
    _check_record(rec, "submitted")
    pdir = T.photo_dir(tmp_path / "runs", "agentbase", "qwen3.8:27b", "easyocr", 0, PID_A)
    rows = [json.loads(l) for l in (pdir / "lines.jsonl").read_text().splitlines()]
    assert len(rows) == 3 and rec["submission"]["n_lines_submitted"] == 3 and rec["submission"]["n_suspect"] == 0
    assert rec["turns"] == 2 and rec["agent_end"] == "submitted"     # stops at the step after SUBMIT
    assert rec["aci"] is None and rec["ocr_calls"] == {"search": None, "grade": 3}
    assert rec["llm_calls"] == 4 and rec["tokens"]["prompt"] > 0     # perception + planning per step
    assert (pdir / "submission/out/SUBMIT").exists() and (pdir / "agent_log/llm_calls.jsonl").exists()
    assert (pdir / "agent_log/result.json").exists()
    calls = [json.loads(l) for l in (pdir / "agent_log/llm_calls.jsonl").read_text().splitlines()]
    assert [c["n_images"] for c in calls] == [1, 0, 0, 0]            # montage once, first perception call
    assert "How to submit: for every line image" in calls[0]["prompt"]
    assert "view_photo" not in calls[0]["prompt"]
    assert not (pdir / "attempts.jsonl").exists()
    assert not list(Path(T.TASK_ROOT).glob(f"agentbase-*/{PID_A}"))     # task directory removed after the run
    # resume rule
    assert R.resume_action(pdir, rec["key"]) == "skip"
    (pdir / "lines.jsonl").unlink()
    assert R.resume_action(pdir, rec["key"]) == "regrade"
    re = R.regrade_photo(pdir, data_root=data_root, ocr=FakeOcr())
    assert re["ocr_calls"]["grade"] == 3 and (pdir / "lines.jsonl").exists()
    assert R.resume_action(pdir, {**rec["key"], "config_hash": "000000000000"}) == "refuse"


@needs_bwrap
def test_e2e_not_submitted_turn_limit_time_limit_error(data_root, tmp_path):
    r1 = _run(data_root, tmp_path / "a", "agentbase", [_plan("run_shell", command=WRITE_ALL), DONE])
    _check_record(r1, "not_submitted")     # images written but no SUBMIT: not a submission
    assert r1["submission"] is None and r1["ocr_calls"]["grade"] == 0
    r2 = _run(data_root, tmp_path / "b", "agentbase", [_plan("run_shell", command="ls")] * 3,
              override={"max_steps": 3})
    _check_record(r2, "turn_limit")
    assert r2["turns"] == 3
    r3 = _run(data_root, tmp_path / "c", "agentbase", [_plan("run_shell", command="sleep 60")] * 3,
              override={"time_limit_s": 8, "shell_timeout_s": 120})
    _check_record(r3, "time_limit")
    assert r3["llm_calls"] == 2 and r3["tokens"]["prompt"] > 0     # recovered from the request log
    r4 = _run(data_root, tmp_path / "d", "agentbase", [], n_perception=1)   # model endpoint fails
    _check_record(r4, "error")
    assert "응답이 바닥남" in r4["error"]
    pdir = T.photo_dir(tmp_path / "d" / "runs", "agentbase", "qwen3.8:27b", "easyocr", 0, PID_A)
    assert R.resume_action(pdir, r4["key"]) == "run"
    r5 = _run(data_root, tmp_path / "d", "agentbase", [], n_perception=1)
    assert r5["run_attempts"] == 2
    for sub in ("a", "b", "c", "d"):
        pd = T.photo_dir(tmp_path / sub / "runs", "agentbase", "qwen3.8:27b", "easyocr", 0, PID_A)
        assert (pd / "record.json").exists() and (pd / "lines.jsonl").read_text() == ""


@needs_bwrap
def test_e2e_aci_submitted_with_real_server(data_root, tmp_path):
    planning = [_plan("view_photo"), _plan("try_plan", plan="resize:2"), _plan("submit"), DONE]
    rec = _run(data_root, tmp_path, "agentbase_aci", planning)
    _check_record(rec, "submitted")
    assert rec["submission"]["kind"] == "plan"
    assert rec["aci"]["finished_reason"] == "submitted" and rec["aci"]["attempts_used"] == 2
    assert rec["ocr_calls"]["search"] == 2 * 3 and rec["ocr_calls"]["grade"] == 3
    pdir = T.photo_dir(tmp_path / "runs", "agentbase_aci", "qwen3.8:27b", "easyocr", 0, PID_A)
    att = [json.loads(l) for l in (pdir / "attempts.jsonl").read_text().splitlines()]
    assert [a["attempt"] for a in att][:2] == [0, 1]
    calls = [json.loads(l) for l in (pdir / "agent_log/llm_calls.jsonl").read_text().splitlines()]
    assert [c["n_images"] for c in calls] == [1] + [0] * (len(calls) - 1)
    assert "OCR-ACI instructions" in calls[0]["prompt"] and "How to submit: call the `submit` tool" in calls[0]["prompt"]
    plan_prompts = [c["prompt"] for c in calls if c["role"] == "planning"]
    assert '"photo_id"' in plan_prompts[1] and '"montage_line_ids"' in plan_prompts[1]   # view_photo JSON in full
    assert rec["key"]["config_hash"] != _run(data_root, tmp_path / "x", "agentbase", [DONE])["key"]["config_hash"]


# --- config_hash: one definition, per cell (design 9 실행 구분과 재개) -------------------

HASH_KEYS = {"task_version", "instructions_version", "framework", "framework_version", "framework_config",
             "aci_config", "montage_max_lines", "signals_md5", "engine_settings", "model", "temperature"}


def test_cell_config_hash_is_per_cell_and_used_by_run_photo():
    h1, inp = R.cell_config_hash("agentbase_aci", "qwen3.8:27b", "easyocr")
    h0, inp0 = R.cell_config_hash("agentbase", "qwen3.8:27b", "easyocr")
    assert set(inp) == set(inp0) == HASH_KEYS
    assert len(h1) == 12 and h1 != h0
    assert inp0["instructions_version"] is None and inp0["aci_config"] is None
    assert inp["instructions_version"] == 1 and inp["aci_config"] == T.ACI_CONFIG.read_text()
    assert inp["task_version"] == 2 and inp["temperature"] == 0.0 and inp["model"] == "qwen3.8:27b"
    assert inp["framework_version"] == T.framework_version("agent-base")
    assert R.cell_config_hash("agentbase_aci", "qwen3.6:35b-a3b", "easyocr")[0] != h1
    # photo and rep do not enter the hash
    assert R.make_key("agentbase_aci", "qwen3.8:27b", "easyocr", 0, "p1")["config_hash"] == h1
    assert R.make_key("agentbase_aci", "qwen3.8:27b", "easyocr", 3, "p2")["config_hash"] == h1


def test_montage_max_lines_enters_the_hash_of_rows_without_aci(tmp_path, monkeypatch):
    """Rows without OCR-ACI also read montage.max_lines, so it must change their config_hash."""
    h0, inp0 = R.cell_config_hash("agentbase", "qwen3.8:27b", "easyocr")
    assert inp0["montage_max_lines"] == T.montage_lines()
    cfg = tmp_path / "aci.yaml"
    cfg.write_text(T.ACI_CONFIG.read_text().replace("max_lines: 6", "max_lines: 3"))
    monkeypatch.setattr(T, "ACI_CONFIG", cfg)
    h1, inp1 = R.cell_config_hash("agentbase", "qwen3.8:27b", "easyocr")
    assert inp1["montage_max_lines"] == 3 and inp1["aci_config"] is None and h1 != h0
    assert R._montage_lines() == 3


def test_hashed_engine_settings_equal_the_real_grading_engine():
    from preocragent.environment.engines import make_engine

    _, inp = R.cell_config_hash("agentbase", "qwen3.8:27b", "easyocr")
    assert inp["engine_settings"] == make_engine("easyocr").settings()


def test_sandbox_refuses_relative_paths(tmp_path):
    with pytest.raises(ValueError):
        T.bwrap_argv(T.SandboxSpec("agent-base", False, tmp_path / "task", Path("rel/agent_log"), {}))


def test_aci_submission_must_match_the_plan_the_server_submitted(data_root, tmp_path):
    """QA D2: overwriting submission.json after submit() must not grade an unguarded plan."""
    lines, orig = _originals(data_root)
    ids = [l.line_id for l in lines]
    task = tmp_path / "task"
    task.mkdir()
    (task / "submission.json").write_text(json.dumps({"kind": "plan", "plan": "resize:3,otsu:3", "attempt": 1}))
    hist = {"finished_reason": "submitted", "submitted": {"status": "submitted", "attempt": 1, "plan": "bg_normalize:2"}}
    sub = G.collect_submission(task, True, ids, orig, aci_history=hist)
    assert not sub.submitted and "differs" in sub.error
    no_plan = G.collect_submission(task, True, ids, orig, aci_history={"finished_reason": "submitted", "submitted": {"status": "submitted"}})
    assert not no_plan.submitted and "no submitted plan" in no_plan.error
    (task / "submission.json").write_text(json.dumps({"kind": "plan", "plan": [{"tool": "bg_normalize", "level": 2}],
                                                      "attempt": 1}))
    ok = G.collect_submission(task, True, ids, orig, aci_history=hist)
    assert ok.submitted and ok.describe(ids)["plan"] == "bg_normalize:2"


def test_setup_failures_are_infrastructure_errors(tmp_path, monkeypatch):
    """QA D1: endpoint / environment setup failures end as runner_error -> status error (retried)."""
    from preocragent.runners import agent_base_child as C

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    (tmp_path / "task" / "lines").mkdir(parents=True)
    (tmp_path / "task" / "montage.png").write_bytes(b"x")
    base = {"task_dir": str(tmp_path / "task"), "log_dir": str(tmp_path / "log"), "task_id": "t",
            "instruction": "x", "aci": False, "max_steps": 2, "shell_timeout": 5}
    out = C.run({**base, "llm": {"kind": "openai_compat", "model": "qwen3.8:27b", "temperature": 0.0,
                                 "reasoning_effort": "none", "timeout": 5, "retries": 0}})
    assert out["end"] == "runner_error" and G.decide_status(False, timed_out=False, end=out["end"]) == "error"
    (tmp_path / "task" / "montage.png").unlink()
    out = C.run({**base, "llm": {"kind": "scripted", "responses": {"perception": [], "planning": []}}})
    assert out["end"] == "runner_error" and G.decide_status(False, timed_out=False, end=out["end"]) == "error"
    # an exception raised while the agent runs stays an agent failure (not retried)
    assert G.decide_status(False, timed_out=False, end="agent_exception") == "not_submitted"


# --- OpenHands / smolagents end to end through the sandbox (scripted LLM) -------------------
# The scripted LLM replaces only the HTTP call (`litellm.completion` / `chat.completions.create`),
# so requests are built by the real framework and logged as they would be sent.

SMOL_WRITE_ALL = ("Thought: write all lines.\n<code>\nimport cv2, glob, os\nos.makedirs('out', exist_ok=True)\n"
                  "for p in glob.glob('lines/*'):\n"
                  "    cv2.imwrite('out/' + os.path.basename(p) + '.png', cv2.cvtColor(cv2.imread(p), cv2.COLOR_BGR2GRAY))\n"
                  "print(sorted(os.listdir('out')))\n</code>")
SMOL_TOUCH = "Thought: submit.\n<code>\nimport pathlib\npathlib.Path('out/SUBMIT').touch()\nprint('ok')\n</code>"
SMOL_DONE = "Thought: done.\n<code>\nfinal_answer('done')\n</code>"


def _code(src):
    return f"Thought: step.\n<code>\n{src}\n</code>"


def _oh(name, **args):
    return {"content": "", "tool_calls": [{"name": name, "arguments": args}]}


OH_FINISH = _oh("finish", message="done")


def _run_fw(data_root, tmp_path, condition, responses, override=None):
    from preocragent.runners import openhands as OHR, smolagents as SMR

    framework, _ = T.condition_info(condition)
    mod = OHR if framework == "openhands" else SMR
    cfg = {**T.framework_config(framework), "max_steps": 6, "time_limit_s": 240, **(override or {})}
    llm = {**mod.llm_spec("qwen3.8:27b", cfg), "kind": "scripted", "responses": responses}
    rec = R.run_photo(condition, "qwen3.8:27b", "easyocr", 0, PID_A, "train", tmp_path / "runs",
                      data_root=data_root, ocr=FakeOcr(), llm=llm, config_override=override)
    pdir = T.photo_dir(tmp_path / "runs", condition, "qwen3.8:27b", "easyocr", 0, PID_A)
    calls = [json.loads(l) for l in (pdir / "agent_log/llm_calls.jsonl").read_text().splitlines()] \
        if (pdir / "agent_log/llm_calls.jsonl").exists() else []
    return rec, pdir, calls


def _first_user_text(call):
    for m in call["request"]["messages"]:
        if m.get("role") == "user":
            c = m["content"]
            return c if isinstance(c, str) else " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return ""


def _check_fw_record(rec, status, framework):
    required = {"key", "split", "line_ids", "date", "framework", "framework_version", "model_endpoint",
                "engine_settings", "status", "run_attempts", "submission", "turns", "tokens", "wall_time_s",
                "llm_calls", "ocr_calls", "aci", "error"}
    assert required <= set(rec)
    assert rec["status"] == status, (rec.get("error"), rec.get("agent_end"))
    assert rec["framework"] == framework
    assert rec["framework_version"] == {"openhands": "1.63.1", "smolagents": "1.26.0"}[framework]
    assert set(rec["tokens"]) == {"prompt", "completion", "cached_prompt"}


def _assert_montage_once(calls):
    """Every request carries exactly one image, in the first user message, the same montage each time."""
    assert calls
    for c in calls:
        assert c["n_images"] == 1, c["images"]
        first_user = next(i for i, m in enumerate(c["request"]["messages"]) if m.get("role") == "user")
        assert c["images"][0]["message"] == first_user
    assert len({c["images"][0]["md5"] for c in calls}) == 1


@needs_bwrap
def test_e2e_smolagents_no_aci_submitted_and_montage_once(data_root, tmp_path):
    rec, pdir, calls = _run_fw(data_root, tmp_path, "smolagents", [SMOL_WRITE_ALL, SMOL_TOUCH, SMOL_DONE])
    _check_fw_record(rec, "submitted", "smolagents")
    assert rec["agent_end"] == "submitted" and rec["turns"] == 2 and rec["llm_calls"] == 2
    assert rec["submission"]["n_lines_submitted"] == 3 and rec["aci"] is None
    _assert_montage_once(calls)
    text = _first_user_text(calls[0])
    assert "How to submit: for every line image" in text and "view_photo" not in text
    assert calls[0]["request"]["temperature"] == 0.0 and calls[0]["request"]["reasoning_effort"] == "none"
    assert rec["tokens"]["prompt"] == 20


@needs_bwrap
def test_e2e_smolagents_not_submitted_and_turn_limit(data_root, tmp_path):
    r1, _, _ = _run_fw(data_root, tmp_path / "a", "smolagents", [SMOL_WRITE_ALL, SMOL_DONE])
    _check_fw_record(r1, "not_submitted", "smolagents")
    assert r1["agent_end"] == "agent_done"
    # at max_steps smolagents asks the model once more for a final answer
    r2, _, _ = _run_fw(data_root, tmp_path / "b", "smolagents", [_code("print(1)")] * 2 + ["no answer"],
                       override={"max_steps": 2})
    _check_fw_record(r2, "turn_limit", "smolagents")
    assert r2["turns"] == 2
    r3, _, _ = _run_fw(data_root, tmp_path / "c", "smolagents", [])          # model endpoint fails
    _check_fw_record(r3, "error", "smolagents")
    assert r3["agent_end"] == "llm_error"


@needs_bwrap
def test_e2e_smolagents_aci_submitted_with_real_server(data_root, tmp_path):
    rec, pdir, calls = _run_fw(data_root, tmp_path, "smolagents_aci", [
        _code("print(view_photo())"), _code("print(try_plan('resize:2'))"), _code("print(submit())"), SMOL_DONE])
    _check_fw_record(rec, "submitted", "smolagents")
    assert rec["aci"]["finished_reason"] == "submitted" and rec["aci"]["attempts_used"] == 2
    assert rec["submission"]["kind"] == "plan" and rec["turns"] == 3
    _assert_montage_once(calls)
    text = _first_user_text(calls[0])
    assert "OCR-ACI instructions" in text and "How to submit: call the `submit` tool" in text
    # the full view_photo JSON reaches the next request
    assert 'montage_line_ids' in json.dumps(calls[1]["request"]["messages"])


@needs_bwrap
def test_e2e_openhands_no_aci_submitted_and_montage_once(data_root, tmp_path):
    cmd = WRITE_ALL + " && touch out/SUBMIT"
    rec, pdir, calls = _run_fw(data_root, tmp_path, "openhands", [_oh("terminal", command=cmd), OH_FINISH])
    _check_fw_record(rec, "submitted", "openhands")
    assert rec["agent_end"] == "submitted" and rec["turns"] == 1 and rec["llm_calls"] == 1
    assert rec["submission"]["n_lines_submitted"] == 3 and rec["aci"] is None
    _assert_montage_once(calls)
    text = _first_user_text(calls[0])
    assert "How to submit: for every line image" in text and "view_photo" not in text
    req = calls[0]["request"]
    assert req["temperature"] == 0.0 and req["reasoning_effort"] == "none"
    tools = set(calls[0]["tool_names"])
    assert {"terminal", "file_editor", "finish"} <= tools
    assert not tools & {"view_photo", "try_plan", "get_history", "submit"}
    assert not any("browser" in t for t in tools)


def test_keep_first_user_images_drops_tool_images():
    from preocragent.runners.child_common import TOOL_IMAGE_PLACEHOLDER, keep_first_user_images

    img = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}
    msgs = [{"role": "system", "content": "s"},
            {"role": "user", "content": [{"type": "text", "text": "task"}, img]},
            {"role": "assistant", "content": "x"},
            {"role": "tool", "content": [{"type": "text", "text": "Displaying image"}, img, img]},
            {"role": "user", "content": [img]}]
    out, n = keep_first_user_images(msgs)
    assert n == 3 and out[1] is msgs[1] and msgs[3]["content"][1] is img      # input untouched
    assert out[3]["content"] == [{"type": "text", "text": "Displaying image"},
                                 {"type": "text", "text": TOOL_IMAGE_PLACEHOLDER},
                                 {"type": "text", "text": TOOL_IMAGE_PLACEHOLDER}]
    assert out[4]["content"] == [{"type": "text", "text": TOOL_IMAGE_PLACEHOLDER}]
    assert keep_first_user_images(msgs[:3]) == (msgs[:3], 0)


@needs_bwrap
def test_e2e_openhands_file_editor_image_view_does_not_reach_the_model(data_root, tmp_path):
    """file_editor `view` on a PNG returns ImageContent (vision on for the montage); only the montage is sent."""
    lid = f"{PID_A}.jpg_rec_l0000.jpg"
    rec, pdir, calls = _run_fw(data_root, tmp_path, "openhands", [
        _oh("terminal", command=f"python3 -c \"import cv2; cv2.imwrite('/tmp/v.png', cv2.imread('lines/{lid}'))\""),
        _oh("file_editor", command="view", path="/tmp/v.png"), _oh("terminal", command="ls"), OH_FINISH])
    _check_fw_record(rec, "not_submitted", "openhands")
    _assert_montage_once(calls)
    assert rec["agent"]["tool_images_dropped"] >= 1
    assert sum(c["images_dropped"] for c in calls) == rec["agent"]["tool_images_dropped"]
    later = json.dumps(calls[-1]["request"]["messages"])
    assert "Displaying image content" in later and "image omitted" in later
    # control: without the filter the viewed image reaches the model as a second image
    _, _, raw = _run_fw(data_root, tmp_path / "keep", "openhands", [
        _oh("terminal", command=f"python3 -c \"import cv2; cv2.imwrite('/tmp/v.png', cv2.imread('lines/{lid}'))\""),
        _oh("file_editor", command="view", path="/tmp/v.png"), _oh("terminal", command="ls"), OH_FINISH],
        override={"tool_result_images": "keep"})
    assert max(c["n_images"] for c in raw) == 2


@needs_bwrap
def test_e2e_openhands_not_submitted_and_turn_limit(data_root, tmp_path):
    r1, _, _ = _run_fw(data_root, tmp_path / "a", "openhands", [_oh("terminal", command="ls lines"), OH_FINISH])
    _check_fw_record(r1, "not_submitted", "openhands")
    assert r1["agent_end"] == "agent_done" and r1["turns"] == 2
    r2, _, _ = _run_fw(data_root, tmp_path / "b", "openhands",
                       [_oh("terminal", command=f"echo {i}") for i in range(3)], override={"max_steps": 2})
    _check_fw_record(r2, "turn_limit", "openhands")
    assert r2["turns"] == 2


@needs_bwrap
def test_e2e_openhands_aci_submitted_with_real_server(data_root, tmp_path):
    rec, pdir, calls = _run_fw(data_root, tmp_path, "openhands_aci", [
        _oh("view_photo"), _oh("try_plan", plan="resize:2"), _oh("submit"), OH_FINISH])
    _check_fw_record(rec, "submitted", "openhands")
    assert rec["aci"]["finished_reason"] == "submitted" and rec["aci"]["attempts_used"] == 2
    assert rec["turns"] == 3
    _assert_montage_once(calls)
    assert {"view_photo", "try_plan", "get_history", "submit"} <= set(calls[0]["tool_names"])
    assert "OCR-ACI instructions" in _first_user_text(calls[0])
    assert 'montage_line_ids' in json.dumps(calls[1]["request"]["messages"])


@needs_bwrap
def test_e2e_openhands_malformed_plans_reach_the_server_and_end_by_format_errors(data_root, tmp_path):
    """W1 106 probe: plan types the server rejects must not be stopped by the tool's pydantic type."""
    bad = [{"tool": "resize", "level": 2}, ["resize:2"], 5]
    rec, pdir, calls = _run_fw(data_root, tmp_path, "openhands_aci",
                               [_oh("try_plan", plan=b) for b in bad] + [_oh("submit"), OH_FINISH])
    att = [json.loads(l) for l in (pdir / "attempts.jsonl").read_text().splitlines()]
    assert [(a["status"], a["error"]) for a in att[1:]] == [("rejected", "invalid_plan")] * 3
    assert rec["aci"]["finished_reason"] == "format_errors"
    seen = json.dumps([c["request"]["messages"] for c in calls])
    assert "validation error" not in seen and "Input should be" not in seen


def test_framework_configs_share_limits_and_pins():
    """Pair rows read one file per framework; the three frameworks use the same limits and LLM settings."""
    cfgs = {f: T.framework_config(f) for f in ("agent-base", "openhands", "smolagents")}
    for f, c in cfgs.items():
        assert c["framework"] == f and c["temperature"] == 0 and c["web_browsing"] is False and c["mcp"] is False
        assert c["reasoning_effort"]["local"] == "none" and c["stop_on_submit"] is True
    for k in ("task_version", "instructions_version", "max_steps", "time_limit_s", "llm_timeout_s", "llm_retries"):
        assert len({c[k] for c in cfgs.values()}) == 1, k
    assert cfgs["smolagents"]["executor"]["type"] == "local"
    assert cfgs["openhands"]["capability_overrides"]["local"] == {
        "supports_vision": True, "supports_reasoning_effort": True, "supports_sampling_params": True}
    assert T.framework_version("openhands") == "1.63.1" and T.framework_version("smolagents") == "1.26.0"
    for cond, (fw, aci) in T.CONDITIONS.items():
        h, inputs = R.cell_config_hash(cond, "qwen3.8:27b", "easyocr")
        assert inputs["framework"] == fw and (inputs["aci_config"] is not None) == aci
