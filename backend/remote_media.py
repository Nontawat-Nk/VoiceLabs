"""Bounded downloads from the cloud providers chosen by the user."""

import http.client
import re
import shutil
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from . import AUDIO, audio
from .filenames import repair_filename

MAX_BYTES = 4 * 1024**3
DISK_RESERVE = 128 * 1024**2
CHUNK = 1024**2


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def https_url(url, error):
    if not url or len(url) > 8192 or re.search(r"[\x00-\x20\x7f\\]", url):
        raise ValueError(error)
    try:
        parsed = urlsplit(url)
        valid = (
            parsed.scheme == "https"
            and parsed.hostname
            and parsed.username is None
            and parsed.port in (None, 443)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(error)
    return parsed._replace(fragment="")


def safe_filename(path):
    leaf = repair_filename(path.replace("\\", "/").rsplit("/", 1)[-1])
    leaf = re.sub(r'[\x00-\x1f\x7f<>:"|?*]', "", leaf).strip()
    return leaf if len(leaf) <= 255 else ""


def new_session():
    # Ignore machine proxy settings. Keep only cookies issued during this import.
    return build_opener(ProxyHandler({}), NoRedirect(), HTTPCookieProcessor(CookieJar()))


def receive(session, url, redirect_url, handle_response, access_error):
    try:
        for _ in range(9):
            try:
                response = session.open(
                    Request(url, headers={"Accept-Encoding": "identity"}), timeout=30
                )
            except HTTPError as exc:
                with exc:
                    location = exc.headers.get("Location")
                    if exc.code not in (301, 302, 303, 307, 308) or not location:
                        raise ValueError(access_error) from None
                    try:
                        url = redirect_url(url, urljoin(url, location))
                    except ValueError:
                        raise ValueError(access_error) from None
            else:
                with response:
                    if response.status != 200:
                        raise ValueError(access_error)
                    return handle_response(response, url)
    except (URLError, OSError, http.client.HTTPException):
        raise ValueError(
            "The recording could not be downloaded or saved. Check your connection and local storage."
        ) from None
    raise ValueError("Too many redirects. Try the original recording link.")


def stage(response, name):
    size = response.headers.get("Content-Length")
    if size is not None:
        if not re.fullmatch(r"[0-9]{1,16}", size) or int(size) > MAX_BYTES:
            raise ValueError("The recording exceeds the 4 GiB download limit.")
        size = int(size)
    limit = min(MAX_BYTES, shutil.disk_usage(AUDIO).free - DISK_RESERVE)
    if limit <= 0 or (size is not None and size > limit):
        raise ValueError("There is not enough local space for this recording.")

    def chunks():
        received = 0
        while chunk := response.read(CHUNK):
            received += len(chunk)
            if received > limit:
                raise ValueError("The recording exceeds the 4 GiB limit or available local space.")
            yield chunk
        if not received or (size is not None and received != size):
            raise ValueError("The recording download was incomplete. Try the link again.")

    return name, audio.stage_source(chunks(), name)
