import hashlib
import json
import os
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    AUDIO,
    DATA,
    MODELS,
    ROOT,
    audio,
    captions,
    db,
    google_drive,
    hardware,
    link_queue,
    models,
    onedrive,
    queue,
    remote_media,
    transcript_file,
    youtube,
)
from .db import engine, jobs, log, rows, segments, sql
from .export import render
from .filenames import repair_filename
from .schema import (
    CaptionImport,
    Edit,
    LinkBatch,
    LinkImport,
    LinkList,
    LinkPreview,
    Options,
    Preferences,
    YouTubeBatch,
    YouTubeImport,
    YouTubePlan,
)
from .signal_tools import enhanced_path
from .youtube_guard import ProviderError, guard


@asynccontextmanager
async def lifespan(app):
    db.migrate()
    app.state.hardware = hardware.detect()
    worker = queue.start()
    app.state.downloads = link_queue.LinkQueue(import_queued_link)
    app.state.downloads.worker.start()
    try:
        yield
    finally:
        app.state.downloads.stop()
        queue.stop(worker)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if (origin and origin != f"http://{request.headers.get('host')}") or (
        request.method not in ("HEAD", "GET") and request.headers.get("x-voicelab") != "1"
    ):
        return Response(status_code=403)
    response = await call_next(request)
    response.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; font-src 'self' data:; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'",
        }
    )
    return response


@app.exception_handler(ValueError)
def invalid(_, exc):
    if isinstance(exc, ProviderError):
        return JSONResponse({"detail": str(exc), "diagnostic": exc.diagnostic}, 400)
    return JSONResponse({"detail": str(exc)}, 400)


@app.get("/api/health")
def health():
    return dict(app="VoiceLab", version="0.1.0", pid=os.getpid())


@app.get("/api/state")
def state():
    inventory = models.inventory()
    hw = app.state.hardware
    for model in inventory:
        if model["name"] == "large-v3" and hw["cuda"] and "int8_float16" in hw["cuda_types"]:
            model["compact"] = dict(
                free=hw["free"], standard=hardware.LARGE_V3_STANDARD, heavy=hardware.LARGE_V3_HEAVY
            )
    with engine.connect() as c:
        history = jobs(c)
        prefs = Preferences(**db.preferences(c))
        logs = rows(c, "SELECT * FROM activity ORDER BY id DESC LIMIT 100")
    dirs = [DATA] if MODELS.is_relative_to(DATA) else [DATA, MODELS]
    usage = 0
    for folder in dirs:
        for p in folder.rglob("*"):
            try:
                if p.is_file():
                    usage += p.stat().st_size
            except FileNotFoundError:
                pass
    return dict(
        jobs=history,
        downloads=app.state.downloads.snapshot(),
        youtube=youtube.progress(),
        youtube_provider=guard.status(),
        preferences=prefs,
        models=inventory,
        logs=logs,
        hardware=hw,
        default_device=hardware.choose(
            hw,
            prefs.defaults.model,
            prefs.defaults.device,
            vad=prefs.defaults.vad,
            beam=prefs.defaults.beam,
            words=prefs.defaults.words,
        )[0],
        storage=str(DATA),
        model_dir=str(MODELS),
        usage=usage,
        disk=shutil.disk_usage(DATA).total,
        pid=os.getpid(),
        version="0.1.0",
    )


@app.post("/api/hardware")
def refresh():
    app.state.hardware = hardware.detect()
    return app.state.hardware


@app.put("/api/preferences")
def settings(request: Preferences):
    with engine.begin() as c:
        db.save_preferences(c, request.model_dump())
        db.prune(c)
        log(c, "Preferences updated.")
    return request


@app.post("/api/import")
def upload(file: UploadFile, options: str = Form(...)):
    try:
        opts = Options.model_validate_json(options).model_dump()
    except ValidationError as exc:
        raise ValueError("Invalid transcription settings.") from exc
    name = repair_filename(Path(file.filename or "").name)
    if not name or len(name) > 255:
        raise ValueError("Invalid file name.")
    return import_recording(name, audio.copy_source(file.file, name), opts)


@app.post("/api/import/onedrive")
def import_onedrive(request: LinkImport):
    return import_link(request, onedrive.download)


@app.post("/api/import/google-drive")
def import_google_drive(request: LinkImport):
    return import_link(request, google_drive.download)


@app.post("/api/import/youtube/preview")
def preview_youtube(request: LinkPreview):
    return youtube.preview(request.url)


@app.post("/api/import/youtube/discover")
def discover_captions(request: LinkPreview):
    return captions.inspect(request.url)[0]


@app.post("/api/import/youtube/captions")
def import_captions(request: CaptionImport):
    if not request.permitted:
        raise ValueError("Confirm that you have permission to save these captions.")
    with youtube.importing("Checking caption tracks"):
        return save_captions(*captions.retrieve(request, check_track))


def check_track(track):
    with engine.connect() as c:
        check_duplicate(c, "youtube:captions:" + track)


@app.post("/api/import/transcript")
def import_transcript(file: UploadFile):
    name = remote_media.safe_filename(file.filename or "")
    ext = Path(name).suffix.lower()
    data = file.file.read(transcript_file.LIMIT + 1)
    parts = transcript_file.parse(data, ext)
    digest = "transcript:" + ext + ":" + hashlib.sha256(data).hexdigest()
    return save_text(
        name, digest, max(p["end"] for p in parts), parts, {"file": ext}, time.time(), 0, "und"
    )


def save_captions(metadata, parts):
    digest = "youtube:captions:" + metadata["id"]
    duration = metadata["duration"] or parts[-1]["end"]
    title = metadata["title"].replace("/", "-").replace("\\", "-")
    name = (remote_media.safe_filename(title[:240]) or "YouTube captions") + ".json3"
    return save_text(
        name,
        digest,
        duration,
        parts,
        {"youtube": metadata},
        metadata["retrieved"],
        metadata["elapsed"],
        metadata["language"],
    )


def save_text(name, digest, duration, parts, origin, created, elapsed, language):
    rid = uuid.uuid4().hex
    with engine.begin() as c:
        c.exec_driver_sql("BEGIN IMMEDIATE")
        check_duplicate(c, digest)
        sql(
            c,
            """INSERT INTO recordings(id,name,hash,created,duration,size,metadata,ext)
               VALUES(:rid,:name,:digest,:now,:duration,0,:meta,:ext)""",
            rid=rid,
            name=name,
            digest=digest,
            now=created,
            duration=duration,
            meta=json.dumps(origin),
            ext=Path(name).suffix.lower(),
        )
        jid = sql(
            c,
            """INSERT INTO jobs(recording,options,status,created,elapsed,position,language)
               VALUES(:rid,:options,'completed',:now,:elapsed,:duration,:language)""",
            rid=rid,
            options=json.dumps({"language": language}),
            now=created,
            elapsed=elapsed,
            duration=duration,
            language=language,
        ).lastrowid
        c.exec_driver_sql(
            """INSERT INTO segments(job,sequence,start,end,original,text,words)
               VALUES(?,?,?,?,?,?,'[]')""",
            [(jid, i, p["start"], p["end"], p["text"], p["text"]) for i, p in enumerate(parts)],
        )
        log(c, f"Job {jid} imported {len(parts)} transcript segments.")
    return {"id": jid}


@app.post("/api/import/youtube")
def import_youtube(request: YouTubeImport):
    if not request.permitted:
        raise ValueError("Confirm that you have permission to download this audio.")
    with youtube.importing():
        return import_link(request, youtube.download)


def import_link(request, download, *, method="local"):
    if not models.installed(request.options.model):
        raise ValueError("Download the selected model in Model Manager first.")
    name, staged, *metadata = download(request.url)
    origin = {**metadata[0], "method": method} if metadata else None
    return import_recording(name, staged, request.options.model_dump(), origin)


@app.post("/api/import/youtube/batch")
def queue_youtube(request: YouTubeBatch):
    plan = request.options
    if plan.mode == "local" or (plan.mode == "smart" and plan.audio_permitted):
        if not plan.transcription or not models.installed(plan.transcription.model):
            raise ValueError("Choose an installed model for local transcription.")
    return {"added": app.state.downloads.submit(request)}


def import_queued_video(url, plan):
    local = plan.mode == "local"
    with youtube.importing("Checking audio" if local else "Checking caption tracks", wait=True):
        if not local:
            try:
                return save_captions(*captions.retrieve_batch(url, plan, check_track))
            except captions.NoCaptions:
                if plan.mode != "smart" or not plan.audio_permitted:
                    raise
        youtube._update("Checking audio")
        request = LinkImport(url=url, options=plan.transcription)
        return import_link(request, youtube.download, method=plan.mode)


def import_queued_link(provider, url, options):
    if isinstance(options, YouTubePlan):
        return import_queued_video(url, options)
    request = LinkImport(url=url, options=options)
    if provider == "YouTube":
        # Permission was checked for the entire batch before accepting any links.
        with youtube.importing(wait=True):
            return import_link(request, youtube.download)
    if provider == "Google Drive":
        return import_google_drive(request)
    return import_onedrive(request)


@app.post("/api/import/links/check")
def check_links(request: LinkList):
    return [item.public() for item in link_queue.inspect_links(request.links)]


@app.post("/api/import/links")
def queue_links(request: LinkBatch):
    if not models.installed(request.options.model):
        raise ValueError("Download the selected model in Model Manager first.")
    return {"added": app.state.downloads.submit(request)}


@app.post("/api/import/links/{item_id}/{action}")
def update_link(item_id: int, action: Literal["retry", "remove"]):
    app.state.downloads.change(item_id, retry=action == "retry")
    return {"ok": True}


def import_recording(name, staged, opts, youtube_metadata=None):
    rid = uuid.uuid4().hex
    tmp, digest = staged
    wav = AUDIO / f"{rid}.wav"
    original = AUDIO / f"{rid}.source{tmp.suffix}"
    success = False
    try:
        with engine.connect() as c:
            check_duplicate(c, digest)
        meta = audio.decode(tmp, wav)
        if youtube_metadata:
            meta["youtube"] = youtube_metadata
        with models.lock, engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            check_duplicate(c, digest)
            tmp.replace(original)
            sql(
                c,
                "INSERT INTO recordings VALUES(:id,:name,:hash,:t,:duration,:size,:meta,:ext)",
                id=rid,
                name=name,
                hash=digest,
                t=time.time(),
                duration=meta.pop("duration"),
                size=original.stat().st_size,
                meta=json.dumps(meta),
                ext=tmp.suffix,
            )
            jid = queue.enqueue(c, rid, opts)
        success = True
        queue.wake.set()
        return {"id": jid}
    finally:
        tmp.unlink(missing_ok=True)
        if not success:
            original.unlink(missing_ok=True)
            wav.unlink(missing_ok=True)


def check_duplicate(c, digest):
    existing = sql(c, "SELECT name FROM recordings WHERE hash=:hash", hash=digest).scalar()
    if existing:
        if digest.startswith(("youtube:captions:", "transcript:")):
            raise HTTPException(
                409, f"Already imported as {existing}. Open Transcripts to edit it."
            )
        raise HTTPException(
            409,
            f"Already imported as {repair_filename(existing)}. Open Recordings to run it again.",
        )


def get_job(c, jid):
    result = jobs(c, jid)
    if not result:
        raise HTTPException(404, "Job not found.")
    return result[0]


@app.post("/api/jobs/{jid}/cancel")
def cancel(jid: int):
    queue.cancel(jid)
    return {"ok": True}


@app.post("/api/jobs/{jid}/retry")
def retry(jid: int, options: Options | None = None):
    with models.lock, engine.begin() as c:
        job = get_job(c, jid)
        if not job["has_audio"]:
            raise HTTPException(409, "This transcript has no audio. Import authorized audio first.")
        new = queue.enqueue(
            c, job["recording"], options.model_dump() if options else job["options"]
        )
    queue.wake.set()
    return {"id": new}


@app.get("/api/jobs/{jid}")
def details(jid: int):
    with engine.connect() as c:
        job = get_job(c, jid)
        metadata = sql(
            c, "SELECT metadata FROM recordings WHERE id=:r", r=job["recording"]
        ).scalar()
        return dict(
            job=job,
            metadata=json.loads(metadata),
            segments=segments(c, jid),
            windows=db.signal_windows(c, jid) if job["status"] == "completed" else [],
        )


@app.get("/api/jobs/{jid}/audio")
def playback(jid: int, enhanced: bool = False):
    with engine.connect() as c:
        job = get_job(c, jid)
    if not job["has_audio"]:
        raise HTTPException(404, "This transcript has no audio.")
    if enhanced:
        if (
            job["status"] != "completed"
            or job["options"].get("enhancement") != "compare"
            or not enhanced_path(jid).is_file()
        ):
            raise HTTPException(404, "Enhanced audio unavailable.")
        return FileResponse(enhanced_path(jid), media_type="audio/wav")
    return FileResponse(AUDIO / (job["recording"] + ".wav"), media_type="audio/wav")


@app.put("/api/jobs/{jid}")
def edit(jid: int, body: Edit):
    with engine.begin() as c:
        if not sql(
            c,
            """UPDATE jobs SET version=version+1
                  WHERE id=:j AND version=:v AND status='completed'""",
            j=jid,
            v=body.version,
        ).rowcount:
            raise HTTPException(
                409, "Transcript changed elsewhere. Copy your edits before reloading."
            )
        for n, content in body.changes.items():
            if not sql(
                c, "UPDATE segments SET text=:t WHERE job=:j AND sequence=:n", t=content, j=jid, n=n
            ).rowcount:
                raise ValueError("Segment not found.")
        sql(
            c,
            "INSERT INTO revisions(job,created,changes) VALUES(:j,:t,:changes)",
            j=jid,
            t=time.time(),
            changes=body.model_dump_json(),
        )
    return {"version": body.version + 1}


@app.get("/api/jobs/{jid}/export/{fmt}")
def export(
    jid: int,
    fmt: Literal["txt", "json", "vtt", "srt", "csv", "md"],
    timestamps: bool = True,
    original: bool = False,
):
    with engine.connect() as c:
        job = get_job(c, jid)
        if job["status"] != "completed":
            raise HTTPException(409, "Wait for completion.")
        if job["ext"] == ".txt":
            if fmt in ("srt", "vtt"):
                raise ValueError("TXT files have no subtitle timestamps.")
            timestamps = False
        body = render(job, segments(c, jid), fmt, timestamps or fmt in ("srt", "vtt"), original)
        name = quote(Path(job["name"]).stem + "." + fmt)
        return Response(
            body,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"},
        )


@app.delete("/api/recordings/{rid}")
def delete_recording(rid: str, confirm: str):
    with models.lock, engine.begin() as c:
        c.exec_driver_sql("BEGIN IMMEDIATE")
        row = sql(c, "SELECT name,ext FROM recordings WHERE id=:r", r=rid).first()
        if not row or confirm != rid:
            raise ValueError("Recording confirmation required.")
        if sql(
            c, "SELECT 1 FROM jobs WHERE recording=:r AND status IN ('queued','processing')", r=rid
        ).scalar():
            raise ValueError("Cancel pending jobs before deleting.")
        remove_logs = db.preferences(c).get("delete_history", True)
        for jid in sql(c, "SELECT id FROM jobs WHERE recording=:r", r=rid).scalars():
            enhanced_path(jid).unlink(missing_ok=True)
            if remove_logs:
                sql(c, "DELETE FROM activity WHERE message LIKE :m", m=f"Job {jid} %")
        sql(c, "DELETE FROM recordings WHERE id=:r", r=rid)
        (AUDIO / (rid + ".wav")).unlink(missing_ok=True)
        (AUDIO / (rid + ".source" + row.ext)).unlink(missing_ok=True)
        log(c, "Recording and related transcripts deleted.")
    return {"ok": True}


@app.post("/api/models/{name}")
def download(name: str):
    if name not in models.CATALOG:
        raise HTTPException(404)
    models.start_download(name)
    with engine.begin() as c:
        log(c, f"Requested model {name}.")
    return {"ok": True}


@app.delete("/api/models/{name}")
def remove(name: str):
    if name not in models.CATALOG:
        raise HTTPException(404)
    with models.lock, engine.begin() as c:
        if any(
            j["status"] in ("queued", "processing") and j["options"].get("model") == name
            for j in jobs(c)
        ):
            raise ValueError("Model is in use.")
        models.remove(name)
        log(c, f"Removed model {name}.")
    return {"ok": True}


app.mount("/", StaticFiles(directory=ROOT / "frontend" / "dist", html=True, check_dir=False))
