import io
import json
import wave
from urllib.error import HTTPError

import av
import numpy as np
import pytest
from fastapi.testclient import TestClient
from yt_dlp import YoutubeDL
from yt_dlp.extractor.youtube import YoutubeIE
from yt_dlp.networking import Response

from backend import AUDIO, captions, models, remote_media, youtube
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
    # Replacing the upstream fixture represents expiry of the preceding response.
    youtube.guard.cache.clear()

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
    assert job["has_audio"] and job["provenance"]["source"] == "whisper"
    assert job["provenance"]["model"] == "tiny"
    assert "private-token" not in str(job)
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


DISCOVER = ENDPOINT + "/discover"
CAPTIONS = ENDPOINT + "/captions"
BASE = f"https://www.youtube.com/api/timedtext?v={ID}&fmt=json3&sig=secret&lang="


def track(code):
    return [{"ext": "json3", "url": BASE + code}]


def cue(start, length, *tokens):
    return dict(tStartMs=start, dDurationMs=length, segs=[{"utf8": t} for t in tokens])


def provide(monkeypatch, *payloads):
    requests = []
    queue = list(payloads)

    class FakeSession:
        def open(self, request, timeout):
            requests.append(request.full_url)
            response = queue.pop(0)
            if isinstance(response, Exception):
                raise response
            data = json.dumps({"events": response}, ensure_ascii=False).encode()
            result = io.BytesIO(data)
            result.status = 200
            result.headers = {"Content-Length": str(len(data))}
            return result

    monkeypatch.setattr(remote_media, "new_session", FakeSession)
    return requests


def test_caption_editor_without_audio(monkeypatch):
    mock_video(
        monkeypatch,
        formats=[],
        subtitles={"th": track("th")},
        automatic_captions={"th-orig": track("th&kind=asr"), "en": track("th&tlang=en")},
    )
    monkeypatch.setattr(models, "installed", lambda *_: pytest.fail("Model lookup"))
    monkeypatch.setattr(YoutubeDL, "dl", lambda *_: pytest.fail("Media download"))
    before = set(AUDIO.iterdir())
    requests = provide(
        monkeypatch,
        [cue(250, 1000, "วันนี้", "ทดสอบ"), cue(1000, 800, "เสียง")],
        [cue(0, 900, "duplicate")],
    )
    preview = api.post(DISCOVER, json={"url": LINK})
    assert preview.is_success, preview.text
    assert "private-token" not in preview.text and "secret" not in preview.text
    video = preview.json()
    assert video["original_language"] == "th"
    assert [t["source"] for t in video["tracks"]] == ["manual", "automatic", "translated"]
    assert video["recommended"] == video["tracks"][0]["id"]
    body = {"url": LINK, "track": video["recommended"], "permitted": True}
    assert api.post(CAPTIONS, json={**body, "permitted": False}).status_code == 400
    assert not requests
    result = api.post(CAPTIONS, json=body)
    assert result.is_success, result.text
    assert requests == [BASE + "th"]
    path = f"/api/jobs/{result.json()['id']}"
    detail = api.get(path).json()
    job = detail["job"]
    rid = job["recording"]
    try:
        assert job["status"] == "completed" and job["has_audio"] is False
        source = job["provenance"]
        assert source["source"] == "manual" and source["method"] == "smart"
        assert source["model"] is None and source["translated"] is False
        assert source["video_id"] == ID and source["channel"] == "Test"
        assert source["retrieved"] and source["elapsed"] >= 0
        assert "secret" not in str(detail) and "private-token" not in str(detail)
        assert detail["segments"][0]["text"] == "วันนี้ทดสอบ"
        assert api.post(path + "/retry").status_code == 409
        assert api.get(path + "/audio").status_code == 404
        assert api.get(path + "/audio?enhanced=true").status_code == 404
        youtube.guard.cache.clear()
        monkeypatch.setattr(
            youtube, "_extract", lambda *_: pytest.fail("Duplicate metadata request")
        )
        assert api.post(CAPTIONS, json=body).status_code == 409
        assert api.put(path, json={"version": 0, "changes": {"0": "ทดสอบแก้ไข"}}).is_success
        for fmt in ("txt", "md", "vtt", "srt", "csv", "json"):
            out = api.get(path + "/export/" + fmt)
            assert out.is_success and "ทดสอบแก้ไข" in out.text
            if fmt == "srt":
                assert "00:00:00,250 --> 00:00:01,000" in out.text
            if fmt == "json":
                assert out.json()["provenance"] == source
        assert "วันนี้ทดสอบ" in api.get(path + "/export/txt?original=true").text
        assert before == set(AUDIO.iterdir())
        removed = []
        monkeypatch.setattr(models, "remove", removed.append)
        assert api.delete("/api/models/large-v3").is_success
        assert removed == ["large-v3"]
    finally:
        assert api.delete(f"/api/recordings/{rid}?confirm={rid}").is_success


def test_smart_empty_manual_uses_original_asr(monkeypatch):
    mock_video(
        monkeypatch,
        language="en",
        subtitles={"en": track("en")},
        automatic_captions={"en-orig": track("en&kind=asr"), "th": track("en&tlang=th")},
    )
    calls = provide(monkeypatch, [], [cue(0, 1000, "Hello", " there")])
    preview = api.post(DISCOVER, json={"url": LINK}).json()
    response = api.post(
        CAPTIONS, json={"url": LINK, "track": preview["recommended"], "permitted": True}
    )
    assert response.is_success, response.text
    job = api.get(f"/api/jobs/{response.json()['id']}").json()["job"]
    rid = job["recording"]
    assert api.delete(f"/api/recordings/{rid}?confirm={rid}").is_success
    assert job["provenance"]["source"] == "automatic" and job["language"] == "en"
    assert calls == [BASE + "en", BASE + "en&kind=asr"]


def test_translation_requires_explicit_selection(monkeypatch):
    mock_video(monkeypatch, language="en", automatic_captions={"th": track("en&tlang=th")})
    calls = provide(monkeypatch, [cue(0, 1500, "ทดสอบ")])
    video = api.post(DISCOVER, json={"url": LINK}).json()
    assert video["recommended"] is None
    body = dict(url=LINK, track=video["tracks"][0]["id"], permitted=True)
    assert api.post(CAPTIONS, json=body).status_code == 400
    assert not calls
    response = api.post(CAPTIONS, json={**body, "mode": "captions"})
    assert response.is_success, response.text
    job = api.get(f"/api/jobs/{response.json()['id']}").json()["job"]
    rid = job["recording"]
    assert api.delete(f"/api/recordings/{rid}?confirm={rid}").is_success
    assert job["language"] == "th" and job["provenance"]["translated"]
    assert job["provenance"]["original_language"] == "en"


def test_unsafe_and_unavailable_captions(monkeypatch):
    calls = provide(monkeypatch, HTTPError("", 429, "secret", {}, None), OSError("secret"), [])
    assert api.post(DISCOVER, json={"url": "http://localhost"}).status_code == 400
    mock_video(monkeypatch, availability="private")
    assert api.post(DISCOVER, json={"url": LINK}).status_code == 400
    for url in (
        "https://localhost/api/timedtext",
        "https://www.youtube.com.evil.test/api/timedtext",
        "https://www.youtube.com/redirect",
        BASE.replace(ID, "wrong") + "en",
    ):
        mock_video(monkeypatch, subtitles={"en": [dict(ext="json3", url=url)]})
        assert not api.post(DISCOVER, json={"url": LINK}).json()["tracks"]
    mock_video(monkeypatch, subtitles={"en": track("en")})
    video = api.post(DISCOVER, json={"url": LINK}).json()
    assert video["recommended"] is None
    body = dict(mode="captions", url=LINK, permitted=True, track=video["tracks"][0]["id"])
    assert api.post(CAPTIONS, json={**body, "track": "https://localhost"}).status_code == 400
    assert not calls
    for expected in ("rate limit", "connection", "No usable"):
        youtube.guard.until = 0  # Independent attempts after cooldown.
        response = api.post(CAPTIONS, json=body)
        assert response.status_code == 400 and expected in response.text
        assert "secret" not in response.text and youtube.progress() is None


def test_normalize_rolling_captions():
    events = [
        cue(1000, 1800, "world again"),
        cue(0, 1500, "hello", " world"),
        cue(1000, 2000, "world again"),
        cue(3100, 200, "again"),
        cue(3500, 2000, "สวัสดี"),
        cue(4000, 1000, "สวัสดีครับ"),
        cue(-1, 300, "bad"),
        cue(5000, 100, "\n"),
    ]
    assert captions.normalize(json.dumps({"events": events})) == [
        dict(start=0, end=1, text="hello world"),
        dict(start=1, end=3, text="again"),
        dict(start=3.1, end=3.3, text="again"),
        dict(start=3.5, end=4, text="สวัสดี"),
        dict(start=4, end=5, text="ครับ"),
    ]


def test_caption_track_changes_and_original_language(monkeypatch):
    calls = provide(monkeypatch)
    mock_video(
        monkeypatch,
        language="en",
        automatic_captions={"en-orig": track("en&kind=asr")},
        subtitles={"th": track("th")},
    )
    preview = api.post(DISCOVER, json={"url": LINK}).json()
    auto = next(t for t in preview["tracks"] if t["source"] == "automatic")
    assert preview["recommended"] == auto["id"]
    mock_video(monkeypatch, language="th", subtitles={"th": track("th")})
    response = api.post(CAPTIONS, json=dict(url=LINK, track=auto["id"], permitted=True))
    assert response.status_code == 400 and not calls
    mock_video(monkeypatch, age_limit=18)
    assert api.post(DISCOVER, json={"url": LINK}).status_code == 400
    mock_video(monkeypatch, language="en", subtitles={"th": track("th")})
    assert api.post(DISCOVER, json={"url": LINK}).json()["recommended"] is None


def test_no_captions_requires_separate_authorized_audio(monkeypatch):
    mock_video(monkeypatch)
    calls = provide(monkeypatch)
    preview = api.post(DISCOVER, json={"url": LINK}).json()
    assert preview["tracks"] == [] and preview["recommended"] is None
    assert api.post(CAPTIONS, json=dict(url=LINK, track="auto", permitted=True)).status_code == 400
    assert api.post(ENDPOINT, json={**BODY, "permitted": False}).status_code == 400
    assert not calls


def test_audio_circuit_breaker_when_downloader_masks_429(monkeypatch):
    mock_video(monkeypatch)
    calls = []

    def open_audio(client, request):
        calls.append(request)
        return Response(io.BytesIO(), LINK, {"Retry-After": "400"}, status=429)

    def masked(client, path, info):
        try:
            client.urlopen(info["url"])
        except Exception:
            return False, None
        pytest.fail("Should stop on 429")

    monkeypatch.setattr(YoutubeDL, "urlopen", open_audio)
    monkeypatch.setattr(YoutubeDL, "dl", masked)
    response = api.post(ENDPOINT, json=BODY)
    assert response.json()["diagnostic"]["status"] == 429
    assert youtube.guard.status()["remaining"] >= 399
    assert api.post(DISCOVER, json={"url": LINK}).json()["diagnostic"]["kind"] == "cooldown"
    assert len(calls) == 1
