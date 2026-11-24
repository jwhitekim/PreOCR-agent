"""Single-degradation restoration toolbox (paper Tab. 9, p20; A.4, p18).

Only tools whose public code and weights are available locally are wired in.
Model code comes from the tools' own repositories (SwinIR Apache-2.0, Restormer
MIT) cloned under .tools/, never from AgenticIR. Weights are the official
release files in .tools/agenticir_weights/.

All tools take and return BGR uint8 arrays.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = ROOT / ".tools"
WEIGHTS_DIR = TOOLS_DIR / "agenticir_weights"
SWINIR_DIR = TOOLS_DIR / "SwinIR"
RESTORMER_DIR = TOOLS_DIR / "Restormer"

# degradation (as asked to the VLM, paper B.1 wording) -> task (paper B.1)
DEGRADATIONS = ("noise", "motion blur", "defocus blur", "rain", "haze", "dark", "jpeg compression artifact")
LOW_RES = "low resolution"
TASK_OF = {
    LOW_RES: "super-resolution", "noise": "denoising", "motion blur": "motion deblurring",
    "defocus blur": "defocus deblurring", "rain": "deraining", "haze": "dehazing", "dark": "brightening",
    "jpeg compression artifact": "jpeg compression artifact removal",
}
DEGRADATION_OF = {t: d for d, t in TASK_OF.items()}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    task: str
    kind: str  # swinir | restormer | brighten
    weights: str | None = None
    options: tuple = ()
    paper_entry: str = ""


# Order inside a task follows Tab. 9 (tool trial order is not in the paper,
# implementation choice). Tools of Tab. 9 not listed here are not available yet.
TOOLBOX: tuple[ToolSpec, ...] = (
    ToolSpec("swinir_sr_gan", "super-resolution", "swinir", "003_realSR_BSRGAN_DFO_s64w8_SwinIR-M_x4_GAN.pth",
             (("task", "real_sr"),), "SwinIR trained under GAN paradigm"),
    ToolSpec("swinir_sr_psnr", "super-resolution", "swinir", "003_realSR_BSRGAN_DFO_s64w8_SwinIR-M_x4_PSNR.pth",
             (("task", "real_sr"),), "SwinIR trained for optimizing PSNR"),
    ToolSpec("swinir_dn15", "denoising", "swinir", "005_colorDN_DFWB_s128w8_SwinIR-M_noise15.pth",
             (("task", "color_dn"),), "SwinIR trained on noise level 15"),
    ToolSpec("swinir_dn50", "denoising", "swinir", "005_colorDN_DFWB_s128w8_SwinIR-M_noise50.pth",
             (("task", "color_dn"),), "SwinIR trained on noise level 50"),
    ToolSpec("restormer_dn", "denoising", "restormer", "real_denoising.pth",
             (("LayerNorm_type", "BiasFree"),), "Restormer"),
    ToolSpec("swinir_jpeg40", "jpeg compression artifact removal", "swinir",
             "006_colorCAR_DFWB_s126w7_SwinIR-M_jpeg40.pth", (("task", "color_jpeg_car"),),
             "SwinIR trained on quality factor 40"),
    ToolSpec("restormer_motion", "motion deblurring", "restormer", "motion_deblurring.pth",
             (("LayerNorm_type", "WithBias"),), "Restormer"),
    ToolSpec("restormer_defocus", "defocus deblurring", "restormer", "single_image_defocus_deblurring.pth",
             (("LayerNorm_type", "WithBias"),), "Restormer"),
    ToolSpec("restormer_derain", "deraining", "restormer", "deraining.pth",
             (("LayerNorm_type", "WithBias"),), "Restormer"),
    ToolSpec("bright_shift", "brightening", "brighten", None, (("mode", "shift"),), "Constant shift (+40)"),
    ToolSpec("bright_gamma", "brightening", "brighten", None, (("mode", "gamma"),), "Gamma correction (2/3)"),
    ToolSpec("bright_clahe", "brightening", "brighten", None, (("mode", "clahe"),), "CLAHE"),
)

# Tab. 9 tools not wired in (no local code/weights yet).
MISSING = {
    "super-resolution": ["DiffBIR", "X-Restormer", "HAT"],
    "denoising": ["MAXIM", "MPRNet", "X-Restormer"],
    "jpeg compression artifact removal": ["FBCNN q90", "FBCNN q5", "FBCNN blind"],
    "motion deblurring": ["MAXIM", "MPRNet", "X-Restormer"],
    "defocus deblurring": ["DRBNet", "IFAN"],
    "deraining": ["MAXIM", "MPRNet", "X-Restormer"],
    "dehazing": ["MAXIM", "X-Restormer", "RIDCP", "DehazeFormer"],
}


def tools_for(task: str) -> list[ToolSpec]:
    return [t for t in TOOLBOX if t.task == task]


# --- brightening (Tab. 9 footnote: on the V channel of HSV) ---------------

def brighten(img: np.ndarray, mode: str) -> np.ndarray:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    v = hsv[..., 2]
    if mode == "shift":
        v = np.clip(v.astype(np.int16) + 40, 0, 255).astype(np.uint8)
    elif mode == "gamma":
        v = np.clip(255.0 * (v / 255.0) ** (2 / 3), 0, 255).astype(np.uint8)
    elif mode == "clahe":
        # clipLimit / tile size: not in paper, implementation choice (OpenCV defaults)
        v = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(v)
    else:
        raise ValueError(mode)
    hsv[..., 2] = v
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


# --- deep tools ------------------------------------------------------------

def _device():
    import torch

    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _swinir(task: str):
    if str(SWINIR_DIR) not in sys.path:
        sys.path.insert(0, str(SWINIR_DIR))
    from models.network_swinir import SwinIR  # type: ignore  # SwinIR repo, Apache-2.0

    common = dict(in_chans=3, img_range=1.0, depths=[6] * 6, embed_dim=180, num_heads=[6] * 6, mlp_ratio=2,
                  resi_connection="1conv")
    # hyper-parameters as in the SwinIR repository's model definitions
    if task == "real_sr":
        return SwinIR(upscale=4, img_size=64, window_size=8, upsampler="nearest+conv", **common), 8, 4
    if task == "color_dn":
        return SwinIR(upscale=1, img_size=128, window_size=8, upsampler="", **common), 8, 1
    if task == "color_jpeg_car":
        common["img_range"] = 255.0
        return SwinIR(upscale=1, img_size=126, window_size=7, upsampler="", **common), 7, 1
    raise ValueError(task)


def _restormer(layer_norm: str):
    path = RESTORMER_DIR / "basicsr/models/archs"
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
    from restormer_arch import Restormer  # type: ignore  # Restormer repo, MIT

    return Restormer(inp_channels=3, out_channels=3, dim=48, num_blocks=[4, 6, 6, 8], num_refinement_blocks=4,
                     heads=[1, 2, 4, 8], ffn_expansion_factor=2.66, bias=False, LayerNorm_type=layer_norm,
                     dual_pixel_task=False), 8, 1


@lru_cache(maxsize=None)
def _load(spec: ToolSpec):
    import torch

    opts = dict(spec.options)
    model, mult, scale = _swinir(opts["task"]) if spec.kind == "swinir" else _restormer(opts["LayerNorm_type"])
    state = torch.load(WEIGHTS_DIR / spec.weights, map_location="cpu", weights_only=True)
    for key in ("params_ema", "params"):
        if isinstance(state, dict) and key in state:
            state = state[key]
            break
    model.load_state_dict(state, strict=True)
    return model.eval().to(_device()), mult, scale


def _run_net(spec: ToolSpec, img: np.ndarray) -> np.ndarray:
    import torch

    model, mult, scale = _load(spec)
    h, w = img.shape[:2]
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    ph, pw = (-h) % mult, (-w) % mult
    rgb = np.pad(rgb, ((0, ph), (0, pw), (0, 0)), mode="reflect" if min(h, w) > max(ph, pw) else "edge")
    x = torch.from_numpy(rgb.transpose(2, 0, 1)).unsqueeze(0).to(_device())
    with torch.no_grad():
        y = model(x).clamp(0, 1)[0, :, : h * scale, : w * scale].permute(1, 2, 0).cpu().numpy()
    return cv2.cvtColor((y * 255.0).round().astype(np.uint8), cv2.COLOR_RGB2BGR)


def run_tool(spec: ToolSpec, img: np.ndarray) -> np.ndarray:
    img = img if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if spec.kind == "brighten":
        return brighten(img, dict(spec.options)["mode"])
    return _run_net(spec, img)


def provenance() -> dict:
    def head(path: Path):
        try:
            return subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True,
                                  check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None

    sums = {}
    sums_file = WEIGHTS_DIR / "SHA256SUMS"
    if sums_file.exists():
        for row in sums_file.read_text().splitlines():
            digest, name = row.split(maxsplit=1)
            sums[name.strip()] = digest
    return {
        "tool_code": {"SwinIR": {"repo": "github.com/JingyunLiang/SwinIR", "license": "Apache-2.0",
                                 "commit": head(SWINIR_DIR)},
                      "Restormer": {"repo": "github.com/swz30/Restormer", "license": "MIT",
                                    "commit": head(RESTORMER_DIR)}},
        "tools": [{"name": t.name, "task": t.task, "paper_entry": t.paper_entry,
                   "weights": t.weights, "sha256": sums.get(t.weights) if t.weights else None} for t in TOOLBOX],
        "missing_tools": MISSING,
    }


def sha1(img: np.ndarray) -> str:
    return hashlib.sha1(np.ascontiguousarray(img).tobytes()).hexdigest()[:12]


ToolFn = Callable[[ToolSpec, np.ndarray], np.ndarray]
