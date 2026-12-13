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
    db,
    google_drive,
    hardware,
    link_queue,
    models,
    onedrive,
    queue,
    youtube,
)
from .db import engine, jobs, log, rows, segments, sql
from .export import render
from .schema import (
    Edit,
    LinkBatch,
    LinkImport,
    LinkList,
    LinkPreview,
    Options,
    Preferences,
    YouTubeImport,
)
from .signal_tools import enhanced_path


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
    return JSONResponse({"detail": str(exc)}, 400)


@app.get("/api/health")
def health():
    return dict(app="VoiceLab", version="0.1.0", pid=os.getpid())


@app.get("/api/state")
def state():
    inventory = models.inventory()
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
        preferences=prefs,
        models=inventory,
        logs=logs,
        hardware=app.state.hardware,
        default_device=hardware.choose(
            app.state.hardware, prefs.defaults.model, prefs.defaults.device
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
    name = Path(file.filename or "").name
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


@app.post("/api/import/youtube")
def import_youtube(request: YouTubeImport):
    if not request.permitted:
        raise ValueError("Confirm that you have permission to download this audio.")
    with youtube.importing():
        return import_link(request, youtube.download)


def import_link(request, download):
    if not models.installed(request.options.model):
        raise ValueError("Download the selected model in Model Manager first.")
    name, staged = download(request.url)
    return import_recording(name, staged, request.options.model_dump())


def import_queued_link(provider, url, options):
    request = LinkImport(url=url, options=options)
    if provider == "YouTube":
        # Permission was checked for the entire batch before accepting any links.
        with youtube.importing():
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


def import_recording(name, staged, opts):
    rid = uuid.uuid4().hex
    tmp, digest = staged
    wav = AUDIO / f"{rid}.wav"
    original = AUDIO / f"{rid}.source{tmp.suffix}"
    success = False
    try:
        with engine.connect() as c:
            check_duplicate(c, digest)
        meta = audio.decode(tmp, wav)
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
        raise HTTPException(
            409, f"Already imported as {existing}. Open Recordings to run it again."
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
            j["options"]["model"] == name and j["status"] in ("queued", "processing")
            for j in jobs(c)
        ):
            raise ValueError("Model is in use.")
        models.remove(name)
        log(c, f"Removed model {name}.")
    return {"ok": True}


app.mount("/", StaticFiles(directory=ROOT / "frontend" / "dist", html=True, check_dir=False))
