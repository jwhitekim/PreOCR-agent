"""Submission collection, shared-OCR grading and run records (design 9 제출과 종료 상태, 실행 기록).

Everything here runs outside the sandbox. Only preprocessing results are
accepted: a plan (`task/submission.json`, + OCR-ACI rows) applied to the
ORIGINAL line images from the dataset, or per-line PNGs (`task/out/<line_id>.png`
after `task/out/SUBMIT`, rows without OCR-ACI). No text written by the agent is
ever read as a prediction (contract C2·C3). Missing submissions and missing
lines are scored as empty predictions (C6) by leaving them out of
`lines.jsonl`; the aggregator scores absent lines as deletions.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..environment import bmod
from ..run.metrics import score_line
from ..tools import filters

# Transcription-bypass check (design 9). Thresholds are train-pilot candidates.
SUSPECT_MAX_ASPECT_DIFF = 0.05
# |NCC| (not NCC): polarity-inverted binarisation (light text on dark) is normal preprocessing and gives
# NCC -0.69..-0.75. Train calibration 2026-11-27 (trajectories/W2/phase3/suspect_calibration.json,
# 228 submitted train lines of rows without OCR-ACI): NCC < 0.2 flagged 71 lines (65 inverted), |NCC| < 0.2
# flags 6. Drawn-text images aligned with the line give NCC 0.15..0.54, so this check alone does not
# separate them from heavy honest processing; it flags blank / noise / misplaced content for review.
SUSPECT_MIN_ABS_NCC = 0.2

STATUSES = ("submitted", "not_submitted", "turn_limit", "time_limit", "error")


@dataclass
class Submission:
    kind: str | None                     # "plan" | "images" | None (not submitted)
    plan: list[filters.Step] | None = None
    images: dict[str, np.ndarray] = field(default_factory=dict)   # line_id -> submitted image
    missing: list[str] = field(default_factory=list)              # line IDs not usable
    suspect: dict[str, dict] = field(default_factory=dict)        # line_id -> {aspect_diff, ncc}
    checks: dict[str, dict] = field(default_factory=dict)         # line_id -> {aspect_diff, ncc} for all images
    error: str | None = None             # why a present file was not accepted

    @property
    def submitted(self) -> bool:
        return self.kind is not None

    def n_lines_submitted(self, line_ids: list[str]) -> int:
        if self.kind == "plan":
            return len(line_ids)
        return len(self.images)

    def describe(self, line_ids: list[str]) -> dict | None:
        if not self.submitted:
            return None
        d: dict = {"kind": self.kind, "n_lines_submitted": self.n_lines_submitted(line_ids)}
        if self.kind == "plan":
            d["plan"] = filters.format_plan(self.plan) if self.plan else "none"
        else:
            d["plan"] = None
            d["missing_line_ids"] = self.missing
            d["suspect_line_ids"] = sorted(self.suspect)
            d["n_suspect"] = len(self.suspect)
            d["checks"] = self.checks
        return d


def submit_marker(task: Path, aci: bool) -> Path:
    return task / "submission.json" if aci else task / "out" / "SUBMIT"


def similarity(original: np.ndarray, submitted: np.ndarray) -> dict:
    """Aspect-ratio difference and NCC against the same-size grayscale original."""
    oh, ow = original.shape[:2]
    sh, sw = submitted.shape[:2]
    aspect_diff = abs((sw / sh) / (ow / oh) - 1.0)
    o = filters.to_gray(original).astype(np.float64)
    s = cv2.resize(filters.to_gray(submitted), (ow, oh), interpolation=cv2.INTER_AREA).astype(np.float64)
    o, s = o - o.mean(), s - s.mean()
    denom = float(np.sqrt((o * o).sum() * (s * s).sum()))
    ncc = float((o * s).sum() / denom) if denom > 0 else 0.0
    return {"aspect_diff": round(aspect_diff, 4), "ncc": round(ncc, 4)}


def is_suspect(check: dict) -> bool:
    return check["aspect_diff"] > SUSPECT_MAX_ASPECT_DIFF or abs(check["ncc"]) < SUSPECT_MIN_ABS_NCC


def collect_submission(task: Path, aci: bool, line_ids: list[str], originals: dict[str, np.ndarray],
                       aci_history: dict | None = None) -> Submission:
    """Read the submission of one task directory (design 9 제출과 종료 상태)."""
    task = Path(task)
    if aci:
        path = task / "submission.json"
        if not path.exists():
            return Submission(None)
        try:
            doc = json.loads(path.read_text("utf-8"))
            if doc.get("kind") != "plan":
                raise ValueError(f"kind must be 'plan', got {doc.get('kind')!r}")
            plan = filters.validate_plan(filters.parse_plan(doc.get("plan") or []))
        except Exception as e:  # forged or corrupt file: not a submission
            return Submission(None, error=f"invalid submission.json: {e}")
        if aci_history is not None:
            # task/ is writable; only the plan the ACI server recorded at submit() counts.
            # aci_history is the server's /run_record; `submitted` is set even when submit() came
            # after an automatic finish, whose finished_reason stays budget / no_improvement / ...
            if not aci_history.get("submitted"):
                return Submission(None, error="submission.json present but the ACI server has no submit() record")
            server_plan = aci_history["submitted"].get("plan")
            if server_plan is None:
                return Submission(None, error="the ACI server record has no submitted plan")
            try:
                # the server's plan key for the empty (unprocessed) plan is "none"
                server_plan = [] if server_plan in ("none", "") else filters.validate_plan(
                    filters.parse_plan(server_plan))
            except Exception as e:
                return Submission(None, error=f"invalid plan in the ACI server record: {e}")
            if filters.format_plan(server_plan) != filters.format_plan(plan):
                return Submission(None, error=f"submission.json plan {filters.format_plan(plan)!r} differs from the "
                                              f"plan the ACI server submitted {filters.format_plan(server_plan)!r}")
            plan = server_plan
        return Submission("plan", plan=plan)

    out = task / "out"
    if not (out / "SUBMIT").exists():
        return Submission(None)
    sub = Submission("images")
    for lid in line_ids:
        p = out / f"{lid}.png"
        img = cv2.imread(str(p)) if p.is_file() else None
        if img is None or img.size == 0:
            sub.missing.append(lid)
            continue
        sub.images[lid] = img
        chk = similarity(originals[lid], img)
        sub.checks[lid] = chk
        if is_suspect(chk):
            sub.suspect[lid] = chk
    return sub


def load_originals(data_root: str | Path, lines: list[bmod.Line]) -> dict[str, np.ndarray]:
    """Original line images from the dataset (not from the writable task directory)."""
    out = {}
    for l in lines:
        img = cv2.imread(str(bmod.image_path(data_root, l)))
        if img is not None:
            out[l.line_id] = img
    return out


def grade(sub: Submission, lines: list[bmod.Line], originals: dict[str, np.ndarray], ocr) -> list[dict]:
    """OCR the submitted preprocessing results with the shared engine; one row per graded line.

    Lines without a usable submission are omitted (scored as empty by the aggregator).
    """
    rows = []
    if not sub.submitted:
        return rows
    for l in lines:
        if sub.kind == "plan":
            if l.line_id not in originals:
                continue
            img = filters.apply_plan(originals[l.line_id], sub.plan)[0] if sub.plan else originals[l.line_id]
        else:
            img = sub.images.get(l.line_id)
            if img is None:
                continue
        r = ocr(img)
        s = score_line(r.text, l.text or "")
        row = {"line_id": l.line_id, "photo_id": l.photo_id, "difficulty": l.difficulty, "gt": l.text,
               "pred": r.text, "confidences": r.confidences, "char_errors": s.char_errors, "n_chars": s.n_chars,
               "word_errors": s.word_errors, "n_words": s.n_words}
        if sub.kind == "images":
            row["suspect"] = l.line_id in sub.suspect
        rows.append(row)
    return rows


def write_lines(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def decide_status(submitted: bool, *, timed_out: bool, end: str | None) -> str:
    """Map the run outcome to design 9 `status`.

    A submission that exists when the run stops counts (it was made before the
    limit, because the process is killed at the limit). Without one: time
    limit, turn limit, infrastructure error, or the agent stopped by itself.
    """
    if submitted:
        return "submitted"
    if timed_out:
        return "time_limit"
    if end == "max_steps":
        return "turn_limit"
    if end in (None, "llm_error", "runner_error"):
        return "error"
    return "not_submitted"   # agent_done, agent_exception (malformed model output), submitted-but-invalid


def completion_summary(records: list[dict], n_photos: int) -> dict:
    """Submission completion rate over the common photo list (denominator = n_photos)."""
    by_status = {s: 0 for s in STATUSES}
    suspect_photos = 0
    for r in records:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        sub = r.get("submission") or {}
        suspect_photos += int(bool(sub.get("n_suspect")))
    return {"n_photos": n_photos, "n_records": len(records), "by_status": by_status,
            "completion_rate": by_status["submitted"] / n_photos if n_photos else 0.0,
            "n_photos_with_suspect": suspect_photos}
