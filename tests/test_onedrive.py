import io
import wave
from email.message import Message
from urllib.error import HTTPError

import av
from fastapi.testclient import TestClient

from backend import AUDIO, db, models, remote_media
from backend.app import app

LINK = "https://1drv.ms/v/s!test"
TARGET = "https://example-my.sharepoint.com/:v:/g/rec?e=token%2Babc"
HEADERS = {"X-VoiceLab": "1"}


class RecordingResponse(io.BytesIO):
    status = 200

    def __init__(self, content, media_type, length):
        super().__init__(content)
        self.headers = Message()
        self.headers["Content-Type"] = media_type
        self.headers["Content-Length"] = str(length)
        self.headers["Content-Disposition"] = (
            "attachment; filename*=UTF-8''%E0%B8%97%E0%B8%94%E0%B8%AA%E0%B8%AD%E0%B8%9A.mp4"
        )


def fake_download(monkeypatch, response, redirect=TARGET):
    urls = []

    class FakeOpener:
        def open(self, request, timeout):
            urls.append(request.full_url)
            if request.full_url == LINK:
                headers = Message()
                headers["Location"] = redirect
                raise HTTPError(LINK, 302, "Found", headers, io.BytesIO())
            return response

    monkeypatch.setattr(remote_media, "new_session", FakeOpener)
    return urls


def test_raw_utf8_filename():
    name = "2026-12-07 ไลฟ์ย้อนหลังประจำวันจันทร์.mp4"
    headers = Message()
    headers["Content-Disposition"] = f'attachment; filename="{name.encode().decode("latin-1")}"'
    assert remote_media.safe_filename(headers.get_filename()) == name
    assert remote_media.safe_filename(name) == name
    assert remote_media.safe_filename("Déjà vu.mp4") == "Déjà vu.mp4"


def test_onedrive_to_queue(tmp_path, monkeypatch):
    src = tmp_path / "test.mp4"
    with av.open(str(src), "w") as output:
        track = output.add_stream("aac", rate=16000)
        track.layout = "mono"
        frame = av.AudioFrame(format="s16", layout="mono", samples=16000)
        frame.sample_rate = 16000
        frame.planes[0].update(bytes(frame.planes[0].buffer_size))
        output.mux(track.encode(frame))
        output.mux(track.encode(None))
    mp4 = src.read_bytes()
    urls = fake_download(monkeypatch, RecordingResponse(mp4, "video/mp4", len(mp4)))
    monkeypatch.setattr(models, "installed", lambda _: True)
    options = {"model": "tiny", "device": "cuda_low", "enhancement": "compare", "language": "th"}
    body = {"url": LINK, "options": options}
    api = TestClient(app, base_url="http://127.0.0.1", headers=HEADERS)
    queued = api.post("/api/import/onedrive", json=body)
    assert queued.status_code == 200, queued.text
    job_id = queued.json()["id"]
    job_url = f"/api/jobs/{job_id}"
    job = api.get(job_url).json()["job"]
    recording = job["recording"]
    assert job["status"] == "queued"
    assert {key: job["options"][key] for key in options} == options
    assert job["name"] == "ทดสอบ.mp4"
    assert LINK not in api.get(job_url).text
    assert urls == [LINK, TARGET + "&download=1"]
    assert (AUDIO / f"{recording}.source.mp4").read_bytes() == mp4
    with wave.open(str(AUDIO / f"{recording}.wav")) as decoded:
        assert decoded.getframerate() == 16000 and decoded.getnframes() >= 16000

    fake_download(monkeypatch, RecordingResponse(mp4, "application/octet-stream", len(mp4)))
    # Simulate a recording stored before the filename fix.
    with db.engine.begin() as c:
        db.sql(c, "UPDATE recordings SET name=:name WHERE id=:rid",
               name="ทดสอบ.mp4".encode().decode("latin-1"), rid=recording)
    assert api.get(job_url).json()["job"]["name"] == "ทดสอบ.mp4"
    duplicate = api.post("/api/import/onedrive", json=body)
    assert duplicate.status_code == 409
    assert "Already imported as ทดสอบ.mp4." in duplicate.json()["detail"]
    assert api.post(job_url + "/cancel").is_success
    assert api.delete(f"/api/recordings/{recording}?confirm={recording}").is_success


def test_onedrive_rejects_html_incomplete_download_and_external_redirect(monkeypatch):
    monkeypatch.setattr(models, "installed", lambda _: True)
    api = TestClient(app, base_url="http://127.0.0.1", headers=HEADERS)
    body = {"url": LINK, "options": {}}
    before = set(AUDIO.iterdir())
    for media_type in ("text/html", "video/mp4"):
        fake_download(monkeypatch, RecordingResponse(b"abc", media_type, 10))
        result = api.post("/api/import/onedrive", json=body)
        assert result.status_code == 400
        assert LINK not in result.text
        assert set(AUDIO.iterdir()) == before

    urls = fake_download(monkeypatch, None, "https://example.sharepoint.com.evil.test/get")
    assert api.post("/api/import/onedrive", json=body).status_code == 400
    assert urls == [LINK]
    for host in ("http://1drv.ms", "https://1drv.ms@localhost", "https://1drv.ms:444"):
        assert api.post("/api/import/onedrive", json={**body, "url": host}).status_code == 400
    assert urls == [LINK]
