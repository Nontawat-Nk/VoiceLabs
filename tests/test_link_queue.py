import threading
import time

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import link_queue, models
from backend.app import app

api = TestClient(app, base_url="http://127.0.0.1", headers={"X-VoiceLab": "1"})
URL = "/api/import/links"
VIDEO = "https://youtu.be/demo_1234-X?si=private-token"
DRIVE = "https://drive.google.com/open?id=test&resourcekey=private-key"
TEAMS = "https://test.sharepoint.com/:v:/g/rec?e=private-token"


def test_link_review():
    links = [
        VIDEO,
        "",
        "https://www.youtube.com/watch?v=demo_1234-X&list=ignored",
        DRIVE,
        "https://drive.google.com/file/d/test/view",
        "https://example.org/video",
        TEAMS,
        "https://www.youtube.com/playlist?list=sample",
    ]
    review = api.post(URL + "/check", json={"links": links})
    assert "private-" not in review.text
    assert [(row["line"], row["status"]) for row in review.json()] == [
        (1, "waiting"),
        (3, "duplicate"),
        (4, "waiting"),
        (5, "duplicate"),
        (6, "invalid"),
        (7, "waiting"),
        (8, "invalid"),
    ]


def test_batch_order_retry_and_remove(monkeypatch):
    calls = []
    started = threading.Event()
    resume = threading.Event()

    def import_one(provider, url, options):
        calls.append((provider, options.language))
        if provider == "YouTube":
            started.set()
            resume.wait(5)
        if provider == "Google Drive" and len(calls) == 2:
            raise ValueError("Download failed")
        if provider == "OneDrive":
            raise HTTPException(409, "Already imported")

    downloads = link_queue.LinkQueue(import_one)
    monkeypatch.setattr(app.state, "downloads", downloads, raising=False)
    monkeypatch.setattr(models, "installed", lambda _: True)
    downloads.worker.start()

    def wait_for(statuses):
        limit = time.monotonic() + 5
        while time.monotonic() < limit:
            rows = downloads.snapshot()
            if [row["status"] for row in rows] == statuses:
                return rows
            time.sleep(0.01)
        raise AssertionError(downloads.snapshot())

    try:
        payload = dict(links=[VIDEO, DRIVE, DRIVE, "bad", TEAMS], options={"language": "th"})
        assert api.post(URL, json=payload).status_code == 400
        assert not downloads.snapshot()
        payload["permitted"] = True
        assert api.post(URL, json=payload).json() == {"added": 3}
        assert started.wait(5)
        assert api.post(URL, json=payload).status_code == 400
        assert api.post(URL, json={**payload, "links": ["https://1drv.ms/v/extra"]}).is_success
        rows = wait_for(["downloading", "waiting", "waiting", "waiting"])
        assert "private-" not in str(rows)
        assert api.post(f"{URL}/{rows[0]['id']}/remove").status_code == 400
        assert api.post(f"{URL}/{rows[-1]['id']}/remove").is_success
        resume.set()
        failed, skipped = wait_for(["failed", "skipped"])
        assert api.post(f"{URL}/{skipped['id']}/retry").status_code == 400
        assert api.post(f"{URL}/{skipped['id']}/remove").is_success
        assert api.post(f"{URL}/{failed['id']}/retry").is_success
        wait_for([])
        assert calls == [
            ("YouTube", "th"),
            ("Google Drive", "th"),
            ("OneDrive", "th"),
            ("Google Drive", "th"),
        ]
    finally:
        resume.set()
        downloads.stop()
