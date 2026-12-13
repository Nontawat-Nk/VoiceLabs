"""Single-video yt-dlp provider for metadata, timed text discovery and audio."""

import hashlib
import re
import shutil
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs

from . import AUDIO, remote_media
from .youtube_guard import ProviderError, classify, guard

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
def importing(phase="Checking audio", *, wait=False):
    global _progress
    if not _active.acquire(blocking=wait):
        raise ValueError("Another YouTube import is in progress. See Processing queue.")
    try:
        with guard.lock:
            _update(phase)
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
def _client(*, captions=False):
    try:
        from yt_dlp import YoutubeDL
    except ImportError:
        raise ProviderError(
            "provider", "Setup", "Run setup.ps1 to install YouTube support, then restart VoiceLab."
        ) from None

    class ProtectedClient(YoutubeDL):
        blocked = None

        def urlopen(self, req):
            if self.blocked:
                raise self.blocked
            guard.pace()
            try:
                response = super().urlopen(req)
                if response.status == 429:
                    from yt_dlp.networking.exceptions import HTTPError

                    raise HTTPError(response)
                return response
            except Exception as exc:
                error = classify(exc, "Metadata" if captions else "Audio")
                if error.kind == "rate_limited" or error.diagnostic["retry_after"]:
                    # Even non-fatal extractor probes must stop all further requests.
                    self.blocked = error
                    if callable(getattr(exc, "close", None)):
                        exc.close()
                    raise error from None
                raise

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
        "retries": 0,
        "extractor_retries": 0,
        "fragment_retries": 0,
        "max_filesize": remote_media.MAX_BYTES,
        "updatetime": False,
    }
    if captions:
        settings.update(listsubtitles=True, skip_download=True, ignore_no_formats_error=True)
    with ProtectedClient(settings) as client:
        try:
            yield client
        finally:
            if client.blocked:
                raise client.blocked


def _extract(identifier):
    with _client(captions=True) as client:
        info = client.extract_info(
            f"https://www.youtube.com/watch?v={identifier}",
            download=False,
            ie_key="Youtube",
            process=False,
        )
    if not info or info.get("id") != identifier or info.get("_type", "video") != "video":
        raise ProviderError("provider", "Metadata", LINK_ERROR)
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        raise ProviderError(
            "restricted", "Metadata", "Choose a finished video with a replay available."
        )
    if (
        info.get("availability") not in (None, "public", "unlisted")
        or info.get("has_drm")
        or (info.get("age_limit") or 0) >= 18
    ):
        raise ProviderError("restricted", "Metadata")
    if (info.get("duration") or 0) > 36000:
        raise ProviderError("provider", "Metadata", "Choose a video up to 10 hours long.")
    return info


def caption_metadata(link):
    identifier = video_id(link)
    return _metadata(identifier)


def _metadata(identifier):
    return guard.cached(
        ("video", identifier), 300, lambda: guard.run("Metadata", lambda: _extract(identifier))
    )


def _track(client, raw):
    # yt-dlp mutates the format dictionaries during selection.
    info = client.process_ie_result(
        {**raw, "formats": [dict(f) for f in raw.get("formats") or []]}, download=False
    )
    if (
        info.get("vcodec") != "none"
        or info.get("acodec") in (None, "none")
        or info.get("ext") not in ("m4a", "webm")
        or info.get("protocol") != "https"
    ):
        raise ProviderError("provider", "Audio", ACCESS_ERROR)
    host = remote_media.https_url(info.get("url"), ACCESS_ERROR).hostname
    if not host.endswith(".googlevideo.com"):
        raise ProviderError("provider", "Audio", ACCESS_ERROR)
    if (info.get("filesize") or 0) > remote_media.MAX_BYTES:
        raise ProviderError("provider", "Audio", "Choose audio up to 10 hours and 4 GiB.")
    return info


def language_code(value):
    code = (value or "").lower().split("-")[0]
    return code if re.fullmatch("[a-z]{2,3}", code) and code != "und" else None


def video_metadata(info):
    # yt-dlp marks the original audio format with language_preference 10.
    formats = info.get("formats") or []
    marked = {
        language_code(f.get("language")) for f in formats if f.get("language_preference") == 10
    }
    marked.update(
        language_code(k) for k in (info.get("automatic_captions") or {}) if k.endswith("-orig")
    )
    marked.discard(None)
    if not marked:
        marked = {
            language_code(f.get("language"))
            for f in formats
            if f.get("acodec") != "none" and f.get("language_preference") != -10
        }
        marked.add(language_code(info.get("language")))
        marked.discard(None)
    return dict(
        source_url=f"https://www.youtube.com/watch?v={info['id']}",
        video_id=info["id"],
        title=info.get("title") or "YouTube recording",
        channel=info.get("channel") or info.get("uploader"),
        original_language=next(iter(marked)) if len(marked) == 1 else None,
        duration=info.get("duration"),
    )


def _preview_track(raw):
    with _client() as client:
        return _track(client, raw)


def preview(link):
    identifier = video_id(link)
    with guard.lock:
        raw = _metadata(identifier)
        info = guard.run("Audio", lambda: _preview_track(raw), retry=False)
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
        raise ProviderError(
            "provider", "Audio", "There is not enough local space for this recording."
        )

    def report(event):
        received = event.get("downloaded_bytes") or 0
        if received > min(space, remote_media.MAX_BYTES):
            raise ProviderError(
                "provider",
                "Audio",
                "The recording exceeds the download limit or available local space.",
            )
        _update("Downloading audio", received, event.get("total_bytes") or expected)

    client.add_progress_hook(report)
    _update("Downloading audio", 0, expected)
    success, _ = client.dl(str(path), info)
    if not success or not path.is_file():
        raise ProviderError("provider", "Audio", ACCESS_ERROR)
    size = path.stat().st_size
    if not size or size > min(space, remote_media.MAX_BYTES) or (expected and size != expected):
        raise ProviderError("provider", "Audio", "The audio download was incomplete. Try again.")
    _update("Preparing audio", size, size)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    staged = AUDIO / (uuid.uuid4().hex + path.suffix)
    path.replace(staged)
    return staged, digest


def download(link):
    identifier = video_id(link)
    with guard.lock:
        raw = _metadata(identifier)
        try:
            return guard.run("Audio", lambda: _download(raw), retry=False)
        except ProviderError:
            guard.cache.pop(("video", identifier), None)
            raise


def _download(raw):
    with _client() as client, tempfile.TemporaryDirectory(dir=AUDIO) as folder:
        info = _track(client, raw)
        title = remote_media.safe_filename(
            (info.get("title") or "").replace("/", "-").replace("\\", "-")
        )
        name = (title[:240] or "YouTube recording") + "." + info["ext"]
        metadata = video_metadata(info)
        staged = _save_track(client, info, Path(folder))
        metadata.update(source="whisper", method="local", translated=False, retrieved=time.time())
        return name, staged, metadata
