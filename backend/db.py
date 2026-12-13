import json
import time
from pathlib import Path

from sqlalchemy import URL, create_engine, event, text

from . import DATA
from .filenames import repair_filename

engine = create_engine(
    URL.create("sqlite", database=str(DATA / "voicelab.db")),
    connect_args={"check_same_thread": False, "timeout": 15},
)


@event.listens_for(engine, "connect")
def configure(connection, _):
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=WAL")


def migrate():
    with engine.begin() as c:
        version = c.exec_driver_sql("PRAGMA user_version").scalar()
        for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
            if int(path.stem) > version:
                c.exec_driver_sql("BEGIN IMMEDIATE")
                for statement in path.read_text().split(";"):
                    if statement.strip():
                        c.exec_driver_sql(statement)
                c.exec_driver_sql(f"PRAGMA user_version={int(path.stem)}")
                c.exec_driver_sql("COMMIT")


def sql(c, query, **params):
    return c.execute(text(query), params)


def rows(c, query, **params):
    return [dict(r) for r in sql(c, query, **params).mappings()]


def log(c, message):
    sql(
        c,
        "INSERT INTO activity(created,message) VALUES(:now,:message)",
        now=time.time(),
        message=message,
    )


def preferences(c):
    return {r["key"]: json.loads(r["value"]) for r in rows(c, "SELECT * FROM preferences")}


def save_preferences(c, values):
    for key, value in values.items():
        sql(
            c,
            "INSERT OR REPLACE INTO preferences(key,value) VALUES(:key,:value)",
            key=key,
            value=json.dumps(value),
        )


def prune(c):
    prefs = preferences(c)
    for key, table in [("log_days", "activity"), ("revision_days", "revisions")]:
        days = prefs.get(key, 30)
        if days:
            sql(
                c, f"DELETE FROM {table} WHERE created < :cutoff", cutoff=time.time() - days * 86400
            )


def jobs(c, job=None):
    data = rows(
        c,
        """SELECT j.*,r.name,r.duration,r.size,r.created AS imported,r.ext,
                    json_extract(r.metadata,'$.youtube') AS youtube
                    FROM jobs j JOIN recordings r ON r.id=j.recording
                    WHERE :job IS NULL OR j.id=:job ORDER BY j.id DESC""",
        job=job,
    )
    for item in data:
        item["name"] = repair_filename(item["name"])
        item["options"] = json.loads(item["options"])
        item["has_audio"] = item["ext"] not in (".json3", ".txt", ".srt", ".vtt")
        if item["status"] == "processing":
            item["elapsed"] = max(0, time.time() - item["started"])
        origin = item.pop("youtube")
        if origin:
            origin = json.loads(origin)
            origin.update(
                language=item["language"],
                elapsed=item["elapsed"],
                model=item["options"].get("model"),
            )
        item["provenance"] = origin
    return data


def segments(c, job):
    data = rows(c, "SELECT * FROM segments WHERE job=:job ORDER BY sequence", job=job)
    for s in data:
        s["words"] = json.loads(s["words"])
        if s["comparison"]:
            s["comparison"] = json.loads(s["comparison"])
    return data


def signal_windows(c, job):
    return [
        json.loads(item)
        for item in sql(
            c, "SELECT metrics FROM signal_windows WHERE job=:j ORDER BY start", j=job
        ).scalars()
    ]
