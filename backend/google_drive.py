"""Import a downloadable Google Drive file without an account session."""

import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin

from . import audio, remote_media

LINK_ERROR = "Paste an HTTPS Google Drive link to a single file."
ACCESS_ERROR = (
    "Google Drive did not provide a downloadable file. Check that the link permits downloads "
    "without sign-in, or try downloading it in your browser and select Local files."
)
DOWNLOAD_URL = "https://drive.usercontent.google.com/download"
TOKEN = re.compile(r"[a-zA-Z0-9_-]+")
# MIME fallbacks when Google's response does not include a filename.
MEDIA_TYPES = {
    "audio/aac": "aac",
    "audio/flac": "flac",
    "audio/mp4": "m4a",
    "audio/mpeg": "mp3",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/x-m4a": "m4a",
    "application/mp4": "mp4",
    "application/ogg": "ogg",
    "video/mp4": "mp4",
    "video/quicktime": "mov",
}


def file_parameters(link):
    parsed = remote_media.https_url(link.strip(), LINK_ERROR)
    query = parse_qs(parsed.query)
    path = re.fullmatch(
        r"/file/(?:u/\d+/)?d/([a-zA-Z0-9_-]+)(?:/(?:view|preview|edit))?/?", parsed.path
    )
    if parsed.hostname == "drive.google.com" and path:
        file_id = path[1]
    elif (parsed.hostname, parsed.path) in (
        ("drive.google.com", "/open"),
        ("drive.google.com", "/uc"),
        ("drive.usercontent.google.com", "/download"),
    ):
        file_id = query.get("id", [""])[0]
    else:
        raise ValueError(LINK_ERROR)

    resource_key = query.get("resourcekey", [""])[0]
    if not TOKEN.fullmatch(file_id) or (resource_key and not TOKEN.fullmatch(resource_key)):
        raise ValueError(LINK_ERROR)
    params = {"id": file_id, "export": "download"}
    if resource_key:
        params["resourcekey"] = resource_key
    return params


def redirect_url(_current, target):
    parsed = remote_media.https_url(target, ACCESS_ERROR)
    if (parsed.hostname, parsed.path) in (
        ("drive.google.com", "/uc"),
        ("drive.usercontent.google.com", "/download"),
    ) or re.fullmatch(r"doc-[a-z0-9-]+-docs\.googleusercontent\.com", parsed.hostname):
        return parsed.geturl()
    raise ValueError(ACCESS_ERROR)


class ConfirmationForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.action = None
        self.fields = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.active = (
                attrs.get("id") == "download-form"
                and (attrs.get("method") or "get").lower() == "get"
            )
            if self.active:
                self.action = attrs.get("action")
                self.fields.clear()
        elif self.active and tag == "input" and attrs.get("type") == "hidden":
            self.fields[attrs.get("name")] = attrs.get("value") or ""

    def handle_endtag(self, tag):
        if tag == "form":
            self.active = False


def confirmation_url(response, url, params):
    form = ConfirmationForm()
    form.feed(response.read(128 * 1024).decode("utf-8", errors="replace"))
    if (
        not form.action
        or urljoin(url, form.action) != DOWNLOAD_URL
        or form.fields.get("id") != params["id"]
        or form.fields.get("export") != "download"
        or not TOKEN.fullmatch(form.fields.get("confirm", ""))
    ):
        raise ValueError(ACCESS_ERROR)
    confirmed = dict(params, confirm=form.fields["confirm"])
    uuid = form.fields.get("uuid")
    if uuid:
        if not TOKEN.fullmatch(uuid):
            raise ValueError(ACCESS_ERROR)
        confirmed["uuid"] = uuid
    return DOWNLOAD_URL + "?" + urlencode(confirmed)


def stage_recording(response, _url):
    content_type = response.headers.get_content_type()
    if content_type not in MEDIA_TYPES and content_type != "application/octet-stream":
        raise ValueError(ACCESS_ERROR)
    name = remote_media.safe_filename(response.headers.get_filename() or "")
    if Path(name).suffix.lower()[1:] not in audio.FORMATS:
        if name or content_type not in MEDIA_TYPES:
            raise ValueError("Google Drive must link to a supported audio or video file.")
        name = f"Google Drive recording.{MEDIA_TYPES[content_type]}"
    return remote_media.stage(response, name)


def download(link):
    params = file_parameters(link)
    session = remote_media.new_session()

    def first_response(response, url):
        if response.headers.get_content_type() == "text/html":
            return confirmation_url(response, url, params)
        return stage_recording(response, url)

    result = remote_media.receive(
        session,
        "https://drive.google.com/uc?" + urlencode(params),
        redirect_url,
        first_response,
        ACCESS_ERROR,
    )
    if isinstance(result, str):
        return remote_media.receive(session, result, redirect_url, stage_recording, ACCESS_ERROR)
    return result
