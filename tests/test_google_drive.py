import io
import wave
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from backend import AUDIO, google_drive, models, remote_media
from backend.app import app

FILE_ID = "example-drive-file"
LINK = f"https://drive.google.com/file/d/{FILE_ID}/view?resourcekey=0-resource"
HTML = f"""
<form id="download-form" method="get" action="{google_drive.DOWNLOAD_URL}">
<input type="hidden" name="id" value="{FILE_ID}">
<input type="hidden" name="export" value="download">
<input type="hidden" name="confirm" value="t">
<input type="hidden" name="uuid" value="test-confirmation">
</form>
"""


class Response(io.BytesIO):
    status = 200

    def __init__(self, content, media_type):
        super().__init__(content)
        self.headers = Message()
        self.headers["Content-Type"] = media_type
        self.headers["Content-Length"] = str(len(content))


def redirect(url, target):
    headers = Message()
    headers["Location"] = target
    return HTTPError(url, 302, "Found", headers, io.BytesIO())


@pytest.mark.parametrize("confirmation", [False, True])
def test_google_drive_queues_recording(monkeypatch, confirmation):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as recording:
        recording.setparams((1, 2, 16000, 0, "NONE", ""))
        recording.writeframes(bytes(32000))
    wav = buffer.getvalue()
    requests = []

    class Session:
        def open(self, request, timeout):
            parsed = urlsplit(request.full_url)
            params = parse_qs(parsed.query)
            requests.append(parsed.hostname)
            assert params["id"] == [FILE_ID]
            assert params["resourcekey"] == ["0-resource"]
            if parsed.hostname == "drive.google.com":
                raise redirect(request.full_url, google_drive.DOWNLOAD_URL + "?" + parsed.query)
            if confirmation and "confirm" not in params:
                return Response(HTML.encode(), "text/html")
            if confirmation:
                assert params["confirm"] == ["t"]
                assert params["uuid"] == ["test-confirmation"]
            response = Response(wav, "audio/wav")
            response.headers["Content-Disposition"] = (
                "attachment; filename*=UTF-8''%E0%B9%84%E0%B8%9F%E0%B8%A5%E0%B9%8C.wav"
            )
            return response

    monkeypatch.setattr(remote_media, "new_session", Session)
    monkeypatch.setattr(models, "installed", lambda _: True)
    api = TestClient(app, base_url="http://127.0.0.1", headers={"X-VoiceLab": "1"})
    options = {"model": "tiny", "device": "cpu", "enhancement": "analyze", "language": "th"}
    result = api.post("/api/import/google-drive", json={"url": LINK, "options": options})
    assert result.status_code == 200, result.text
    url = f"/api/jobs/{result.json()['id']}"
    details = api.get(url)
    job = details.json()["job"]
    recording = job["recording"]
    assert job["status"] == "queued"
    assert job["name"] == "ไฟล์.wav"
    assert {key: job["options"][key] for key in options} == options
    assert "0-resource" not in details.text
    assert (AUDIO / f"{recording}.source.wav").read_bytes() == wav
    assert (AUDIO / f"{recording}.wav").exists()
    assert requests == ["drive.google.com"] + ["drive.usercontent.google.com"] * (1 + confirmation)
    assert api.post(url + "/cancel").is_success
    assert api.delete(f"/api/recordings/{recording}?confirm={recording}").is_success


@pytest.mark.parametrize("kind", ["sign-in", "external-redirect", "wrong-file", "quota"])
def test_google_drive_stops_before_staging_unavailable_files(monkeypatch, kind):
    class Session:
        def open(self, request, timeout):
            assert request.full_url.startswith("https://drive.google.com/uc?")
            if kind == "sign-in":
                raise redirect(request.full_url, "https://accounts.google.com/ServiceLogin")
            if kind == "external-redirect":
                raise redirect(
                    request.full_url, "https://drive.usercontent.google.com.example/download"
                )
            page = (
                HTML.replace(FILE_ID, "different-file")
                if kind == "wrong-file"
                else "<p>Quota exceeded</p>"
            )
            return Response(page.encode(), "text/html")

    monkeypatch.setattr(remote_media, "new_session", Session)
    before = set(AUDIO.iterdir())
    with pytest.raises(ValueError, match="did not provide"):
        google_drive.download(LINK)
    assert set(AUDIO.iterdir()) == before


def test_google_drive_accepts_file_links_and_rejects_folder_links():
    for url in (
        LINK,
        f"https://drive.google.com/open?id={FILE_ID}",
        f"https://drive.google.com/uc?id={FILE_ID}",
    ):
        assert google_drive.file_parameters(url)["id"] == FILE_ID
    for url in (
        "https://drive.google.com/drive/folders/test",
        "http://drive.google.com/open?id=test",
    ):
        with pytest.raises(ValueError, match="single file"):
            google_drive.file_parameters(url)
