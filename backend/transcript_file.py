"""Parse a local text transcript without inferring timestamps or language."""

import html
import re

LIMIT = 8 * 1024**2
STAMP = r"(?:[0-9]{1,3}:)?[0-5][0-9]:[0-5][0-9][,.][0-9]{3}"
TIMING = re.compile(rf"({STAMP})[ \t]+-->[ \t]+({STAMP})(?:[ \t]+.*)?")
TAG = re.compile(rf"</?(?:b|u|i|ruby|rt|v|lang|c)(?:[ .][^<>]*)?>|<{STAMP}>", re.I)


def seconds(value):
    h, m, s = ("0:" + value.replace(",", ".")).split(":")[-3:]
    return 3600 * int(h) + 60 * int(m) + float(s)


def parse(data, ext):
    if ext not in (".txt", ".srt", ".vtt"):
        raise ValueError("Choose a TXT, SRT or VTT file.")
    if len(data) > LIMIT:
        raise ValueError("Choose a transcript up to 8 MiB.")
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
    except UnicodeDecodeError:
        raise ValueError("Save the transcript as UTF-8 and try again.") from None
    if "\x00" in text or not text:
        raise ValueError("Choose a non-empty UTF-8 text file.")
    parts = []
    if ext == ".txt":
        for line in text.splitlines():
            if line.strip():
                parts.append(dict(start=0, end=0, text=line.strip()))
                if len(parts) > 100000:
                    raise ValueError("Too many transcript lines.")
        return parts

    blocks = re.split(r"\n[ \t]*\n+", text)
    if ext == ".vtt":
        if not re.match(r"WEBVTT(?:[ \t\n]|$)", blocks[0]) or "-->" in blocks[0]:
            raise ValueError("Expected a WEBVTT header followed by a blank line.")
        blocks = blocks[1:]
    for block in blocks:
        lines = block.strip().splitlines()
        if not lines or (ext == ".vtt" and lines[0].split()[0] in ("NOTE", "STYLE", "REGION")):
            continue
        index = 0 if "-->" in lines[0] else 1
        timing = TIMING.fullmatch(lines[index]) if len(lines) > index else None
        if not timing or len(parts) >= 100000:
            raise ValueError("Invalid subtitle timing or too many cues.")
        start, end = map(seconds, timing.groups())
        body = html.unescape(TAG.sub("", "\n".join(lines[index + 1 :]))).strip()
        if end <= start or not body or "-->" in body:
            raise ValueError("Each subtitle needs text, valid times and a blank line between cues.")
        parts.append(dict(start=start, end=end, text=body))
    if not parts:
        raise ValueError("No subtitle cues found.")
    return sorted(parts, key=lambda p: p["start"])
