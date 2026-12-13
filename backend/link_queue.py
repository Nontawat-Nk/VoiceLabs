"""Serial, in-memory downloads. Only completed imports enter the SQLite job queue."""

import threading
from dataclasses import dataclass
from itertools import count

from fastapi import HTTPException

from . import google_drive, onedrive, remote_media, youtube
from .schema import LinkBatch, YouTubeBatch
from .youtube_guard import ProviderError, guard


def identify(url):
    parsed = remote_media.https_url(url, "Use an HTTPS recording link.")
    if parsed.hostname in ("drive.google.com", "drive.usercontent.google.com"):
        params = google_drive.file_parameters(url)
        return "Google Drive", params["id"]
    if parsed.hostname in ("youtu.be", "youtube.com") or parsed.hostname.endswith(".youtube.com"):
        return "YouTube", youtube.video_id(url)
    if parsed.hostname in ("1drv.ms", "onedrive.live.com") or parsed.hostname.endswith(
        (".sharepoint.com", ".files.1drv.com")
    ):
        return "OneDrive", onedrive.validate_url(url).geturl()
    raise ValueError("Use YouTube, Google Drive, OneDrive or SharePoint.")


@dataclass
class Item:
    line: int
    url: str
    key: tuple[str, str]
    status: str = "waiting"
    error: str = ""
    id: int = 0
    mode: str | None = None
    diagnostic: dict | None = None

    def public(self):
        provider, identifier = self.key
        return dict(
            id=self.id,
            line=self.line,
            provider=provider,
            mode=self.mode,
            video=identifier if provider == "YouTube" else None,
            status=self.status,
            error=self.error,
            diagnostic=self.diagnostic,
        )


def inspect_links(links):
    seen = {}
    items = []
    for line, raw in enumerate(links, 1):
        url = raw.strip()
        if not url:
            continue
        try:
            key = identify(url)
        except ValueError as exc:
            items.append(Item(line, url, ("", ""), "invalid", str(exc)))
            continue
        if key in seen:
            items.append(Item(line, url, key, "duplicate", f"Same as line {seen[key]}"))
        else:
            seen[key] = line
            items.append(Item(line, url, key))
    return items


class LinkQueue:
    def __init__(self, importer):
        self.importer = importer
        self.items = {}
        self.ids = count(1)
        self.condition = threading.Condition()
        self.stopping = False
        self.worker = threading.Thread(target=self._run, daemon=True)

    def snapshot(self):
        with self.condition:
            return [item.public() for item, _ in self.items.values()]

    def submit(self, batch: LinkBatch | YouTubeBatch):
        candidates = [item for item in inspect_links(batch.links) if item.status == "waiting"]
        if isinstance(batch, YouTubeBatch):
            plan = batch.options
            if plan.mode != "local" and not plan.captions_permitted:
                raise ValueError("Confirm permission to save captions for all selected videos.")
            if plan.mode == "local" and not plan.audio_permitted:
                raise ValueError("Confirm permission to download audio for all selected videos.")
            candidates = [item for item in candidates if item.key[0] == "YouTube"]
            for item in candidates:
                item.mode = plan.mode
        elif not batch.permitted and any(item.key[0] == "YouTube" for item in candidates):
            raise ValueError("Confirm you have permission to download the YouTube audio.")
        with self.condition:
            active = {
                item.key
                for item, _ in self.items.values()
                if item.status in ("waiting", "downloading")
            }
            added = 0
            for item in candidates:
                if item.key in active:
                    continue
                item.id = next(self.ids)
                self.items[item.id] = item, batch.options
                added += 1
            if not added:
                raise ValueError("Enter a valid link that is not already queued for download.")
            self.condition.notify()
            return added

    def change(self, item_id, retry):
        with self.condition:
            if item_id not in self.items:
                raise ValueError("This link has already left the download queue.")
            item, options = self.items[item_id]
            if item.status == "downloading":
                raise ValueError("The download has already started.")
            if retry:
                if item.status != "failed":
                    raise ValueError("Only failed downloads can be retried.")
                if any(
                    other.key == item.key and other.status in ("waiting", "downloading")
                    for other, _ in self.items.values()
                ):
                    raise ValueError("This link is already queued.")
                if item.key[0] == "YouTube":
                    guard.check()
                item.status, item.error, item.diagnostic = "waiting", "", None
            del self.items[item_id]
            if retry:
                self.items[item_id] = item, options
                self.condition.notify()

    def _run(self):
        while True:
            with self.condition:
                if self.stopping:
                    return
                pending = next(
                    (pair for pair in self.items.values() if pair[0].status == "waiting"), None
                )
                if pending is None:
                    self.condition.wait()
                    continue
                item, options = pending
                item.status = "downloading"
            diagnostic = None
            try:
                if item.key[0] == "YouTube":
                    guard.check()
                self.importer(item.key[0], item.url, options)
            except HTTPException as exc:
                status = "skipped" if exc.status_code == 409 else "failed"
                error = exc.detail
            except ProviderError as exc:
                status, error, diagnostic = "failed", str(exc), exc.diagnostic
            except ValueError as exc:
                status, error = "failed", str(exc)
            except Exception:
                status, error = (
                    "failed",
                    "Import failed. Check the connection and available storage.",
                )
            else:
                with self.condition:
                    del self.items[item.id]
                continue
            with self.condition:
                item.status, item.error, item.diagnostic = status, error, diagnostic

    def stop(self):
        with self.condition:
            self.stopping = True
            self.condition.notify()
        self.worker.join(timeout=10)
