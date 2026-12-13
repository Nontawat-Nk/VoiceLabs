import csv
import io
import json
from html import escape
from pathlib import Path


def stamp(seconds, separator="."):
    minutes, ms = divmod(round(1000 * seconds), 60000)
    hours, minutes = divmod(minutes, 60)
    sec, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{sec:02}{separator}{ms:03}"


def render(job, parts, fmt, timestamps=True, original=False):
    title = Path(job["name"]).stem
    rows = []
    parts = [s for s in parts if s["original" if original else "text"].strip()]
    for s in parts:
        entry = {}
        if timestamps:
            entry.update(start=s["start"], end=s["end"])
        entry["text"] = s["original" if original else "text"]
        rows.append(entry)
    if fmt in ("srt", "vtt"):
        sep = "," if fmt == "srt" else "."
        blocks = []
        for row in rows:
            body = " ".join(row["text"].splitlines()).strip()
            if body:
                start, end = stamp(row["start"], sep), stamp(row["end"], sep)
                blocks.append(
                    f"{len(blocks) + 1}\n{start} --> {end}\n{escape(body, quote=False)}\n"
                )
        return ("WEBVTT\n\n" if fmt == "vtt" else "") + "\n".join(blocks)
    if fmt == "json":
        for row, s in zip(rows, parts):
            if timestamps and s["words"]:
                row["original_words"] = s["words"]
        return json.dumps(
            dict(
                name=job["name"],
                language=job["language"],
                segments=rows,
                **({"provenance": job["provenance"]} if job.get("provenance") else {}),
            ),
            ensure_ascii=False,
            indent=2,
        )
    if fmt == "csv":
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, ["start", "end", "text"] if timestamps else ["text"])
        writer.writeheader()
        for row in rows:
            if row["text"].lstrip().startswith(("=", "+", "-", "@")):
                row["text"] = "'" + row["text"]
            writer.writerow(row)
        return "\ufeff" + output.getvalue()
    lines = [(f"[{stamp(row['start'])}] " if timestamps else "") + row["text"] for row in rows]
    if fmt == "md":
        return f"# {title}\n\n" + "\n\n".join(lines)
    return "\n".join(lines)
