import json
import os
import subprocess
import time
import wave

import av
import pytest
from fastapi.testclient import TestClient

from backend import audio, db, hardware, models, queue
from backend.app import app
from backend.export import render, stamp

headers = {"X-VoiceLab": "1"}
client = TestClient(app, base_url="http://127.0.0.1", headers=headers)


def make_m4a(source, target):
    with av.open(str(source)) as src, av.open(str(target), "w", format="mp4") as dst:
        track = dst.add_stream("aac", rate=44100)
        track.layout = "mono"
        for frame in src.decode(audio=0):
            dst.mux(track.encode(frame))
        dst.mux(track.encode(None))
    return target


@pytest.fixture
def clip(tmp_path):
    sample = tmp_path / "voice.wav"
    with wave.open(str(sample), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes(bytes(32000))
    return make_m4a(sample, tmp_path / "บันทึกเสียง.m4a")


def submit(api, clip, **options):
    return api.post(
        "/api/import",
        files={"file": (clip.name, clip.read_bytes())},
        data={"options": json.dumps(dict(model="tiny", **options))},
    )


def test_hardware():
    info = hardware.detect()
    assert info["cores"] > 0 and info["ram"] > 0 and info["cpu_types"]
    assert hardware.choose(info, "small", "cpu")[1] in info["cpu_types"]
    info.update(cuda=True, free=3600, vram=4096, cuda_types=["float32"])
    assert hardware.choose(info, "small", "auto") == ("cuda", "float32")
    assert hardware.choose(info, "large-v3", "cuda")[0] == "cpu"
    assert hardware.choose(info, "turbo", "cuda")[0] == "cpu"
    info.update(cuda_types=["int8_float32"])
    assert hardware.choose(info, "turbo", "cuda") == ("cuda", "int8_float32")


def test_low_vram_selection():
    hw = dict(
        cuda=True,
        vram=4096,
        free=1536,
        cuda_types=["int8_float32", "int8_float16"],
        cpu_types=["int8"],
    )
    assert hardware.choose(hw, "turbo", "cuda_low") == ("cuda", "int8_float16")
    for request in ("cpu", "auto", "cuda"):
        assert hardware.choose(hw, "turbo", request) == ("cpu", "int8")
    assert hardware.choose(hw, "large-v3", "cuda_low")[0] == "cpu"
    hw["free"] = 1100
    assert hardware.choose(hw, "turbo", "cuda_low")[0] == "cpu"
    hw.update(free=1792, cuda_types=["int8_float32"])
    assert hardware.choose(hw, "turbo", "cuda_low") == ("cuda", "int8_float32")
    hw.update(free=4096, cuda_types=["float32"])
    assert hardware.choose(hw, "turbo", "cuda_low")[0] == "cpu"
    hw.update(cuda=False, cuda_types=["int8_float16"])
    assert hardware.choose(hw, "turbo", "cuda_low")[0] == "cpu"


@pytest.mark.parametrize("requested", ["auto", "cuda_low"])
def test_cuda_failure(monkeypatch, requested):
    calls = []

    def fail_cuda(job, device, compute, note):
        calls.append(device)
        if device == "cuda":
            raise RuntimeError("CUDA out of memory")
        assert "CUDA failed" in note

    monkeypatch.setattr(queue, "run_child", fail_cuda)
    monkeypatch.setattr(
        hardware,
        "detect",
        lambda: dict(
            cuda=True,
            free=3800,
            vram=4096,
            cores=4,
            cpu_types=["int8"],
            cuda_types=["int8_float32"],
        ),
    )
    queue.process(dict(options=dict(model="tiny", device=requested)))
    assert calls == ["cuda", "cpu"]


def test_validation(tmp_path, clip):
    assert abs(audio.decode(clip, tmp_path / "pcm.wav")["duration"] - 1) < 0.05
    for name in [
        "bad.exe",
        "bad.mp3",
        "bad.m4a",
        "bad.wav",
        "bad.mov",
        "bad.aac",
        "bad.ogg",
        "bad.mp4",
        "bad.flac",
    ]:
        bad = tmp_path / name
        bad.write_bytes(b"not audio")
        assert submit(client, bad).status_code == 400
    assert (
        client.post("/api/hardware", headers={"origin": "https://example.com"}).status_code == 403
    )


def test_queue_restart_cancel_duplicate(clip, monkeypatch):
    monkeypatch.setattr(models, "installed", lambda name: True)
    response = submit(client, clip)
    assert response.status_code == 200, response.text
    jid = response.json()["id"]
    assert submit(client, clip).status_code == 409
    assert queue.claim()["id"] == jid
    queue.recover()
    assert queue.claim()["id"] == jid
    queue.cancel(jid)
    detail = client.get(f"/api/jobs/{jid}").json()
    assert detail["job"]["status"] == "cancelled"
    rid = detail["job"]["recording"]
    assert client.delete(f"/api/recordings/{rid}?confirm=no").status_code == 400
    assert client.delete(f"/api/recordings/{rid}?confirm={rid}").status_code == 200


def test_subtitles():
    assert stamp(3599.9996) == "01:00:00.000"
    part = dict(text="สวัสดีครับ Hello", start=1.125, end=65.2)
    for fmt, sep in [("srt", ","), ("vtt", ".")]:
        body = render({"name": "เสียง.m4a"}, [part], fmt)
        assert f"00:00:01{sep}125 --> 00:01:05{sep}200" in body
        assert part["text"] in body
        assert body.startswith("WEBVTT\n\n") == (fmt == "vtt")


@pytest.mark.skipif(not models.installed("tiny"), reason="Install tiny for real speech smoke test")
def test_local_speech(tmp_path):
    sample = tmp_path / "speech.wav"
    env = dict(os.environ, SPEECH_FILE=str(sample))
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
        env=env,
        check=True,
    )
    clip = make_m4a(sample, tmp_path / "ทดสอบ voice memo.m4a")
    with TestClient(app, base_url="http://127.0.0.1", headers=headers) as api:
        jid = submit(api, clip, language="en", words=True, device="cpu").json()["id"]
        uri = f"/api/jobs/{jid}"
        deadline = time.time() + 120
        while time.time() < deadline:
            result = api.get(uri).json()
            if result["job"]["status"] not in ("queued", "processing"):
                break
            time.sleep(0.2)
        assert result["job"]["status"] == "completed", result
        parts = result["segments"]
        assert "meeting" in " ".join(s["text"] for s in parts).lower()
        assert parts[0]["words"]
        last = 0
        for s in parts:
            assert last <= s["start"] < s["end"] <= result["job"]["duration"]
            last = s["end"]
        assert api.get(uri + "/audio", headers={"Range": "bytes=0-99"}).status_code == 206
        body = {"version": 0, "changes": {"0": "สวัสดีครับ VoiceLab"}}
        assert api.put(uri, json=body).status_code == 200
        assert api.put(uri, json=body).status_code == 409
        db.engine.dispose()
        assert api.get(uri).json()["segments"][0]["original"] == parts[0]["text"]
        for fmt in ("json", "txt", "md", "srt", "vtt", "csv"):
            res = api.get(uri + "/export/" + fmt + "?timestamps=false")
            assert "สวัสดีครับ VoiceLab" in res.content.decode()
            if fmt == "json":
                assert "start" not in res.json()["segments"][0]
        second = api.post(uri + "/retry").json()["id"]
        for _ in range(50):
            if api.get(f"/api/jobs/{second}").json()["job"]["status"] == "processing":
                break
            time.sleep(0.02)
        assert api.post(f"/api/jobs/{second}/cancel").status_code == 200
        assert api.get(f"/api/jobs/{second}").json()["job"]["status"] == "cancelled"
