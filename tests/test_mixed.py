"""Small reproducible A/B check with a known synthetic Thai-English script."""

import json
import os
import re
import shutil
import subprocess
import time
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import audio, hardware, models
from backend.app import app

INTRO = "สวัสดีค่ะ วันนี้เราจะทดสอบระบบเสียงก่อนเริ่มการประชุม"
TERMS = "Signal quality. System on chip. Microprocessor."
END = "ขอให้ทุกคนเตรียมเอกสารให้พร้อม ขอบคุณค่ะ"


def error_rate(reference, actual):
    """Levenshtein edits divided by reference token count."""
    row = list(range(len(actual) + 1))
    for i, token in enumerate(reference, 1):
        next_row = [i]
        for j, other in enumerate(actual, 1):
            next_row.append(min(row[j] + 1, next_row[-1] + 1, row[j - 1] + (token != other)))
        row = next_row
    return row[-1] / len(reference)


def scores(text):
    def thai(s):
        return re.findall(r"[ก-๙]", s)

    def english(s):
        return re.findall(r"[a-z]+", s.lower())

    return error_rate(thai(INTRO + END), thai(text)), error_rate(english(TERMS), english(text))


def test_error_rates():
    assert scores(INTRO + TERMS + END) == (0, 0)
    assert scores(INTRO + END) == (0, 1)
    assert error_rate("กขค", "กค") == pytest.approx(1 / 3)


@pytest.mark.skipif(
    not shutil.which("pwsh") or not models.installed("small"),
    reason="Requires local small and PowerShell 7",
)
@pytest.mark.parametrize(
    "model,device",
    [
        ("small", "auto"),
        ("turbo", "cuda_low"),
        *([("large-v3", "auto")] if os.getenv("VOICELAB_TEST_LARGE") == "1" else []),
    ],
)
def test_quiet_bilingual_speech(tmp_path, model, device):
    if model in ("turbo", "large-v3") and (
        not models.installed(model)
        or hardware.choose(hardware.detect(), model, device)[0] != "cuda"
    ):
        pytest.skip(f"Requires local {model} and an available INT8 GPU")
    src = tmp_path / "generated.wav"
    dest = tmp_path / "quiet.wav"
    command = """
    $ErrorActionPreference='Stop'
    Add-Type -AssemblyName System.Speech
    $s=New-Object System.Speech.Synthesis.SpeechSynthesizer
    if (($s.GetInstalledVoices().VoiceInfo.Name -notcontains 'Microsoft Pattara') -or
        ($s.GetInstalledVoices().VoiceInfo.Name -notcontains 'Microsoft Zira Desktop')) { exit 42 }
    $s.SetOutputToWaveFile($env:TEST_WAV)
    $s.SelectVoice('Microsoft Pattara')
    $s.Speak($env:INTRO)
    $s.SelectVoice('Microsoft Zira Desktop')
    $s.Speak($env:TERMS)
    $s.SelectVoice('Microsoft Pattara')
    $s.Speak($env:ENDING)
    $s.Dispose()
    """
    proc = subprocess.run(
        ["pwsh", "-NoProfile", "-Command", command],
        env=dict(os.environ, TEST_WAV=str(src), INTRO=INTRO, TERMS=TERMS, ENDING=END),
    )
    if proc.returncode == 42:
        pytest.skip("Offline Thai or English voice is missing")
    proc.check_returncode()
    pcm = tmp_path / "pcm.wav"
    audio.decode(src, pcm)
    with wave.open(str(pcm)) as w:
        y = np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768
    signal = np.pad(y / np.max(np.abs(y)) * 0.016, 18000)
    with wave.open(str(dest), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes((signal * 32768).astype("<i2").tobytes())
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-VoiceLab": "1"}) as api:
        config = dict(
            model=model,
            language="auto" if model == "large-v3" else "mixed",
            enhancement="compare",
            device=device,
        )
        result = api.post(
            "/api/import",
            files={"file": (dest.name, dest.read_bytes())},
            data={"options": json.dumps(config)},
        )
        uri = "/api/jobs/" + str(result.json()["id"])
        limit = time.monotonic() + 180
        while True:
            data = api.get(uri).json()
            if data["job"]["status"] not in ("processing", "queued"):
                break
            assert time.monotonic() < limit
            time.sleep(0.25)
        assert data["job"]["status"] == "completed", data["job"]
        if model == "large-v3":
            job = data["job"]
            print(
                f"Large-v3 · {job['duration']:.2f} s audio · {job['elapsed']:.2f} s elapsed · {job['note']}"
            )
            assert job["options"]["device"] == "auto"
            assert job["device"] == "cuda" and job["compute"].startswith("int8")
        if device == "cuda_low":
            assert data["job"]["device"] == "cuda"
            assert data["job"]["compute"].startswith("int8")
            assert "Low VRAM" in data["job"]["note"]
        assert any(w["kind"] == "weak" and w["changed"] for w in data["windows"])
        parts = data["segments"]
        assert any(s["comparison"]["retry"] for s in parts)
        baseline = " ".join(s["original"] for s in parts)
        retries = " ".join(
            (s["comparison"]["retry"] or {}).get("text", s["original"]) for s in parts
        )
        for name, transcript in [("Original", baseline), ("All retries", retries)]:
            cer, wer = scores(transcript)
            print(f"{name} ({data['job']['device']}) Thai CER {cer:.1%}, English WER {wer:.1%}")
        # Retried text never leaks into an export before review.
        original = api.get(uri + "/export/json?original=true").json()
        assert [r["text"] for r in original["segments"]] == [
            p["original"] for p in parts if p["original"]
        ]
        assert api.get(uri + "/export/json").json() == original
        rid = data["job"]["recording"]
        assert api.delete(f"/api/recordings/{rid}?confirm={rid}").status_code == 200
