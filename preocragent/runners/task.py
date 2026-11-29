"""Task directory preparation and sandboxed execution (design 9: 실행 구조, 격리 실행).

The task directory lives outside the repository
(`/tmp/preocr_tasks/<run_id>/<photo_id>/task/`) and holds only the photo's
line images (`lines/<line_id>`) and the montage (`montage.png`). Ground truth,
transcription lists, other photos, calibration outputs and trajectories are
never copied in (contract C4). The framework process runs under `bwrap` with
only the paths of the 9절 table bound, so isolation is enforced by file access,
not by prompt wording.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from ..environment import bmod

REPO = Path(__file__).resolve().parents[2]
TASK_ROOT = Path("/tmp/preocr_tasks")
ANACONDA = Path("/home/prml/anaconda3")
AGENT_BASE_SRC = Path("/home/prml/workspace/agent-base")
EASYOCR_DIR = Path.home() / ".EasyOCR"
GPU_DEVICE = "1"  # design 9 실행 환경: EasyOCR on GPU 1

LOCAL_BASE_URL = "http://127.0.0.1:11434/v1"
# Models served by the local ollama (design 7절 로컬 주 모델 후보). Everything else is a gateway model.
LOCAL_MODELS = frozenset({"qwen3.8:27b", "qwen3.6:35b-a3b", "qwen3.8-27b-noparse"})  # noparse: qwen3.8:27b with ollama PARSER none (2026-11-30)

# condition -> (framework, with OCR-ACI)
CONDITIONS: dict[str, tuple[str, bool]] = {
    "agentbase": ("agent-base", False),
    "agentbase_aci": ("agent-base", True),
    "openhands": ("openhands", False),
    "openhands_aci": ("openhands", True),
    "smolagents": ("smolagents", False),
    "smolagents_aci": ("smolagents", True),
}
FRAMEWORK_ENVS = {
    "agent-base": REPO / ".venv",
    "openhands": REPO / ".tools/venvs/oh",
    "smolagents": REPO / ".tools/venvs/smol",
}
FRAMEWORK_CONFIG = {
    "agent-base": REPO / "config/runners/agent_base.yaml",
    "openhands": REPO / "config/runners/openhands.yaml",
    "smolagents": REPO / "config/runners/smolagents.yaml",
}
ACI_CONFIG = REPO / "config/aci/default.yaml"


# --- names and paths -------------------------------------------------------

def condition_info(condition: str) -> tuple[str, bool]:
    try:
        return CONDITIONS[condition]
    except KeyError:
        raise ValueError(f"unknown condition {condition!r}; expected one of {sorted(CONDITIONS)}") from None


def model_slug(model: str) -> str:
    return re.sub(r"[/:]", "-", model)


def photo_dir(out_root: str | Path, condition: str, model: str, engine: str, rep: int, photo_id: str) -> Path:
    """`<out_root>/<condition>/<model_slug>/<engine>/r<rep>/<photo_id>/` (design 9 실행 구분과 재개)."""
    return Path(out_root) / condition / model_slug(model) / engine / f"r{rep}" / photo_id


def model_endpoint(model: str) -> str:
    return "local" if model in LOCAL_MODELS else "gateway"


def llm_env(model: str, environ: dict | None = None) -> dict[str, str]:
    """Environment variables handed into the sandbox for the model endpoint."""
    if model_endpoint(model) == "local":
        return {"OPENAI_BASE_URL": LOCAL_BASE_URL}
    environ = os.environ if environ is None else environ
    missing = [k for k in ("OPENAI_BASE_URL", "OPENAI_API_KEY") if not environ.get(k)]
    if missing:
        raise RuntimeError(f"gateway model {model!r} needs {', '.join(missing)}")
    return {"OPENAI_BASE_URL": environ["OPENAI_BASE_URL"], "OPENAI_API_KEY": environ["OPENAI_API_KEY"]}


# --- configuration ---------------------------------------------------------

def load_yaml(path: Path) -> dict:
    return yaml.safe_load(Path(path).read_text("utf-8")) or {}


def framework_config(framework: str) -> dict:
    return load_yaml(FRAMEWORK_CONFIG[framework])


_SECTION = re.compile(r"^<!--\s*([\w:]+)\s*-->\s*$", re.M)


def _sections(text: str) -> dict[str, str]:
    parts = _SECTION.split(text)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def task_prompt_path(version: int) -> Path:
    return REPO / f"config/runners/task_v{version}.md"


def instructions_path(version: int) -> Path:
    return REPO / f"config/aci/instructions_v{version}.md"


def task_text(version: int, aci: bool, **fmt) -> str:
    """Common task text + the submission paragraph of the row (design 9 제출과 종료 상태).

    Pair rows share the `common` section verbatim; only `submit:aci` /
    `submit:no_aci` differs.
    """
    sec = _sections(task_prompt_path(version).read_text("utf-8"))
    body = sec["common"] + "\n\n" + sec["submit:aci" if aci else "submit:no_aci"]
    return body.format(**fmt)


def instructions_text(version: int) -> str:
    """OCR-ACI instructions, given to + OCR-ACI rows only."""
    sec = _sections(instructions_path(version).read_text("utf-8"))
    return sec["instructions"]


def _md5(path: Path) -> str:
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


@lru_cache(maxsize=None)
def framework_version(framework: str) -> str:
    """agent-base commit SHA, or the openhands-sdk / smolagents package version."""
    if framework == "agent-base":
        sha = subprocess.run(["git", "-C", str(AGENT_BASE_SRC), "rev-parse", "--short=7", "HEAD"],
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(AGENT_BASE_SRC), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, check=True).stdout.strip()
        return sha + ("-dirty" if dirty else "")
    dist = {"openhands": "openhands-sdk", "smolagents": "smolagents"}[framework]
    py = FRAMEWORK_ENVS[framework] / "bin/python"
    out = subprocess.run([str(py), "-c", f"import importlib.metadata as m; print(m.version({dist!r}))"],
                         capture_output=True, text=True, check=True, env={"PATH": "/usr/bin:/bin"})
    return out.stdout.strip()


def montage_lines() -> int:
    """`montage.max_lines` of the ACI config: every row's start-message montage uses it."""
    if ACI_CONFIG.exists():
        return int((load_yaml(ACI_CONFIG).get("montage") or {}).get("max_lines", 6))
    return 6


def config_inputs(*, condition: str, model: str, engine_settings: dict, task_version: int,
                  instructions_version: int | None, signals_path: Path, temperature: float) -> dict:
    """The inputs of design 9 「실행 구분과 재개」 config_hash, one key each.

    Rows without OCR-ACI keep `instructions_version` and `aci_config` as null
    (the key set is the same for every condition). `montage_max_lines` enters every
    row: rows without OCR-ACI also get the montage, so it changes their input too.
    """
    framework, aci = condition_info(condition)
    return {
        "task_version": task_version,
        "instructions_version": instructions_version if aci else None,
        "framework": framework,
        "framework_version": framework_version(framework),
        "framework_config": FRAMEWORK_CONFIG[framework].read_text("utf-8"),
        "aci_config": ACI_CONFIG.read_text("utf-8") if aci else None,
        "montage_max_lines": montage_lines(),
        "signals_md5": _md5(signals_path),
        "engine_settings": engine_settings,
        "model": model,
        "temperature": temperature,
    }


def hash_inputs(inputs: dict) -> str:
    """sha256[:12] of the sorted JSON of the inputs."""
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def config_hash(**kw) -> str:
    return hash_inputs(config_inputs(**kw))


# --- task directory --------------------------------------------------------

@lru_cache(maxsize=4)
def _split_lines(data_root: str, split: str) -> tuple[bmod.Line, ...]:
    return tuple(bmod.load_split(data_root, split))


def photo_lines(data_root: str | Path, split: str, photo_id: str) -> list[bmod.Line]:
    """All target lines of one photo, sorted by line ID (design 9 줄 ID와 몽타주)."""
    lines = sorted((l for l in _split_lines(str(data_root), split) if l.photo_id == photo_id),
                   key=lambda l: l.line_id)
    if not lines:
        raise ValueError(f"photo {photo_id!r} not in {split!r}")
    return lines


@dataclass
class TaskDir:
    root: Path          # /tmp/preocr_tasks/<run_id>/<photo_id>
    task: Path          # root/task (bound read-write in the sandbox)
    line_ids: list[str]
    montage_line_ids: list[str] = field(default_factory=list)

    @property
    def lines(self) -> Path:
        return self.task / "lines"

    @property
    def montage(self) -> Path:
        return self.task / "montage.png"


def make_montage(images, max_lines: int):
    """W1 montage (`preocragent.aci.montage.make_montage`), resolved at call time."""
    from ..aci.montage import make_montage as _mk

    return _mk(images, max_lines)


def prepare_task(lines: list[bmod.Line], data_root: str | Path, run_id: str, *,
                 montage_lines: int = 6, task_root: Path = TASK_ROOT, montage_fn=None) -> TaskDir:
    """Copy only this photo's line images and build the montage (design 9 실행 구조 1)."""
    import cv2

    photo_ids = {l.photo_id for l in lines}
    if len(photo_ids) != 1:
        raise ValueError(f"a task holds exactly one photo, got {sorted(photo_ids)}")
    pid = photo_ids.pop()
    root = Path(task_root) / run_id / pid
    if root.exists():
        shutil.rmtree(root)
    task = root / "task"
    (task / "lines").mkdir(parents=True)
    lines = sorted(lines, key=lambda l: l.line_id)
    images = []
    for l in lines:
        src = bmod.image_path(data_root, l)
        shutil.copyfile(src, task / "lines" / l.line_id)
        images.append(cv2.imread(str(src)))
    png, idx = (montage_fn or make_montage)(images, montage_lines)
    (task / "montage.png").write_bytes(png)
    # HOME is task/ in the sandbox; EasyOCR looks for its models under ~/.EasyOCR,
    # which is bound read-only at its original path (design 9 격리 실행).
    os.symlink(EASYOCR_DIR, task / ".EasyOCR")
    return TaskDir(root, task, [l.line_id for l in lines], [lines[i].line_id for i in idx])


def task_listing(task: Path) -> list[str]:
    return sorted(str(p.relative_to(task)) for p in task.rglob("*") if p.is_file() or p.is_symlink())


# --- sandbox ---------------------------------------------------------------

def _ro_etc() -> list[str]:
    """Certificates, DNS and the dynamic loader cache (needed to load CUDA libraries)."""
    args: list[str] = []
    for p in ("/etc/ssl", "/etc/ca-certificates", "/etc/resolv.conf", "/etc/hosts", "/etc/nsswitch.conf",
              "/etc/ld.so.cache", "/run/systemd/resolve"):
        if os.path.exists(p):
            args += ["--ro-bind", p, p]
    return args


def _system() -> list[str]:
    args = ["--ro-bind", "/usr", "/usr"]
    for p in ("/lib", "/lib32", "/lib64", "/libx32", "/bin", "/sbin"):
        if os.path.islink(p):
            args += ["--symlink", os.readlink(p), p]
        elif os.path.isdir(p):
            args += ["--ro-bind", p, p]
    return args


def _nvidia() -> list[str]:
    args: list[str] = []
    for p in sorted(Path("/dev").glob("nvidia*")):
        args += ["--dev-bind", str(p), str(p)]
    return args


@dataclass
class SandboxSpec:
    framework: str
    aci: bool
    task: Path
    agent_log: Path
    env: dict[str, str]  # extra variables (OPENAI_*, PREOCR_ACI_URL)


def sandbox_env(spec: SandboxSpec) -> dict[str, str]:
    allowed = {"OPENAI_BASE_URL", "OPENAI_API_KEY", "PREOCR_ACI_URL"}
    bad = set(spec.env) - allowed
    if bad:
        raise ValueError(f"environment variables not allowed in the sandbox: {sorted(bad)}")
    if spec.aci != ("PREOCR_ACI_URL" in spec.env):
        raise ValueError("PREOCR_ACI_URL must be set for + OCR-ACI rows only")
    envdir = FRAMEWORK_ENVS[spec.framework]
    return {"PATH": f"{envdir}/bin:/usr/bin:/bin", "HOME": str(spec.task),
            "CUDA_VISIBLE_DEVICES": GPU_DEVICE, **spec.env}


def bwrap_argv(spec: SandboxSpec) -> list[str]:
    """bwrap prefix with exactly the binds of design 9 「격리 실행」."""
    for p in (spec.task, spec.agent_log):
        if not Path(p).is_absolute():  # a relative bind would land under task/ inside the sandbox
            raise ValueError(f"sandbox paths must be absolute: {p}")
    envdir = FRAMEWORK_ENVS[spec.framework]
    argv = ["bwrap", "--die-with-parent", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--new-session",
            "--clearenv"]
    for k, v in sandbox_env(spec).items():
        argv += ["--setenv", k, v]
    argv += _system() + _ro_etc() + ["--proc", "/proc", "--dev", "/dev"] + _nvidia()
    argv += ["--tmpfs", "/tmp"]
    argv += ["--ro-bind", str(ANACONDA), str(ANACONDA), "--ro-bind", str(envdir), str(envdir)]
    if spec.framework == "agent-base":
        argv += ["--ro-bind", str(AGENT_BASE_SRC), str(AGENT_BASE_SRC)]
    if spec.aci:
        pkg = REPO / "preocragent"
        argv += ["--ro-bind", str(pkg / "__init__.py"), str(pkg / "__init__.py"),
                 "--ro-bind", str(pkg / "aci"), str(pkg / "aci")]
    if EASYOCR_DIR.exists():
        argv += ["--ro-bind", str(EASYOCR_DIR), str(EASYOCR_DIR)]
    argv += ["--bind", str(spec.task), str(spec.task), "--bind", str(spec.agent_log), str(spec.agent_log),
             "--chdir", str(spec.task)]
    return argv


@dataclass
class ProcResult:
    returncode: int | None
    timed_out: bool
    seconds: float
    stdout: str
    stderr: str


def run_sandboxed(spec: SandboxSpec, cmd: list[str], timeout: float) -> ProcResult:
    """Run `cmd` under bwrap; kill the whole process group at the time limit."""
    spec.agent_log.mkdir(parents=True, exist_ok=True)
    argv = bwrap_argv(spec) + cmd
    t0 = time.time()
    out_path, err_path = spec.agent_log / "stdout.txt", spec.agent_log / "stderr.txt"
    with open(out_path, "wb") as fo, open(err_path, "wb") as fe:
        proc = subprocess.Popen(argv, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, start_new_session=True,
                                env={"PATH": "/usr/bin:/bin"})
        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
    tail = lambda p: p.read_text("utf-8", "replace")[-4000:]  # noqa: E731
    return ProcResult(None if timed_out else proc.returncode, timed_out, time.time() - t0,
                      tail(out_path), tail(err_path))


# --- OCR-ACI server ---------------------------------------------------------

class AciServer:
    """`.venv` ACI server for one task (design 9 실행 구조 2). Outside the sandbox."""

    def __init__(self, task: Path, photo_dir: Path, engine: str, signals: Path, config: Path,
                 python: Path = REPO / ".venv/bin/python", start_timeout: float = 300.0):
        self.port_file = Path(photo_dir) / "aci_port"
        self.port_file.unlink(missing_ok=True)
        self.log = Path(photo_dir) / "aci_server.log"
        self.photo_dir = Path(photo_dir)
        env = {**os.environ, "CUDA_VISIBLE_DEVICES": GPU_DEVICE}
        self._fh = open(self.log, "wb")
        self.proc = subprocess.Popen(
            [str(python), "-m", "preocragent.aci.server", "--task-dir", str(task), "--engine", engine,
             "--signals", str(signals), "--config", str(config), "--port-file", str(self.port_file)],
            cwd=REPO, env=env, stdout=self._fh, stderr=subprocess.STDOUT, start_new_session=True)
        t0 = time.time()
        while not (self.port_file.exists() and self.port_file.read_text().strip()):
            if self.proc.poll() is not None:
                raise RuntimeError(f"ACI server exited ({self.proc.returncode}); see {self.log}")
            if time.time() - t0 > start_timeout:
                self.stop()
                raise RuntimeError(f"ACI server did not write {self.port_file} in {start_timeout}s")
            time.sleep(0.2)
        self.url = f"http://127.0.0.1:{int(self.port_file.read_text().strip())}"

    def post(self, path: str, body: dict | None = None, timeout: float = 600.0) -> dict:
        import urllib.error
        import urllib.request

        req = urllib.request.Request(self.url + path, data=json.dumps(body or {}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read() or b"{}")

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait()
        self._fh.close()
