import json
import os
import subprocess
import time
import wave
from io import BytesIO

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import audio, db, models
from backend.app import app
from backend.signal_tools import FRAME, RATE, analyze, denoise, enhanced_path


@pytest.fixture(scope="module")
def voice(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("reference")
    sample = tmp / "test.wav"
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            "Add-Type -AssemblyName System.Speech; "
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.SetOutputToWaveFile($env:SPEECH_FILE); "
            "$s.Speak('Good morning everyone. Welcome to the meeting. Today we will talk about music and technology.'); $s.Dispose()",
        ],
        env=dict(os.environ, SPEECH_FILE=str(sample)),
        check=True,
    )
    pcm = tmp / "reference.wav"
    audio.decode(sample, pcm)
    with wave.open(str(pcm)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype("float32")
    return np.pad(0.85 * x / np.max(np.abs(x)), (17000, 17000))


def as_wave(x):
    file = BytesIO()
    with wave.open(file, "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        out.writeframes(np.rint(x * 32768).clip(-32768, 32767).astype("<i2").tobytes())
    return file.getvalue()


def test_speech_detection_and_gain(voice):
    x = voice * 0.02
    before = x.copy()
    windows, y = analyze(x, offset=12)
    assert windows[0]["start"] == 12
    assert windows[-1]["end"] == pytest.approx(12 + len(x) / RATE)
    assert all(s["end"] == t["start"] for s, t in zip(windows, windows[1:]))
    assert any(w["kind"] == "weak" and 0 < w["gain"] <= 18 for w in windows)
    assert y.shape == x.shape and np.isfinite(y).all()
    assert np.max(np.abs(y)) < 1 and np.linalg.norm(y) > 2 * np.linalg.norm(x)
    assert np.array_equal(before, x)
    for w in windows:
        if not w["changed"]:
            a, b = (round((w[k] - 12) * RATE) for k in ("start", "end"))
            assert np.array_equal(x[a:b], y[a:b])
    measured, copy = analyze(x, enhance=False)
    assert any(w["kind"] == "weak" for w in measured)
    assert not any(w["changed"] for w in measured)
    assert np.array_equal(copy, x)


def test_clear_and_clipped(voice):
    windows, y = analyze(voice)
    assert any(w["kind"] == "clear" for w in windows)
    for w in windows:
        if w["kind"] == "clear":
            a, b = (round(w[k] * RATE) for k in ("start", "end"))
            assert np.array_equal(voice[a:b], y[a:b])
    x = voice.copy()
    x[:10] = 1
    windows, y = analyze(x)
    assert windows[0]["kind"] == "clipped"
    assert not windows[0]["changed"]


def test_noise_and_silence(voice):
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 0.009, len(voice)).astype("float32")
    for x in (np.zeros(1703, dtype="float32"), noise):
        windows, y = analyze(x)
        assert all(r["kind"] == "pause" for r in windows)
        assert np.array_equal(x, y)
    x = voice * 0.15 + noise
    windows, y = analyze(x)
    assert any(
        r["kind"] in {"noisy", "weak_noisy"} and r["snr"] < 14 and r["changed"] for r in windows
    )
    # Compare the residual against the actual clean waveform, at fixed gain.
    clean = voice[: FRAME * 200] * 0.15
    mixed = clean + noise[: len(clean)]
    cleaned = denoise(mixed, noise[: FRAME * 30].reshape(-1, FRAME))
    assert np.mean((cleaned - clean) ** 2) < np.mean((mixed - clean) ** 2)


def wait_for(api, jid):
    end = time.monotonic() + 120
    while time.monotonic() < end:
        detail = api.get(f"/api/jobs/{jid}").json()
        if detail["job"]["status"] not in ("queued", "processing"):
            assert detail["job"]["status"] == "completed", detail["job"]
            return detail
        time.sleep(0.2)
    pytest.fail("Timed out waiting for Whisper")


@pytest.mark.skipif(not models.installed("tiny"), reason="Install tiny for local speech checks")
def test_compare_pipeline(voice):
    with TestClient(app, base_url="http://127.0.0.1", headers={"X-VoiceLab": "1"}) as api:
        opt = dict(model="tiny", device="cpu", language="en", enhancement="compare")
        wav = as_wave(voice * 0.02)
        r = api.post(
            "/api/import", files={"file": ("quiet.wav", wav)}, data={"options": json.dumps(opt)}
        )
        assert r.status_code == 200, r.text
        jid = r.json()["id"]
        uri = f"/api/jobs/{jid}"
        result = wait_for(api, jid)
        assert any(r["changed"] for r in result["windows"])
        dry = api.get(uri + "/audio").content
        wet = api.get(uri + "/audio?enhanced=true").content
        assert dry == wav and len(wet) == len(dry) and dry != wet
        assert (
            api.get(uri + "/audio?enhanced=true", headers={"Range": "bytes=0-99"}).status_code
            == 206
        )
        candidates = [s for s in result["segments"] if s["comparison"]["retry"]]
        assert any(s["comparison"]["retry"]["text"] for s in candidates)
        assert all(s["original"] == s["text"] for s in candidates)
        assert all(
            s["end"] <= t["start"] for s, t in zip(result["segments"], result["segments"][1:])
        )
        assert (
            api.put(uri, json={"version": 0, "changes": {"0": "ทดสอบ Original"}}).status_code == 200
        )
        assert "ทดสอบ Original" not in api.get(uri + "/export/txt?original=true").text
        db.engine.dispose()
        assert (
            api.get(uri).json()["segments"][0]["comparison"] == result["segments"][0]["comparison"]
        )
        assert not enhanced_path(jid, True).exists()
        opt.update(enhancement="analyze")
        another = api.post(uri + "/retry", json=opt).json()["id"]
        report = wait_for(api, another)
        assert report["windows"] and not any(w["changed"] for w in report["windows"])
        assert all(s["comparison"]["retry"] is None for s in report["segments"])
        assert api.get(f"/api/jobs/{another}/audio?enhanced=true").status_code == 404
        assert api.get(uri).json()["segments"][0]["text"] == "ทดสอบ Original"
        rid = result["job"]["recording"]
        assert api.delete(f"/api/recordings/{rid}?confirm={rid}").status_code == 200
        assert not enhanced_path(jid).exists()
        with db.engine.connect() as c:
            assert db.signal_windows(c, jid) == []
