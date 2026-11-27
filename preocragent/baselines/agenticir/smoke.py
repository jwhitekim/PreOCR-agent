"""Train applicability check of the minimal AgenticIR re-implementation.

    CUDA_VISIBLE_DEVICES=1 .venv/bin/python -m preocragent.baselines.agenticir.smoke \
        --out trajectories/W4/agenticir_check --model qwen3.8:27b --max-photos 3 --modes stack

Train split, seed 0, 1-3 photos only. The VLM/LLM are local stand-ins, not
the paper's models. Output per input mode goes through the common runner
(run_baseline.run_method, resumable per photo) so it is scored by the same OCR
engine and each photo keeps its trace and model calls.
"""

from __future__ import annotations

import argparse
import json
import time
import traceback
from pathlib import Path

import cv2

from ...environment.engines import make_engine
from ...run.run_baseline import load_photos, run_method
from . import tools as T
from .models import OllamaLlm, OllamaVlm
from .workflow import AgenticIR, stack


def tool_check(images, out: Path) -> list[dict]:
    """Run every wired tool on one line and on the stacked page; record shape/time/errors."""
    page, _ = stack([im if im.ndim == 3 else cv2.cvtColor(im, cv2.COLOR_GRAY2BGR) for im in images])
    rows = []
    for name, img in (("line0", images[0]), ("page", page)):
        for spec in T.TOOLBOX:
            t0 = time.time()
            try:
                res = T.run_tool(spec, img)
                rows.append({"input": name, "tool": spec.name, "task": spec.task, "in_shape": list(img.shape),
                             "out_shape": list(res.shape), "seconds": round(time.time() - t0, 2), "ok": True})
                cv2.imwrite(str(out / f"tool_{name}_{spec.name}.png"), res)
            except Exception as e:  # record the failure point, keep checking other tools
                rows.append({"input": name, "tool": spec.name, "task": spec.task, "in_shape": list(img.shape),
                             "ok": False, "error": f"{type(e).__name__}: {e}",
                             "trace": traceback.format_exc(limit=3)})
    return rows


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="trajectories/W4/agenticir_smoke")
    p.add_argument("--model", default="qwen3.8:27b")
    p.add_argument("--modes", default="stack,line")
    p.add_argument("--engine", default="easyocr")
    p.add_argument("--max-photos", type=int, default=1, help="train photos (seed 0); at most 3 for the check")
    p.add_argument("--only-photo", help="restrict to one of the selected train photos")
    p.add_argument("--skip-tool-check", action="store_true")
    p.add_argument("--response-format", default="json_schema", choices=["json", "json_schema"])
    a = p.parse_args()
    if not 1 <= a.max_photos <= 3:
        raise SystemExit("the applicability check uses 1-3 train photos")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    lines, photos = load_photos("data/b-mod", "train", a.max_photos, 0)  # train split, seed 0 only
    if a.only_photo:
        photos = [ph for ph in photos if ph[0] == a.only_photo]
        keep = {l.line_id for ph in photos for l in ph[1]}
        lines = [l for l in lines if l.line_id in keep]
    record = {"split": "train", "max_photos": a.max_photos, "seed": 0, "photo_ids": [ph[0] for ph in photos],
              "n_lines": len(lines), "model": a.model, "stand_in": True}
    if not a.skip_tool_check:
        record["tool_check"] = tool_check(photos[0][2], out)
        (out / "tool_check.json").write_text(json.dumps(record["tool_check"], indent=1), "utf-8")
    engine = make_engine(a.engine)
    for mode in a.modes.split(","):
        vlm, llm = OllamaVlm(a.model), OllamaLlm(a.model, response_format=a.response_format)
        agent = AgenticIR(vlm, llm, input_mode=mode)
        mdir = out / f"{mode}_{a.engine}"
        t0 = time.time()
        try:
            m = run_method("agenticir", agent, engine, a.engine, lines, photos, mdir, resume=True)
            record[mode] = {"ok": not m["meta"]["failed_photos"], "cer": m["all"]["cer"],
                            "seconds": round(time.time() - t0, 1), "failed_photos": m["meta"]["failed_photos"],
                            "photo_seconds_total": m["meta"]["photo_seconds_total"],
                            "vlm_calls": len(vlm.log), "llm_calls": len(llm.log)}
        except Exception as e:  # noqa: BLE001
            record[mode] = {"ok": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()}
        print(mode, {k: v for k, v in record[mode].items() if k != "trace"})
    (out / "run.json").write_text(json.dumps(record, indent=1, default=str), "utf-8")


if __name__ == "__main__":
    main()
