"""Single-video YouTube preview and audio-only import."""

import hashlib
import re
import shutil
import tempfile
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs

from . import AUDIO, remote_media

LINK_ERROR = "Paste an HTTPS link to one YouTube video, such as a watch, Shorts or youtu.be link."
ACCESS_ERROR = (
    "YouTube did not provide a downloadable audio track. Check that the video is available "
    "without sign-in, or try again later."
)
_active = threading.Lock()
_progress = None


def video_id(link):
    parsed = remote_media.https_url(link.strip(), LINK_ERROR)
    if parsed.hostname == "youtu.be":
        candidate = parsed.path[1:].removesuffix("/")
    elif parsed.hostname in (
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
    ):
        if parsed.path == "/watch":
            values = parse_qs(parsed.query).get("v", [])
            candidate = values[0] if len(values) == 1 else ""
        else:
            match = re.fullmatch(r"/(?:shorts|embed|live)/([\w-]+)/?", parsed.path)
            candidate = match[1] if match else ""
    else:
        raise ValueError(LINK_ERROR)
    if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", candidate):
        raise ValueError(LINK_ERROR)
    return candidate


def progress():
    return _progress


def _update(phase, received=0, total=None):
    global _progress
    _progress = dict(phase=phase, received=received, total=total)


@contextmanager
def importing():
    global _progress
    if not _active.acquire(blocking=False):
        raise ValueError("Another YouTube import is in progress. See Processing queue.")
    try:
        _update("Checking audio")
        yield
    finally:
        _progress = None
        _active.release()


class QuietLogger:
    # Extractor messages can contain signed URLs. Return only our own errors.
    def debug(self, *args, **kwargs):
        pass

    warning = error = debug


@contextmanager
def _client():
    try:
        from yt_dlp import YoutubeDL
        from yt_dlp.utils import YoutubeDLError
    except ImportError:
        raise ValueError(
            "Run setup.ps1 to install YouTube support, then restart VoiceLab."
        ) from None

    settings = {
        "allowed_extractors": ["youtube$"],
        "noplaylist": True,
        "format": "bestaudio[protocol=https][ext=m4a]/bestaudio[protocol=https][ext=webm]",
        "cachedir": False,
        "js_runtimes": {"node": {}},
        "remote_components": [],
        "proxy": "",
        "logger": QuietLogger(),
        "quiet": True,
        "noprogress": True,
        "socket_timeout": 30,
        "retries": 2,
        "extractor_retries": 1,
        "max_filesize": remote_media.MAX_BYTES,
        "updatetime": False,
    }
    try:
        with YoutubeDL(settings) as client:
            yield client
    except (YoutubeDLError, OSError):
        raise ValueError(ACCESS_ERROR) from None


def _track(client, identifier):
    info = client.extract_info(
        f"https://www.youtube.com/watch?v={identifier}", download=False, ie_key="Youtube"
    )
    if not info or info.get("id") != identifier or info.get("_type", "video") != "video":
        raise ValueError(LINK_ERROR)
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        raise ValueError("Choose a finished video with a replay available.")
    if (
        info.get("availability") not in (None, "public", "unlisted")
        or info.get("has_drm")
        or info.get("vcodec") != "none"
        or info.get("acodec") in (None, "none")
        or info.get("ext") not in ("m4a", "webm")
        or info.get("protocol") != "https"
    ):
        raise ValueError(ACCESS_ERROR)
    host = remote_media.https_url(info.get("url"), ACCESS_ERROR).hostname
    if not host.endswith(".googlevideo.com"):
        raise ValueError(ACCESS_ERROR)
    if (info.get("duration") or 0) > 36000 or (info.get("filesize") or 0) > remote_media.MAX_BYTES:
        raise ValueError("Choose audio up to 10 hours and 4 GiB.")
    return info


def preview(link):
    identifier = video_id(link)
    with _client() as client:
        info = _track(client, identifier)
    return dict(
        title=info.get("title") or "YouTube recording",
        channel=info.get("channel") or info.get("uploader"),
        duration=info.get("duration"),
        format=info["ext"],
        bitrate=info.get("abr"),
        size=info.get("filesize") or info.get("filesize_approx"),
        estimated=not info.get("filesize"),
    )


def _save_track(client, info, folder):
    path = folder / ("audio." + info["ext"])
    expected = info.get("filesize")
    space = shutil.disk_usage(AUDIO).free - remote_media.DISK_RESERVE
    if space <= 0 or (expected and expected > space):
        raise ValueError("There is not enough local space for this recording.")

    def report(event):
        received = event.get("downloaded_bytes") or 0
        if received > min(space, remote_media.MAX_BYTES):
            raise ValueError("The recording exceeds the download limit or available local space.")
        _update("Downloading audio", received, event.get("total_bytes") or expected)

    client.add_progress_hook(report)
    _update("Downloading audio", 0, expected)
    success, _ = client.dl(str(path), info)
    if not success or not path.is_file():
        raise ValueError(ACCESS_ERROR)
    size = path.stat().st_size
    if not size or size > min(space, remote_media.MAX_BYTES) or (expected and size != expected):
        raise ValueError("The audio download was incomplete. Try again.")
    _update("Preparing audio", size, size)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    staged = AUDIO / (uuid.uuid4().hex + path.suffix)
    path.replace(staged)
    return staged, digest


def download(link):
    identifier = video_id(link)
    with _client() as client, tempfile.TemporaryDirectory(dir=AUDIO) as folder:
        info = _track(client, identifier)
        title = remote_media.safe_filename(
            (info.get("title") or "").replace("/", "-").replace("\\", "-")
        )
        name = (title[:240] or "YouTube recording") + "." + info["ext"]
        return name, _save_track(client, info, Path(folder))
