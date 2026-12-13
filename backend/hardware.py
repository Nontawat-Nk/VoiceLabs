import os
import platform
import subprocess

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


def choose(hw, model, requested):
    if requested == "cuda_low" and hw["cuda"]:
        # Single-window Turbo on a 4 GiB GTX 1650 Ti peaked near 1150 MiB
        # with INT8/FP16. Keep headroom and retain other models' normal gates.
        for kind in ("int8_float16", "int8_float32", "int8"):
            minimum = MEMORY[model] + 256
            if model == "turbo":
                minimum = 1536 if kind == "int8_float16" else 1792
            if kind in hw["cuda_types"] and hw["free"] >= minimum:
                return "cuda", kind
    elif requested != "cpu" and hw["cuda"] and hw["free"] >= MEMORY[model] + 256:
        order = ["int8_float32", "float32"] if hw["vram"] <= 5120 else []
        order += ["int8_float16", "float16", "int8_float32", "int8", "float32"]
        for kind in order:
            if model == "turbo" and not kind.startswith("int8") and hw["free"] < 4800:
                continue
            if kind in hw["cuda_types"]:
                return "cuda", kind
    return "cpu", "int8" if "int8" in hw["cpu_types"] else "float32"
