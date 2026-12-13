"""Download a user-selected Teams MP4 over Microsoft HTTPS."""

import http.client
import re
import shutil
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from . import AUDIO, audio

MAX_BYTES = 4 * 1024**3
DISK_RESERVE = 128 * 1024**2
CHUNK = 1024**2
ACCESS_ERROR = (
    "OneDrive did not provide a downloadable video. Use a link that allows downloading "
    "without sign-in, or download the MP4 in your browser and import it as a local file."
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_url(url):
    if not url or len(url) > 8192 or re.search(r"[\x00-\x20\x7f\\]", url):
        raise ValueError("Enter a valid HTTPS sharing link.")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        valid = (
            parsed.scheme == "https"
            and parsed.username is None
            and parsed.port in (None, 443)
            and (
                host in ("1drv.ms", "onedrive.live.com")
                or re.fullmatch(r"[a-z0-9-]+\.sharepoint\.com", host)
                or re.fullmatch(r"[a-z0-9.-]+\.files\.1drv\.com", host)
            )
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Use an HTTPS OneDrive or SharePoint recording link.")
    return parsed._replace(fragment="")


def download_url(parsed):
    if parsed.hostname == "onedrive.live.com" or parsed.hostname.endswith(".sharepoint.com"):
        # Preserve the original encoding of sharing tokens and signed parameters.
        if parsed.path.lower().endswith(("/download", "/download.aspx")):
            return parsed.geturl()
        query = [
            part
            for part in parsed.query.split("&")
            if part and part.split("=", 1)[0].lower() != "download"
        ]
        return parsed._replace(query="&".join([*query, "download=1"])).geturl()
    return parsed.geturl()


def filename(headers, url):
    path = headers.get_filename() or unquote(urlsplit(url).path)
    leaf = path.replace("\\", "/").rsplit("/", 1)[-1]
    leaf = re.sub(r'[\x00-\x1f\x7f<>:"|?*]', "", leaf).strip()
    return leaf if 4 < len(leaf) <= 255 and leaf.lower().endswith(".mp4") else "Teams recording.mp4"


def stage_video(response, url):
    if response.headers.get_content_type() not in (
        "video/mp4",
        "application/mp4",
        "application/octet-stream",
    ):
        raise ValueError(ACCESS_ERROR)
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

    name = filename(response.headers, url)
    return name, audio.stage_source(chunks(), name)


def download(link):
    parsed = validate_url(link.strip())
    url = download_url(parsed)
    # Session cookies, if issued by Microsoft, are scoped to this request only.
    opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPCookieProcessor(CookieJar()))
    try:
        for _ in range(9):
            try:
                response = opener.open(
                    Request(url, headers={"Accept-Encoding": "identity"}), timeout=30
                )
            except HTTPError as exc:
                with exc:
                    if exc.code not in (301, 302, 303, 307, 308) or not exc.headers.get("Location"):
                        raise ValueError(ACCESS_ERROR) from None
                    try:
                        target = validate_url(urljoin(url, exc.headers["Location"]))
                    except ValueError:
                        raise ValueError(ACCESS_ERROR) from None
                    url = (
                        download_url(target)
                        if urlsplit(url).hostname == "1drv.ms"
                        else target.geturl()
                    )
            else:
                with response:
                    if response.status != 200:
                        raise ValueError(ACCESS_ERROR)
                    return stage_video(response, url)
    except (URLError, OSError, http.client.HTTPException):
        raise ValueError(
            "The recording could not be downloaded or saved. Check your connection and local storage."
        ) from None
    raise ValueError("OneDrive returned too many redirects. Try the original recording link.")
