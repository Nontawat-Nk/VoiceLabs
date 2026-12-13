import os
import platform
import subprocess
from dataclasses import dataclass

import psutil

from .models import MEMORY


def cpu_name():
    if os.name == "nt":
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        ) as key:
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    return platform.processor() or platform.machine()


def detect():
    import ctranslate2 as ct

    ram = psutil.virtual_memory()
    info = dict(
        cpu=cpu_name(),
        cores=psutil.cpu_count(False) or 1,
        threads=psutil.cpu_count(),
        ram=ram.total >> 20,
        available=ram.available >> 20,
        gpu=None,
        vram=0,
        free=0,
        cpu_types=sorted(ct.get_supported_compute_types("cpu")),
        cuda_types=[],
        cuda=False,
        version=ct.__version__,
        reason="",
    )
    try:
        args = [
            "nvidia-smi",
            "--id=0",
            "--query-gpu=name,memory.total,memory.free,driver_version",
            "--format=csv,noheader,nounits",
        ]
        out = subprocess.check_output(
            args,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        gpu, total, free, driver = map(str.strip, out.strip().split(","))
        info.update(gpu=gpu, vram=int(total), free=int(free), driver=driver)
        if ct.get_cuda_device_count():
            info["cuda_types"] = sorted(ct.get_supported_compute_types("cuda", 0))
            info["cuda"] = bool(info["cuda_types"])
        if not info["cuda"]:
            info["reason"] = "CTranslate2 could not initialize CUDA."
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        info["reason"] = str(exc) if info["gpu"] else "No NVIDIA device reported by nvidia-smi."
    model = next(
        (
            m
            for m in ("medium", "small", "base")
            if info["cuda"] and info["free"] >= MEMORY[m] + 256
        ),
        None,
    )
    info["recommended"] = model or ("small" if info["available"] > 3000 else "tiny")
    info["device"], info["compute"] = choose(info, info["recommended"], "auto")
    return info


# MiB of free VRAM, including headroom. Calibrated on a GTX 1650 Ti
# with one 17-second VAD window at a time. See tests/README.md.
LARGE_V3_STANDARD = 2560
LARGE_V3_HEAVY = 2688


@dataclass(frozen=True)
class Selection:
    device: str
    compute: str
    minimum: int = 0
    low_vram: bool = False
    note: str | None = None


def plan(hw, model, requested, *, vad=True, beam=5, words=False):
    cpu = "int8" if "int8" in hw["cpu_types"] else "float32"
    if requested == "cpu":
        return Selection("cpu", cpu)
    if not hw["cuda"]:
        reason = hw.get("reason") or "CUDA is unavailable."
        return Selection("cpu", cpu, note=f"Using CPU. {reason}")

    free = hw["free"]
    normal = MEMORY[model] + 256
    supported = hw["cuda_types"]
    low = requested == "cuda_low"
    compact = model == "large-v3" and vad and "int8_float16" in supported and (low or free < normal)
    if compact:
        low = True
        order = ["int8_float16"]
    elif low:
        order = ["int8_float16", "int8_float32", "int8"]
    else:
        order = ["int8_float32", "float32"] if hw["vram"] <= 5120 else []
        order += ["int8_float16", "float16", "int8_float32", "int8", "float32"]

    candidates = []
    for kind in order:
        if kind not in supported:
            continue
        minimum = normal
        if compact:
            minimum = LARGE_V3_HEAVY if words or beam > 5 else LARGE_V3_STANDARD
        elif model == "turbo" and low:
            minimum = 1536 if kind == "int8_float16" else 1792
        elif model == "turbo" and not kind.startswith("int8"):
            minimum = 4800
        candidates.append(minimum)
        if free >= minimum:
            note = None
            if low:
                note = (
                    f"Low VRAM mode · {kind} · one window at a time. "
                    f"{free} MiB free at start, {minimum} MiB required."
                )
            return Selection("cuda", kind, minimum, low, note)

    if not candidates:
        reason = "No supported INT8 mode." if low else "No compatible CUDA compute type."
        return Selection("cpu", cpu, note=f"Using CPU. {reason}")
    minimum = min(candidates)
    note = (
        f"Using CPU for {model}. {free} MiB of {hw['vram']} MiB VRAM free at start, "
        f"{minimum} MiB required."
    )
    if model == "large-v3" and not compact:
        note += (
            " Enable VAD for Low VRAM mode."
            if "int8_float16" in supported
            else " Low VRAM mode requires INT8/FP16 support."
        )
    return Selection("cpu", cpu, minimum, note=note)


def choose(hw, model, requested, **settings):
    choice = plan(hw, model, requested, **settings)
    return choice.device, choice.compute
