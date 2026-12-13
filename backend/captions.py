"""YouTube timed text. Keep signed track URLs inside the provider boundary."""

import hashlib
import json
import re
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs
from urllib.request import Request

from . import remote_media, youtube
from .youtube_guard import ProviderError, guard

LIMIT = 8 * 1024**2
UNAVAILABLE = "This caption track is unavailable. Preview the video again or choose another track."


def _track(key, item, kind, identifier):
    if item.get("ext") != "json3":
        return None
    url = item.get("url")
    try:
        parsed = remote_media.https_url(url, UNAVAILABLE)
    except ValueError:
        return None
    if parsed.hostname not in {"www.youtube.com", "youtube.com"} or parsed.path != "/api/timedtext":
        return None
    query = parse_qs(parsed.query, keep_blank_values=True)
    if query.get("v") != [identifier]:
        return None
    if any(len(query.get(k, [])) > 1 for k in ("lang", "tlang", "fmt")):
        return None
    if query.get("fmt", ["json3"]) != ["json3"]:
        return None
    base = youtube.language_code(query.get("lang", [key])[0])
    translated = "tlang" in query
    target = youtube.language_code(query["tlang"][0]) if translated else base
    if target not in ("th", "en") or youtube.language_code(key) != target:
        return None
    # yt-dlp also lists same-language copies of manual captions under
    # automatic_captions (e.g. en-en). These are not speech recognition.
    if kind == "automatic" and not translated and key == f"{target}-{base}":
        return None
    source = "translated" if translated else kind
    # Stable across expiring signatures. Never accept a download URL from the browser.
    identity = [identifier, kind, key, base, target, source, query.get("name")]
    track_id = hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:24]
    return dict(
        id=track_id,
        source=source,
        language=target,
        translated=translated,
        from_language=base,
        url=url,
    )


def inspect(link):
    info = youtube.caption_metadata(link)
    identifier = info["id"]
    video = youtube.video_metadata(info)
    tracks = {}
    for group, kind in (("subtitles", "manual"), ("automatic_captions", "automatic")):
        for key, entries in (info.get(group) or {}).items():
            for item in entries:
                track = _track(key, item, kind, identifier)
                if track:
                    signature = (track["source"], track["language"], track["from_language"])
                    if signature not in tracks or key.endswith("-orig"):
                        tracks[signature] = track
                    break
    ordered = list(tracks.values())
    original = video["original_language"]
    recommended = next(
        (t["id"] for t in ordered if not t["translated"] and t["language"] == original), None
    )
    video.update(
        recommended=recommended,
        tracks=[{k: v for k, v in t.items() if k != "url"} for t in ordered],
    )
    return video, ordered


def _fetch(url):
    # NoRedirect refuses all redirects, including ones to another YouTube host.
    guard.pace(subtitle=True)
    request = Request(url, headers={"Accept-Encoding": "identity"})
    try:
        with remote_media.new_session().open(request, timeout=30) as response:
            if response.status != 200:
                raise HTTPError(url, response.status, "", response.headers, None)
            size = response.headers.get("Content-Length")
            if size and (not re.fullmatch(r"[0-9]{1,12}", size) or int(size) > LIMIT):
                raise ProviderError(
                    "provider", "Captions", "Caption response exceeds the 8 MiB limit."
                )
            total = int(size) if size else None
            data = bytearray()
            while chunk := response.read(65536):
                data.extend(chunk)
                if len(data) > LIMIT:
                    raise ProviderError(
                        "provider", "Captions", "Caption response exceeds the 8 MiB limit."
                    )
                youtube._update("Retrieving captions", len(data), total)
            if total is not None and len(data) != total:
                raise ProviderError("network", "Captions", "Incomplete captions. Retry the import.")
            return data
    except HTTPError as exc:
        exc.close()
        raise


def _overlap(previous, text):
    # Rolling captions can repeat a whole line or its final words. Avoid
    # trimming common single characters or partial English words.
    for n in range(min(len(previous), len(text), 512), 1, -1):
        if previous.endswith(text[:n]):
            if n == len(previous) and (
                len(text) == n or not text[n].isascii() or text[n].isspace()
            ):
                return n
            if (
                n < len(previous)
                and previous[-n - 1].isspace()
                and (n == len(text) or text[n].isspace())
            ):
                return n
            if n >= 4 and re.fullmatch(r"[\u0e00-\u0e7f]+", text[:n]):
                return n
    return 0


def normalize(data, duration=None):
    try:
        doc = json.loads(data)
    except (ValueError, RecursionError):
        raise ProviderError(
            "provider", "Captions", "YouTube returned unreadable caption data."
        ) from None
    events = doc.get("events") if isinstance(doc, dict) else None
    if not isinstance(events, list) or len(events) > 100000:
        raise ProviderError("unavailable", "Captions", UNAVAILABLE)
    cues = []
    limit = round((duration or 36000) * 1000)
    for event in events:
        if not isinstance(event, dict) or not isinstance(event.get("segs"), list):
            continue
        start, length = event.get("tStartMs"), event.get("dDurationMs")
        if type(start) is not int or not 0 <= start < limit:
            continue
        if type(length) is not int or length <= 0:
            continue
        # JSON3 tokens already contain their own whitespace, including Thai.
        text = "".join(
            s["utf8"]
            for s in event["segs"]
            if isinstance(s, dict) and isinstance(s.get("utf8"), str)
        )
        text = " ".join(text.replace("\x00", "").split())
        if text:
            cues.append((start, min(limit, start + length), text))
    result = []
    previous = ""
    for start, end, line in sorted(cues, key=lambda cue: cue[0]):
        text = line
        if result and start <= result[-1]["end"]:
            last = result[-1]
            if line == previous or line == last["text"]:
                last["end"] = max(last["end"], end)
                continue
            if start < last["end"]:
                text = line[_overlap(previous, line) :].strip()
                if not text:
                    last["end"] = max(last["end"], end)
                    continue
                if start == last["start"]:
                    last["text"] += "\n" + text
                    last["end"] = max(last["end"], end)
                    previous = line
                    continue
                last["end"] = start
        result.append(dict(start=start, end=end, text=text))
        previous = line
    for part in result:
        part["start"] /= 1000
        part["end"] /= 1000
    return result


class NoCaptions(ProviderError):
    """Only a confirmed lack of usable cues can trigger authorized audio fallback."""

    def __init__(self, message):
        super().__init__("unavailable", "Captions", message)


def retrieve_batch(link, plan, check_track=None):
    started = time.monotonic()
    video, tracks = inspect(link)
    target = video["original_language"]
    if plan.mode == "captions" and plan.caption_language != "original":
        target = plan.caption_language
    # Discovery orders creator-provided tracks before automatic captions.
    choices = [t for t in tracks if t["language"] == target and not t["translated"]]
    if not choices:
        raise NoCaptions("No matching captions. Try a different language or local transcription.")
    video.pop("tracks")
    video.pop("recommended")
    return _read_tracks(video, choices, started, plan.mode, check_track)


def retrieve(request, check_track=None):
    # An explicit selection can be checked before even refreshing expired metadata.
    if check_track:
        check_track(request.track)
    started = time.monotonic()
    video, tracks = inspect(request.url)
    recommended = video.pop("recommended")
    video.pop("tracks")
    smart = request.mode == "smart"
    if smart and request.track != recommended:
        raise ProviderError(
            "unavailable",
            "Captions",
            "Original captions changed or are unavailable. Preview the video again.",
        )
    selected = next((t for t in tracks if t["id"] == request.track), None)
    if not selected:
        raise ProviderError("unavailable", "Captions", UNAVAILABLE)
    choices = [selected]
    if smart and selected["source"] == "manual":
        choices.extend(
            t
            for t in tracks
            if t["source"] == "automatic" and t["language"] == selected["language"]
        )
    return _read_tracks(video, choices, started, request.mode, check_track, request.track)


def _read_tracks(video, choices, started, mode, check_track, checked=None):
    for track in choices:
        if check_track and track["id"] != checked:
            check_track(track["id"])
        youtube._update("Retrieving captions")
        key = ("captions", video["video_id"], track["language"], track["id"])
        try:
            parts = guard.cached(
                key, 1800, lambda: guard.run("Captions", lambda: _read(track, video["duration"]))
            )
        except ProviderError as error:
            if error.diagnostic["status"] in (403, 404, 410):
                guard.cache.pop(("video", video["video_id"]), None)
            raise
        if parts:
            metadata = {**video, **{k: v for k, v in track.items() if k != "url"}}
            metadata.update(method=mode, retrieved=time.time(), elapsed=time.monotonic() - started)
            return metadata, parts
    raise NoCaptions("No usable timed captions. Choose another track or local transcription.")


def _read(track, duration):
    data = _fetch(track["url"])
    youtube._update("Preparing transcript", len(data), len(data))
    return normalize(data, duration) if data.strip() else []
