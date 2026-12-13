"""Device selection tests without reserving VRAM or loading a model."""

import pytest

from backend import hardware, queue


@pytest.fixture
def gpu():
    return dict(
        cuda=True,
        gpu="NVIDIA GeForce GTX 1650 Ti",
        vram=4096,
        free=2775,
        cores=6,
        cuda_types=["int8_float32", "int8_float16", "float32"],
        cpu_types=["int8"],
    )


@pytest.mark.parametrize("requested", ["auto", "cuda", "cuda_low"])
@pytest.mark.parametrize(
    "beam,words,minimum", [(5, False, 2560), (6, False, 2688), (1, True, 2688), (10, True, 2688)]
)
def test_free_vram_boundary(gpu, requested, beam, words, minimum):
    gpu["free"] = minimum
    plan = hardware.plan(gpu, "large-v3", requested, beam=beam, words=words)
    assert plan.device == "cuda" and plan.compute == "int8_float16" and plan.low_vram
    assert plan.minimum == minimum
    gpu["free"] -= 1
    plan = hardware.plan(gpu, "large-v3", requested, beam=beam, words=words)
    assert plan.device == "cpu"
    assert str(minimum - 1) in plan.note and str(minimum) in plan.note


def test_only_use_measured_profile_with_vad_and_int8_fp16(gpu):
    assert hardware.choose(gpu, "large-v3", "cpu") == ("cpu", "int8")
    assert "Enable VAD" in hardware.plan(gpu, "large-v3", "auto", vad=False).note
    assert hardware.choose(gpu, "large-v3", "cuda_low", vad=False)[0] == "cpu"
    gpu["cuda_types"] = ["int8_float32", "float32"]
    assert hardware.choose(gpu, "large-v3", "auto")[0] == "cpu"
    assert "INT8/FP16" in hardware.plan(gpu, "large-v3", "cuda_low").note
    gpu.update(cuda=False, reason="CUDA unavailable")
    assert "CUDA unavailable" in hardware.plan(gpu, "large-v3", "auto").note


def test_high_memory_card_keeps_normal_auto(gpu):
    gpu.update(vram=12288, free=10000)
    normal = hardware.plan(gpu, "large-v3", "auto")
    assert normal.device == "cuda" and not normal.low_vram
    assert hardware.plan(gpu, "large-v3", "cuda_low").low_vram


def test_queue_rechecks_memory_and_preserves_requested_options(gpu, monkeypatch):
    attempts = []

    def child(job, device, compute, note):
        attempts.append((device, compute, job["options"].copy(), note))
        if device == "cuda":
            raise RuntimeError("CUDA out of memory")

    monkeypatch.setattr(queue, "run_child", child)
    monkeypatch.setattr(hardware, "detect", lambda: gpu.copy())
    options = dict(
        model="large-v3", device="auto", vad=True, beam=10, words=True, enhancement="compare"
    )
    job = dict(options=options.copy())
    gpu["free"] = 2600
    queue.process(job)
    gpu["free"] = 3000
    queue.process(job)
    assert [c[0] for c in attempts] == ["cpu", "cuda", "cpu"]
    assert "2688" in attempts[0][3]
    assert attempts[1][1] == "int8_float16"
    assert attempts[1][2] == dict(options, threads=6, device="cuda_low")
    assert "Low VRAM" in attempts[1][3]
    assert "CUDA failed" in attempts[2][3] and "3000" in attempts[2][3]
    assert attempts[2][2] == dict(options, threads=6)
    assert job["options"] == options
