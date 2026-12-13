"""Offline queue integration, including per-video permissions and retry policy."""

import importlib
import json
import time
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient

from backend import captions, link_queue, models, youtube

server = importlib.import_module("backend.app")
api = TestClient(server.app, base_url="http://127.0.0.1", headers={"X-VoiceLab": "1"})
ENDPOINT = "/api/import/youtube/batch"
IDS = [f"batch_test{i}" for i in range(5)]
LINKS = [f"https://youtu.be/{v}?si=private-param" for v in IDS]
SMART = dict(mode="smart", captions_permitted=True)
AUDIO = dict(audio_permitted=True, transcription=dict(model="tiny", device="cpu"))


@pytest.fixture
def worker(monkeypatch):
    def forbidden(*args):
        raise AssertionError("Unexpected network or model request")

    monkeypatch.setattr(youtube, "caption_metadata", forbidden)
    monkeypatch.setattr(youtube, "download", forbidden)
    monkeypatch.setattr(models, "installed", forbidden)
    monkeypatch.setattr(captions, "_fetch", forbidden)
    queue = link_queue.LinkQueue(server.import_queued_link)
    monkeypatch.setattr(server.app.state, "downloads", queue, raising=False)
    queue.worker.start()
    try:
        yield queue
    finally:
        queue.stop()


def submit(options, links=LINKS):
    return api.post(ENDPOINT, json=dict(links=links, options=options))


def settled(worker):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        items = worker.snapshot()
        if all(i["status"] in ("failed", "skipped") for i in items):
            return items
        time.sleep(0.01)
    raise AssertionError(worker.snapshot())


def metadata(link):
    video = youtube.video_id(link)

    def track(lang):
        return [
            dict(ext="json3", url=f"https://www.youtube.com/api/timedtext?v={video}&lang={lang}")
        ]

    return dict(
        id=video,
        language="th",
        title="เรื่อง " + video,
        duration=12,
        subtitles={"th": track("th"), "en": track("en")},
        automatic_captions={"th-orig": track("th&kind=asr"), "en": track("th&tlang=en")},
    )


def cues():
    return json.dumps(
        dict(events=[dict(tStartMs=100, dDurationMs=1000, segs=[dict(utf8="คำบรรยาย")])])
    ).encode()


def test_review_and_queue_permissions(worker, monkeypatch):
    assert submit(dict(mode="smart")).status_code == 400
    assert submit(dict(mode="captions")).status_code == 400
    assert submit(dict(mode="local")).status_code == 400
    assert submit({**SMART, "audio_permitted": True}).status_code == 400
    assert submit(SMART, ["https://1drv.ms/v/extra", "invalid"]).status_code == 400
    monkeypatch.setattr(models, "installed", lambda name: False)
    assert submit({**SMART, **AUDIO}).status_code == 400
    assert submit(dict(mode="local", **AUDIO)).status_code == 400
    assert worker.snapshot() == []


def test_independent_transcripts_and_retry(worker, monkeypatch):
    seen = []
    saved = []
    real_save = server.save_captions

    def discover(link):
        seen.append(youtube.video_id(link))
        if seen[-1] == IDS[1] and seen.count(IDS[1]) == 1:
            raise ValueError("Try again later")
        return metadata(link)

    def save(info, parts):
        job = real_save(info, parts)
        saved.append(api.get(f"/api/jobs/{job['id']}").json())
        return job

    monkeypatch.setattr(youtube, "caption_metadata", discover)
    monkeypatch.setattr(captions, "_fetch", lambda url: cues())
    monkeypatch.setattr(server, "save_captions", save)
    links = [
        LINKS[0],
        "",
        "https://youtube.com/watch?v=" + IDS[0],
        LINKS[1],
        "invalid",
        "https://1drv.ms/v/extra",
        LINKS[2],
    ]
    try:
        assert submit(SMART, links).json() == {"added": 3}
        (failed,) = settled(worker)
        assert seen == IDS[:3] and len(saved) == 2
        assert failed["mode"] == "smart" and failed["line"] == 4 and failed["status"] == "failed"
        assert "private-param" not in str(failed)
        assert api.post(f"/api/import/links/{failed['id']}/retry").is_success
        assert settled(worker) == []
        assert len({s["job"]["recording"] for s in saved}) == 3
        assert all(
            s["job"]["provenance"]["source"] == "manual" and s["segments"][0]["text"] == "คำบรรยาย"
            for s in saved
        )
        assert submit(SMART, [LINKS[0]]).is_success
        assert settled(worker)[0]["status"] == "skipped"
    finally:
        for s in saved:
            rid = s["job"]["recording"]
            api.delete(f"/api/recordings/{rid}?confirm={rid}")


def test_smart_audio_only_when_authorized_and_missing(worker, monkeypatch):
    inspected = []
    downloads = []

    def inspect(link):
        identifier = youtube.video_id(link)
        inspected.append(identifier)
        if identifier == IDS[0]:
            raise youtube.ProviderError("network", "Metadata")
        info = metadata(link)
        if identifier == IDS[1]:
            info["subtitles"] = {}
            info["automatic_captions"].pop("th-orig")
        return info

    def imported(request, download, *, method):
        downloads.append((youtube.video_id(request.url), request.options.model, method))

    monkeypatch.setattr(youtube, "caption_metadata", inspect)
    monkeypatch.setattr(server, "import_link", imported)
    monkeypatch.setattr(captions, "_fetch", lambda url: b'{"events":[]}')
    assert submit(SMART, LINKS[:3]).is_success
    assert len(settled(worker)) == 3 and not downloads
    monkeypatch.setattr(models, "installed", lambda model: model == "tiny")
    assert submit({**SMART, **AUDIO}, LINKS[:3]).is_success
    assert len(settled(worker)) == 4
    assert downloads == [(IDS[1], "tiny", "smart"), (IDS[2], "tiny", "smart")]
    assert submit(dict(mode="local", **AUDIO), LINKS[3:]).is_success
    settled(worker)
    assert inspected == IDS[:3] * 2
    assert downloads[-2:] == [(IDS[3], "tiny", "local"), (IDS[4], "tiny", "local")]


def test_caption_only_language_and_no_translation(worker, monkeypatch):
    chosen = []

    def discover(link):
        info = metadata(link)
        if info["id"] == IDS[1]:
            info["subtitles"].pop("en")
        return info

    monkeypatch.setattr(youtube, "caption_metadata", discover)
    monkeypatch.setattr(captions, "_fetch", lambda url: cues())
    monkeypatch.setattr(server, "save_captions", lambda info, parts: chosen.append(info))
    assert submit(
        dict(mode="captions", caption_language="en", captions_permitted=True), LINKS[:2]
    ).is_success
    (failed,) = settled(worker)
    assert failed["video"] == IDS[1] and failed["status"] == "failed"
    assert len(chosen) == 1 and chosen[0]["language"] == "en" and not chosen[0]["translated"]


def test_cooldown_keeps_batch_retry_manual_and_blocks_fallback(worker, monkeypatch):
    seen = []

    def discover(link):
        seen.append(link)
        return metadata(link)

    def limited(url):
        raise HTTPError(url, 429, "private", {"Retry-After": "300"}, None)

    monkeypatch.setattr(youtube, "caption_metadata", discover)
    monkeypatch.setattr(captions, "_fetch", limited)
    monkeypatch.setattr(models, "installed", lambda name: True)
    assert submit({**SMART, **AUDIO}, LINKS[:3]).is_success
    items = settled(worker)
    assert [item["diagnostic"]["kind"] for item in items] == [
        "rate_limited",
        "cooldown",
        "cooldown",
    ]
    assert len(seen) == 1
    retry = f"/api/import/links/{items[0]['id']}/retry"
    assert api.post(retry).json()["diagnostic"]["kind"] == "cooldown"
    youtube.guard.until = 0
    assert len(seen) == 1
    assert api.post(retry).is_success
    assert len(settled(worker)) == 3 and len(seen) == 2
