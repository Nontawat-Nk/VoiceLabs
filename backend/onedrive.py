"""Download a user-selected Teams MP4 over Microsoft HTTPS."""

import re
from urllib.parse import unquote, urlsplit

from . import remote_media

ACCESS_ERROR = (
    "OneDrive did not provide a downloadable video. Use a link that allows downloading "
    "without sign-in, or download the MP4 in your browser and import it as a local file."
)
LINK_ERROR = "Use an HTTPS OneDrive or SharePoint recording link."


def validate_url(url):
    parsed = remote_media.https_url(url, LINK_ERROR)
    host = parsed.hostname
    if (
        host in ("1drv.ms", "onedrive.live.com")
        or re.fullmatch(r"[a-z0-9-]+\.sharepoint\.com", host)
        or re.fullmatch(r"[a-z0-9.-]+\.files\.1drv\.com", host)
    ):
        return parsed
    raise ValueError(LINK_ERROR)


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


def redirect_url(current, target):
    parsed = validate_url(target)
    if urlsplit(current).hostname == "1drv.ms":
        return download_url(parsed)
    return parsed.geturl()


def stage_video(response, url):
    if response.headers.get_content_type() not in (
        "video/mp4",
        "application/mp4",
        "application/octet-stream",
    ):
        raise ValueError(ACCESS_ERROR)
    name = remote_media.safe_filename(
        response.headers.get_filename() or unquote(urlsplit(url).path)
    )
    if len(name) <= 4 or not name.lower().endswith(".mp4"):
        name = "Teams recording.mp4"
    return remote_media.stage(response, name)


def download(link):
    url = download_url(validate_url(link.strip()))
    return remote_media.receive(
        remote_media.new_session(), url, redirect_url, stage_video, ACCESS_ERROR
    )
