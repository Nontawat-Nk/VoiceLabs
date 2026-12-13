"""Offline, synthetic upstream responses only."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from email.utils import formatdate
from threading import Event
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient
from yt_dlp import YoutubeDL
from yt_dlp.extractor.youtube import YoutubeIE
from yt_dlp.networking import Response
from yt_dlp.networking.exceptions import HTTPError as ExtractorHTTPError
from yt_dlp.utils import DownloadError

from backend import captions, remote_media, youtube, youtube_guard
from backend.app import app
from backend.youtube_guard import Protection, ProviderError, classify, guard, retry_seconds

api = TestClient(app, base_url="http://127.0.0.1", headers={"X-VoiceLab": "1"})
URL = "https://youtu.be/example_429"
DISCOVER = "/api/import/youtube/discover"


@pytest.fixture
def clock(monkeypatch):
    sleeps = []

    def sleep(delay):
        sleeps.append(delay)
        fake.now += delay

    fake = SimpleNamespace(
        now=1000, time=lambda: fake.now, monotonic=lambda: fake.now, sleep=sleep, sleeps=sleeps
    )
    monkeypatch.setattr(youtube_guard, "time", fake)
    monkeypatch.setattr(youtube_guard.random, "uniform", lambda a, b: b / 2)
    return fake


def test_wrapped_yt_dlp_error_and_misleading_strings():
    http = ExtractorHTTPError(Response(io.BytesIO(), URL, {"Retry-After": "700"}, status=429))
    exc = DownloadError("failure", exc_info=(type(http), http, None))
    fault = classify(exc, "Metadata")
    assert fault.kind == "rate_limited"
    assert fault.diagnostic["status"] == 429
    assert fault.diagnostic["retry_after"] == 700
    for text in [URL, "rate limit", "HTTP Error 429: unverified"]:
        failure = classify(DownloadError(text), "Metadata")
        assert failure.kind == "provider" and failure.diagnostic["status"] is None
        assert URL not in str(failure.diagnostic)


def test_extractor_probe_stops_even_if_yt_dlp_swallows_error(monkeypatch, clock, caplog):
    calls = []

    def upstream(client, req):
        calls.append(req)
        raise ExtractorHTTPError(
            Response(io.BytesIO(), URL + "?token=secret", {"Retry-After": "700"}, status=429)
        )

    def probe(ie, url):
        for _ in range(2):
            try:
                ie._downloader.urlopen(url)
            except Exception:
                pass
        return {"id": "example_429", "title": "test"}

    monkeypatch.setattr(YoutubeDL, "urlopen", upstream)
    monkeypatch.setattr(YoutubeIE, "_real_extract", probe)
    guard.retries = 2
    res = api.post(DISCOVER, json={"url": URL})
    assert res.json()["diagnostic"]["kind"] == "rate_limited"
    assert "secret" not in res.text + caplog.text + guard.file.read_text()
    assert guard.status()["remaining"] == 700
    assert api.post(DISCOVER, json={"url": URL}).json()["diagnostic"]["kind"] == "cooldown"
    assert len(calls) == 1 and clock.sleeps == []
    monkeypatch.setattr(youtube_guard, "DATA", guard.file.parent)
    guard.file.replace(guard.file.parent / "youtube-cooldown.json")
    assert Protection().status()["remaining"] == 700
    clock.now += 701
    assert guard.status()["remaining"] == 0 and len(calls) == 1


def test_caption_http_error_and_pacing(monkeypatch, clock):
    calls = []
    guard.delay = 2
    guard.subtitle_delay = 4
    guard.retries = 2

    def upstream(request, timeout):
        calls.append(request.full_url)
        raise HTTPError(URL, 429, "secret", {"Retry-After": formatdate(1600, usegmt=True)}, None)

    monkeypatch.setattr(remote_media, "new_session", lambda: SimpleNamespace(open=upstream))
    guard.pace()
    guard.pace()
    for expected in ("rate_limited", "cooldown"):
        with pytest.raises(ProviderError) as error:
            guard.run("Captions", lambda: captions._fetch(URL))
        assert error.value.kind == expected
    assert guard.status()["remaining"] == 594 and calls == [URL]
    assert clock.sleeps == [2, 4]
    assert retry_seconds({"Retry-After": "garbage"}) is None


def test_transient_backoff_bounded_and_server_delay(clock):
    guard.retries = 2

    def fail():
        raise TimeoutError("secret")

    with pytest.raises(ProviderError) as caught:
        guard.run("Metadata", fail)
    assert caught.value.diagnostic["attempt"] == 3 and caught.value.kind == "network"
    assert clock.sleeps == [2.5, 4.5]

    def busy():
        raise HTTPError(URL, 503, "", {"Retry-After": "90"}, None)

    with pytest.raises(ProviderError) as caught:
        guard.run("Metadata", busy)
    assert caught.value.kind == "network" and caught.value.diagnostic["attempt"] == 1
    assert guard.status()["remaining"] == 90
    clock.now += 91
    assert guard.run("Metadata", lambda: "ok") == "ok"
    assert not guard.file.exists()


def test_cooldown_grows_and_caps(clock):
    guard.cooldown = 120
    for expected in [132, 264, 528, 1056, 2112, 3600, 3600]:
        guard.record(classify(HTTPError(URL, 429, "", {}, None), "Captions"))
        assert guard.status()["remaining"] == expected
        clock.now += expected


@pytest.mark.parametrize(
    "status,kind", [(403, "restricted"), (404, "unavailable"), (500, "network"), (400, "provider")]
)
def test_other_statuses_do_not_open_rate_breaker(status, kind):
    def fail():
        raise HTTPError(URL, status, "private-token", {}, None)

    with pytest.raises(ProviderError) as error:
        guard.run("Captions", fail)
    assert error.value.kind == kind and guard.status()["remaining"] == 0
    assert "private-token" not in str(error.value.diagnostic)


def test_single_flight_language_cache_and_expiry(monkeypatch, clock):
    entered, release = Event(), Event()
    queries, fetches = [], []

    def extract(identifier):
        queries.append(identifier)
        entered.set()
        assert release.wait(2)
        return dict(
            id=identifier,
            language="en",
            duration=5,
            subtitles={
                lang: [
                    dict(
                        ext="json3",
                        url=f"https://www.youtube.com/api/timedtext?v={identifier}&lang={lang}",
                    )
                ]
                for lang in ["en", "th"]
            },
        )

    def fetch(url):
        fetches.append(url)
        return json.dumps(
            dict(events=[dict(tStartMs=0, dDurationMs=500, segs=[dict(utf8="Hello")])])
        ).encode()

    monkeypatch.setattr(youtube, "_extract", extract)
    monkeypatch.setattr(captions, "_fetch", fetch)
    plan = SimpleNamespace(mode="captions", caption_language="th")
    with ThreadPoolExecutor(4) as pool:
        first = pool.submit(captions.inspect, URL)
        assert entered.wait(2)
        work = [pool.submit(captions.retrieve_batch, URL, plan) for _ in range(3)]
        release.set()
        assert len(first.result()[1]) == 2
        assert all(job.result()[0]["language"] == "th" for job in work)
    assert queries == ["example_429"] and len(fetches) == 1 and fetches[0].endswith("lang=th")
    plan.caption_language = "en"
    captions.retrieve_batch(URL, plan)
    assert len(fetches) == 2 and fetches[1].endswith("lang=en")
    clock.now += 301
    captions.retrieve_batch(URL, plan)
    assert len(queries) == 2 and len(fetches) == 2
    clock.now += 1801
    captions.retrieve_batch(URL, plan)
    assert len(queries) == 3 and len(fetches) == 3


@pytest.mark.parametrize(
    "ext,body",
    [
        ("txt", "hello world"),
        ("srt", "1\r\n00:00:01,200 --> 00:00:02,400\r\n<i>hello world</i>"),
        (
            "vtt",
            "WEBVTT\n\nNOTE ignore\n\nid\n00:01.200 --> 00:02.400 align:start\n<v Speaker>hello world",
        ),
    ],
)
def test_manual_file_during_cooldown(ext, body, clock):
    guard.until = 1100
    files = {"file": ("local." + ext, body.replace("hello world", "ทดสอบเสียง").encode("utf-8-sig"))}
    result = api.post("/api/import/transcript", files=files)
    assert result.is_success, result.text
    path = f"/api/jobs/{result.json()['id']}"
    info = api.get(path).json()
    rid = info["job"]["recording"]
    try:
        assert not info["job"]["has_audio"] and info["job"]["provenance"] is None
        assert info["segments"][0]["text"] == "ทดสอบเสียง"
        assert api.get(path + "/audio").status_code == 404
        assert api.post(path + "/retry").status_code == 409
        assert api.post("/api/import/transcript", files=files).status_code == 409
        output = api.get(path + "/export/srt")
        if ext == "txt":
            assert output.status_code == 400
            assert api.get(path + "/export/txt").text == "ทดสอบเสียง"
        else:
            assert "00:00:01,200 --> 00:00:02,400" in output.text
    finally:
        api.delete(f"/api/recordings/{rid}?confirm={rid}")


@pytest.mark.parametrize(
    "name,body",
    [("a.srt", b"invalid"), ("a.vtt", b"WEBVTT"), ("a.txt", b"\xff"), ("a.exe", b"hello")],
)
def test_reject_invalid_file(name, body):
    assert api.post("/api/import/transcript", files={"file": (name, body)}).status_code == 400


def test_provider_value_error_cannot_leak_url(monkeypatch):
    def fail(*args):
        raise ValueError("private-token " + URL)

    monkeypatch.setattr(youtube, "_extract", fail)
    res = api.post(DISCOVER, json={"url": URL})
    assert res.json()["diagnostic"]["kind"] == "provider"
    assert "private-token" not in res.text and URL not in res.text
    assert youtube_guard.PIN and youtube_guard.INSTALLED


def test_audio_preview_and_caption_discovery_share_metadata(monkeypatch):
    calls = []

    def extract(self, url):
        calls.append(url)
        return dict(
            id="example_429",
            title="Test",
            duration=2,
            formats=[
                dict(
                    url="https://example.googlevideo.com/audio",
                    format_id="140",
                    ext="m4a",
                    vcodec="none",
                    acodec="mp4a",
                )
            ],
        )

    monkeypatch.setattr(YoutubeIE, "_real_extract", extract)
    monkeypatch.setattr(YoutubeDL, "urlopen", lambda *_: pytest.fail("Unexpected request"))
    assert youtube.preview(URL)["title"] == "Test"
    assert captions.inspect(URL)[0]["title"] == "Test"
    assert youtube.preview(URL)["format"] == "m4a"
    assert len(calls) == 1
