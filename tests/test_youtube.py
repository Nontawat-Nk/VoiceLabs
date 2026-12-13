import io
import wave

import av
import numpy as np
import pytest
from fastapi.testclient import TestClient
from yt_dlp import YoutubeDL
from yt_dlp.extractor.youtube import YoutubeIE
from yt_dlp.networking import Response

from backend import AUDIO, models, remote_media, youtube
from backend.app import app

ID = "demo_1234-X"
LINK = f"https://youtu.be/{ID}?si=private-token"
ENDPOINT = "/api/import/youtube"
OPTIONS = {"model": "tiny", "language": "th", "device": "cuda_low", "enhancement": "compare"}
BODY = {"url": LINK, "options": OPTIONS, "permitted": True}
api = TestClient(app, base_url="http://127.0.0.1", headers={"X-VoiceLab": "1"})


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(models, "installed", lambda _: True)
    monkeypatch.setattr(YoutubeDL, "urlopen", lambda *_: pytest.fail("Unexpected network request"))


def test_single_video_links():
    for link in (
        LINK,
        f"https://www.youtube.com/watch?v={ID}&list=example",
        f"https://m.youtube.com/shorts/{ID}",
        f"https://youtube.com/live/{ID}",
    ):
        assert youtube.video_id(link) == ID
    for link in (
        "https://www.youtube.com/playlist?list=example",
        f"https://www.youtube.com.example.net/watch?v={ID}",
        f"https://youtube.com@localhost/watch?v={ID}",
        f"http://youtu.be/{ID}",
        "https://youtu.be/invalid",
    ):
        assert api.post(ENDPOINT + "/preview", json={"url": link}).status_code == 400
    assert api.post(ENDPOINT, json={**BODY, "permitted": False}).status_code == 400
    with youtube.importing():
        assert api.post(ENDPOINT, json=BODY).status_code == 400
    assert youtube.progress() is None


def mock_video(monkeypatch, ext="m4a", **extra):
    def extract(self, url):
        assert url == f"https://www.youtube.com/watch?v={ID}"
        return {
            "id": ID,
            "title": "เสียงทดสอบ",
            "channel": "Test",
            "duration": 2,
            "availability": "public",
            "formats": [
                dict(
                    url="https://example.googlevideo.com/video",
                    format_id="18",
                    ext="mp4",
                    vcodec="avc1",
                    acodec="mp4a",
                ),
                dict(
                    url="https://example.googlevideo.com/audio?sig=secret",
                    format_id="140",
                    ext=ext,
                    vcodec="none",
                    abr=128,
                    acodec="opus" if ext == "webm" else "mp4a",
                ),
            ],
            **extra,
        }

    monkeypatch.setattr(YoutubeIE, "_real_extract", extract)


@pytest.mark.parametrize("ext", ["m4a", "webm"])
def test_preview_and_import_audio(monkeypatch, tmp_path, ext):
    path = tmp_path / f"speech.{ext}"
    with av.open(str(path), "w", format="webm" if ext == "webm" else "mp4") as output:
        stream = output.add_stream("libopus" if ext == "webm" else "aac", rate=48000)
        stream.layout = "mono"
        samples = np.sin(440 * np.arange(96000) * np.pi / 24000)
        frame = av.AudioFrame.from_ndarray(
            (samples * 16384).astype("int16")[None, :], format="s16", layout="mono"
        )
        frame.sample_rate = 48000
        output.mux(stream.encode(frame))
        output.mux(stream.encode(None))
    payload = path.read_bytes()
    mock_video(monkeypatch, ext)
    preview = api.post(ENDPOINT + "/preview", json={"url": LINK})
    assert preview.status_code == 200, preview.text
    assert preview.json()["title"] == "เสียงทดสอบ"
    assert preview.json()["format"] == ext
    assert "secret" not in preview.text and "private-token" not in preview.text
    assert youtube.progress() is None
    updates = []

    class AudioStream(io.BytesIO):
        def read(self, *args):
            updates.append(youtube.progress())
            return super().read(*args)

    def open_audio(self, request):
        assert request.url.startswith("https://example.googlevideo.com/audio?")
        return Response(AudioStream(payload), request.url, {"Content-Length": str(len(payload))})

    monkeypatch.setattr(YoutubeDL, "urlopen", open_audio)
    before = set(AUDIO.iterdir())
    result = api.post(ENDPOINT, json=BODY)
    assert result.status_code == 200, result.text
    assert any(
        0 < item["received"] < len(payload) and item["total"] == len(payload) for item in updates
    )
    assert youtube.progress() is None
    job_url = f"/api/jobs/{result.json()['id']}"
    job = api.get(job_url).json()["job"]
    assert job["status"] == "queued" and job["name"] == f"เสียงทดสอบ.{ext}"
    assert {key: job["options"][key] for key in OPTIONS} == OPTIONS
    rid = job["recording"]
    assert (AUDIO / f"{rid}.source.{ext}").read_bytes() == payload
    with wave.open(str(AUDIO / f"{rid}.wav")) as wav:
        assert wav.getframerate() == 16000 and wav.getnchannels() == 1
    assert api.post(ENDPOINT, json=BODY).status_code == 409
    assert youtube.progress() is None
    assert api.post(job_url + "/cancel").is_success
    assert api.delete(f"/api/recordings/{rid}?confirm={rid}").is_success
    assert set(AUDIO.iterdir()) == before


@pytest.mark.parametrize(
    "fields",
    [
        {"availability": "private"},
        {"availability": "subscriber_only"},
        {"live_status": "is_live"},
        {"live_status": "is_upcoming"},
        {"duration": 36001},
        {"formats": []},
        {
            "formats": [
                dict(
                    url="https://example.googlevideo.com/video",
                    ext="mp4",
                    format_id="18",
                    vcodec="avc1",
                    acodec="mp4a",
                )
            ]
        },
    ],
)
def test_reject_unsupported_video(monkeypatch, fields):
    mock_video(monkeypatch, **fields)
    result = api.post(ENDPOINT, json=BODY)
    assert result.status_code == 400
    assert "private-token" not in result.text and "secret" not in result.text
    assert youtube.progress() is None


def test_interrupted_download_cleanup(monkeypatch):
    mock_video(monkeypatch)
    before = set(AUDIO.iterdir())

    def interrupt(self, filename, info):
        with open(filename + ".part", "wb") as partial:
            partial.write(b"incomplete")
        raise OSError("secret")

    monkeypatch.setattr(YoutubeDL, "dl", interrupt)
    failure = api.post(ENDPOINT, json=BODY)
    assert failure.status_code == 400 and "secret" not in failure.text
    assert set(AUDIO.iterdir()) == before and youtube.progress() is None
    monkeypatch.setattr(remote_media, "MAX_BYTES", 1)
    mock_video(monkeypatch, filesize=2)
    assert api.post(ENDPOINT, json=BODY).status_code == 400
