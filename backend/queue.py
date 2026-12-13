import json
import logging
import subprocess
import sys
import threading
import time

from . import ROOT, hardware, models
from .db import engine, jobs, log, prune, sql
from .signal_tools import enhanced_path

wake = threading.Event()
stopping = threading.Event()
active = {}
mutex = threading.RLock()


def enqueue(c, recording, options):
    if not models.installed(options["model"]):
        raise ValueError("Download the selected model in Model Manager first.")
    jid = sql(
        c,
        """INSERT INTO jobs(recording, options, status, created)
                  VALUES(:rec,:options,'queued',:now)""",
        rec=recording,
        options=json.dumps(options),
        now=time.time(),
    ).lastrowid
    log(c, f"Job {jid} queued with {options['model']}.")
    return jid


def recover():
    with engine.begin() as c:
        for jid in sql(c, "SELECT id FROM jobs WHERE status != 'completed'").scalars():
            enhanced_path(jid, True).unlink(missing_ok=True)
            enhanced_path(jid).unlink(missing_ok=True)
        count = sql(
            c, "UPDATE jobs SET status='queued', position=0, started=NULL WHERE status='processing'"
        ).rowcount
        if count:
            log(c, f"Restarted {count} interrupted job(s).")
        prune(c)


def claim():
    with engine.begin() as c:
        jid = sql(
            c,
            """UPDATE jobs SET status='processing',started=:now WHERE id=(
                    SELECT id FROM jobs WHERE status='queued' ORDER BY id LIMIT 1)
                    RETURNING id""",
            now=time.time(),
        ).scalar()
        if jid:
            return jobs(c, jid)[0]


def cancel(jid):
    with mutex, engine.begin() as c:
        if not sql(
            c,
            """UPDATE jobs SET status='cancelled',elapsed=coalesce(:now-started,0)
                       WHERE id=:j AND status IN ('queued','processing')""",
            j=jid,
            now=time.time(),
        ).rowcount:
            raise ValueError("The job is no longer pending.")
        if jid in active:
            active[jid].kill()
        log(c, f"Job {jid} cancelled.")


def complete(job, parts):
    with engine.begin() as c:
        jid = job["id"]
        if not sql(
            c,
            """UPDATE jobs SET status='completed',position=:duration,elapsed=:now-started
                       WHERE id=:j AND status='processing'""",
            j=jid,
            duration=job["duration"],
            now=time.time(),
        ).rowcount:
            return
        if job["options"].get("enhancement") == "compare":
            enhanced_path(jid, True).replace(enhanced_path(jid))
        log(c, f"Job {jid} completed with {parts} segments.")


def run_child(job, device, compute, note):
    jid = job["id"]
    with mutex:
        with engine.begin() as c:
            if (
                stopping.is_set()
                or not sql(
                    c,
                    """UPDATE jobs SET device=:device,compute=:compute,
                position=0,note=:note,language=NULL WHERE id=:j AND status='processing'""",
                    device=device,
                    compute=compute,
                    note=note,
                    j=jid,
                ).rowcount
            ):
                return
            sql(c, "DELETE FROM segments WHERE job=:j", j=jid)
            sql(c, "DELETE FROM signal_windows WHERE job=:j", j=jid)
            if note:
                log(c, f"Job {jid} • {note}")
        child = subprocess.Popen(
            [sys.executable, "-m", "backend.inference"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        active[jid] = child
    parts = 0
    done = False
    error = None
    try:
        child.stdin.write(
            json.dumps(
                dict(
                    job=jid,
                    audio=job["recording"],
                    options=job["options"],
                    device=device,
                    compute=compute,
                )
            )
        )
        child.stdin.close()
        for line in child.stdout:
            msg = json.loads(line)
            if "windows" in msg:
                with engine.begin() as c:
                    c.exec_driver_sql(
                        "INSERT INTO signal_windows VALUES(?,?,?)",
                        [(jid, w["start"], json.dumps(w)) for w in msg["windows"]],
                    )
                continue
            if "segment" in msg:
                msg["position"] = msg["segment"]["end"]
            if "position" in msg or "language" in msg:
                with engine.begin() as c:
                    if "segment" in msg:
                        part = msg["segment"]
                        sql(
                            c,
                            """INSERT INTO segments(job,sequence,start,end,original,text,words,comparison)
                               VALUES(:j,:n,:start,:end,:text,:text,:words,:comparison)""",
                            j=jid,
                            n=parts,
                            start=part["start"],
                            end=part["end"],
                            text=part["text"],
                            words=json.dumps(part["words"], ensure_ascii=False),
                            comparison=json.dumps(part["comparison"], ensure_ascii=False)
                            if part.get("comparison")
                            else None,
                        )
                        parts += 1
                    sql(
                        c,
                        """UPDATE jobs SET position=coalesce(:pos,position),
                            language=coalesce(language,:lang) WHERE id=:j AND status='processing'""",
                        j=jid,
                        pos=msg.get("position"),
                        lang=msg.get("language"),
                    )
            done |= msg.get("done", False)
            error = msg.get("error", error)
        if child.wait() or not done:
            raise RuntimeError(
                error
                or f"Inference process exited ({child.returncode}). Check runtime libraries and memory."
            )
        return parts
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdout.close()
        with mutex:
            active.pop(jid, None)


def process(job):
    try:
        _process(job)
    finally:
        if "id" in job:
            enhanced_path(job["id"], True).unlink(missing_ok=True)


def _process(job):
    options = job["options"]
    hw = hardware.detect()
    choice = hardware.plan(
        hw,
        options["model"],
        options["device"],
        vad=options.get("vad", True),
        beam=options.get("beam", 5),
        words=options.get("words", False),
    )
    # Keep the user's requested device intact for history, retries and CPU fallback.
    original = dict(job, options=dict(options, threads=min(6, hw["cores"])))
    attempt = original
    if choice.low_vram:
        attempt = dict(original, options=dict(original["options"], device="cuda_low"))
    try:
        parts = run_child(attempt, choice.device, choice.compute, choice.note)
    except (OSError, RuntimeError, ValueError) as exc:
        if choice.device != "cuda":
            raise
        _, kind = hardware.choose(hw, options["model"], "cpu")
        note = (
            f"CUDA failed ({choice.compute}, {hw['free']} MiB free at start). "
            f"Retrying on CPU. {str(exc)[:300]}"
        )
        parts = run_child(original, "cpu", kind, note)
    if parts is not None:
        complete(job, parts)


def dispatch():
    while not stopping.is_set():
        try:
            job = claim()
            if not job:
                wake.wait(1)
                wake.clear()
                continue
            try:
                process(job)
            except Exception as exc:
                if stopping.is_set():
                    return
                with engine.begin() as c:
                    if sql(
                        c,
                        """UPDATE jobs SET status='failed',error=:error,elapsed=:now-started
                           WHERE id=:j AND status='processing'""",
                        error=str(exc)[:500],
                        now=time.time(),
                        j=job["id"],
                    ).rowcount:
                        log(c, f"Job {job['id']} failed. {str(exc)[:250]}")
        except Exception:
            logging.exception("Dispatcher failed")
            stopping.wait(2)


def start():
    stopping.clear()
    recover()
    worker = threading.Thread(target=dispatch, daemon=True)
    worker.start()
    return worker


def stop(worker):
    stopping.set()
    wake.set()
    with mutex:
        for child in active.values():
            child.kill()
    worker.join(10)
