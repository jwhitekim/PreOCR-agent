"""Train applicability check of the minimal AgenticIR re-implementation.

    CUDA_VISIBLE_DEVICES=1 .venv/bin/python -m preocragent.baselines.agenticir.smoke \
        --out trajectories/W4/agenticir_smoke --model qwen3.8:27b

Train split, 1 photo, seed 0 only. The VLM/LLM are local stand-ins, not the
paper's models. Output per input mode goes through the common runner
(run_baseline.run_method) so it is scored by the same OCR engine.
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
    p.add_argument("--skip-tool-check", action="store_true")
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    lines, photos = load_photos("data/b-mod", "train", 1, 0)  # fixed: train, 1 photo, seed 0
    pid, group, images = photos[0]
    record = {"split": "train", "max_photos": 1, "seed": 0, "photo_id": pid,
              "line_ids": [l.line_id for l in group], "model": a.model, "stand_in": True}
    if not a.skip_tool_check:
        record["tool_check"] = tool_check(images, out)
        (out / "tool_check.json").write_text(json.dumps(record["tool_check"], indent=1), "utf-8")
    engine = make_engine(a.engine)
    for mode in a.modes.split(","):
        vlm, llm = OllamaVlm(a.model), OllamaLlm(a.model)
        agent = AgenticIR(vlm, llm, input_mode=mode)
        mdir = out / f"{mode}_{a.engine}"
        t0 = time.time()
        try:
            metrics = run_method("agenticir", agent, engine, a.engine, lines, photos, mdir)
            record[mode] = {"ok": True, "cer": metrics["all"]["cer"], "seconds": round(time.time() - t0, 1),
                            "vlm_calls": len(vlm.log), "llm_calls": len(llm.log)}
            restored = agent.process  # noqa: F841 (images already scored; traces kept below)
        except Exception as e:
            record[mode] = {"ok": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()}
        mdir.mkdir(parents=True, exist_ok=True)
        (mdir / "trace.json").write_text(json.dumps(agent.traces, indent=1, default=str), "utf-8")
        (mdir / "model_calls.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in vlm.log + llm.log), "utf-8")
        print(mode, record[mode])
    (out / "run.json").write_text(json.dumps(record, indent=1, default=str), "utf-8")


if __name__ == "__main__":
    main()
