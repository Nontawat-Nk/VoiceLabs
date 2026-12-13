"""Process-wide protection for the single local YouTube provider."""

import http.client
import json
import logging
import math
import os
import random
import re
import threading
import time
from email.utils import parsedate_to_datetime
from importlib.metadata import PackageNotFoundError, version
from urllib.error import HTTPError, URLError

from . import DATA, ROOT

log = logging.getLogger("uvicorn.error")
try:
    INSTALLED = version("yt-dlp")
except PackageNotFoundError:
    INSTALLED = None


def pinned_version():
    try:
        lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"^yt-dlp==([\d.]+)", lock, re.M)
    return match[1] if match else None


PIN = pinned_version()

MESSAGES = {
    "rate_limited": "YouTube rate limit reached. Wait before trying again.",
    "unavailable": "This caption track is unavailable. Preview again or choose another track.",
    "restricted": "Choose an unrestricted video that plays without sign-in.",
    "network": "Could not reach YouTube. Check your connection and retry.",
    "provider": "YouTube could not complete this request. Check provider diagnostics.",
    "cooldown": "YouTube cooldown active. Wait before trying again.",
}


class ProviderError(ValueError):
    def __init__(
        self, kind, stage, message=None, *, status=None, retry_after=None, cause=None, reason=None
    ):
        super().__init__(message or MESSAGES[kind])
        self.kind = kind
        self.diagnostic = dict(
            kind=kind,
            stage=stage,
            status=status,
            retry_after=retry_after,
            exception=type(cause).__name__ if cause else None,
            reason=reason or str(self),
            version=INSTALLED,
        )


def retry_seconds(headers):
    raw = (headers or {}).get("Retry-After") or (headers or {}).get("retry-after")
    if raw is None:
        return None
    try:
        value = str(raw).strip()
        if re.fullmatch(r"[0-9]{1,15}", value):
            return int(value)
        return max(0, math.ceil(parsedate_to_datetime(value).timestamp() - time.time()))
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def causes(exc):
    pending, seen = [exc], set()
    while pending:
        current = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        info = getattr(current, "exc_info", None)
        if isinstance(info, tuple) and len(info) > 1:
            pending.append(info[1])
        pending.extend(
            [
                current.__context__,
                current.__cause__,
                getattr(current, "cause", None),
                getattr(current, "reason", None),
            ]
        )


def classify(exc, stage):
    # Never log or return arbitrary extractor text, URLs, credentials or media identifiers.
    chain = list(causes(exc))
    for cause in chain:
        if isinstance(cause, ProviderError):
            return cause
        response = getattr(cause, "response", None)
        status = cause.code if isinstance(cause, HTTPError) else getattr(response, "status", None)
        if isinstance(status, int) and 400 <= status < 600:
            headers = getattr(response, "headers", None) or getattr(cause, "headers", None)
            if status == 429:
                kind = "rate_limited"
            elif status in (401, 403, 451):
                kind = "restricted"
            elif stage == "Captions" and status in (404, 410):
                kind = "unavailable"
            elif status == 408 or status >= 500:
                kind = "network"
            else:
                kind = "provider"
            return ProviderError(
                kind,
                stage,
                status=status,
                retry_after=retry_seconds(headers),
                cause=cause,
                reason=http.client.responses.get(status, "HTTP failure"),
            )
    for cause in chain:
        if isinstance(
            cause, (URLError, ConnectionError, TimeoutError, http.client.HTTPException)
        ) or any(base.__name__ == "TransportError" for base in type(cause).__mro__):
            return ProviderError("network", stage, cause=cause)
    message = str(exc).lower()
    for term, reason in (
        ("sign in", "Sign-in required."),
        ("sign-in", "Sign-in required."),
        ("private video", "Private video."),
        ("members-only", "Members-only video."),
        ("age-restricted", "Age restriction."),
        ("not available in your country", "Regional restriction."),
    ):
        if term in message:
            return ProviderError("restricted", stage, cause=exc, reason=reason)
    for term, reason in (
        ("requested format is not available", "Requested audio format is unavailable."),
        ("video unavailable", "Video unavailable."),
        ("signature extraction failed", "Signature extraction failed."),
        ("no supported javascript runtime", "No supported JavaScript runtime."),
        ("unable to extract", "Extractor could not parse the response."),
    ):
        if term in message:
            return ProviderError("provider", stage, cause=exc, reason=reason)
    if "rate limit" in message or "http error 429" in message:
        return ProviderError(
            "provider",
            stage,
            cause=exc,
            reason="Extractor reported throttling without a verifiable HTTP response.",
        )
    if stage == "Captions" and isinstance(exc, OSError):
        return ProviderError("network", stage, cause=exc)
    return ProviderError(
        "provider", stage, cause=exc, reason="Extractor or provider failed without an HTTP status."
    )


def setting(key, default, maximum):
    try:
        value = float(os.getenv("VOICELAB_YT_" + key, default))
        if 0 <= value <= maximum:
            return value
    except ValueError:
        pass
    return default


class Protection:
    def __init__(self):
        self.lock = threading.RLock()
        self.delay = setting("REQUEST_DELAY", 1, 60)
        self.subtitle_delay = setting("SUBTITLE_DELAY", 3, 120)
        self.retries = int(setting("RETRIES", 1, 2))
        self.cooldown = max(1, setting("COOLDOWN", 120, 3600))
        self.last_request = None
        self.cache = {}
        self.file = DATA / "youtube-cooldown.json"
        self.until, self.strikes, self.last = 0, 0, None
        try:
            saved = json.loads(self.file.read_text())
            if 0 < saved["until"] and math.isfinite(saved["until"]):
                self.until = saved["until"]
                self.strikes = min(8, max(0, int(saved["strikes"])))
                if isinstance(saved.get("diagnostic"), dict):
                    self.last = saved["diagnostic"]
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            pass

    def status(self):
        return dict(
            version=INSTALLED,
            pinned=PIN,
            remaining=max(0, math.ceil(self.until - time.time())),
            diagnostic=self.last,
        )

    def check(self):
        if self.until > time.time():
            raise ProviderError(
                "cooldown", "Before request", retry_after=self.status()["remaining"]
            )

    def pace(self, subtitle=False):
        self.check()
        delay = self.subtitle_delay if subtitle else 0
        if self.last_request is not None:
            delay = max(delay, self.last_request + self.delay - time.monotonic())
        if delay > 0:
            time.sleep(delay)
        self.last_request = time.monotonic()

    def record(self, error):
        if error.kind == "cooldown":
            return
        detail = error.diagnostic
        self.last = detail
        log.warning("YouTube provider %s", detail)
        wait = detail["retry_after"] or 0
        if error.kind == "rate_limited":
            self.strikes = min(8, self.strikes + 1)
            base = self.cooldown * 2 ** (self.strikes - 1)
            wait = max(wait, min(3600, base + random.uniform(0, base * 0.2)))
        if wait:
            self.until = time.time() + wait
            try:
                self.file.write_text(
                    json.dumps(dict(until=self.until, strikes=self.strikes, diagnostic=detail))
                )
            except OSError:
                log.warning("Could not persist YouTube cooldown.")

    def run(self, stage, operation, *, retry=True):
        with self.lock:
            for attempt in range(self.retries + 1):
                self.check()
                try:
                    result = operation()
                except Exception as exc:
                    error = classify(exc, stage)
                    error.diagnostic["attempt"] = attempt + 1
                    transient = error.kind == "network" and error.diagnostic["status"] in (
                        None,
                        408,
                        500,
                        502,
                        503,
                        504,
                    )
                    if (
                        retry
                        and transient
                        and attempt < self.retries
                        and not error.diagnostic["retry_after"]
                    ):
                        time.sleep(min(15, 2 ** (attempt + 1) + random.uniform(0, 1)))
                        continue
                    self.record(error)
                    raise error from None
                if self.last and self.last.get("stage") == stage:
                    self.strikes = 0
                if self.until:
                    self.until = 0
                    try:
                        self.file.unlink(missing_ok=True)
                    except OSError:
                        pass
                self.last = None
                return result

    def cached(self, key, ttl, produce):
        with self.lock:
            now = time.monotonic()
            for old in list(self.cache):
                if self.cache[old][0] <= now:
                    del self.cache[old]
            if key not in self.cache:
                result = produce()
                if len(self.cache) >= 32:
                    del self.cache[next(iter(self.cache))]
                self.cache[key] = (time.monotonic() + ttl, result)
            return self.cache[key][1]


guard = Protection()
