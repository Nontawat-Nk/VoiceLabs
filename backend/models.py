import hashlib
import json
import shutil
import threading
import urllib.request
from pathlib import Path

from . import MODELS

CATALOG = json.loads(Path(__file__).with_name("catalog.json").read_text())
# Approximate working memory in MiB, allowing room for decoding and beam search.
MEMORY = {"tiny": 900, "base": 1200, "small": 2000, "medium": 4300, "large-v3": 6800, "turbo": 2250}
lock = threading.RLock()
progress = {}
errors = {}


def installed(name):
    return all(
        (MODELS / name / f).is_file() and (MODELS / name / f).stat().st_size == size
        for f, (size, _) in CATALOG[name]["files"].items()
    )


def inventory():
    with lock:
        return [
            dict(
                name=m,
                ready=installed(m),
                memory=MEMORY[m],
                size=sum(x[0] for x in spec["files"].values()),
                local=sum(p.stat().st_size for p in (MODELS / m).glob("*") if p.is_file()),
                downloaded=progress.get(m),
                error=errors.get(m),
            )
            for m, spec in CATALOG.items()
        ]


def download(name):
    spec = CATALOG[name]
    dst = MODELS / name
    dst.mkdir(exist_ok=True)
    done = 0
    for file, (size, digest) in spec["files"].items():
        path = dst / file
        temp = path.with_suffix(".part")
        if shutil.disk_usage(dst).free < size:
            raise OSError("Insufficient disk space")
        checksum = (
            hashlib.sha256() if len(digest) == 64 else hashlib.sha1(f"blob {size}\0".encode())
        )
        url = f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{file}"
        try:
            with urllib.request.urlopen(url, timeout=60) as response, temp.open("wb") as stream:
                while chunk := response.read(512 * 1024):
                    checksum.update(chunk)
                    stream.write(chunk)
                    done += len(chunk)
                    progress[name] = done
            if temp.stat().st_size != size or checksum.hexdigest() != digest:
                raise ValueError(f"Integrity check failed for {file}")
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def run_download(name):
    try:
        download(name)
    except Exception as exc:
        errors[name] = str(exc)[:250]
    finally:
        progress.pop(name, None)


def start_download(name):
    with lock:
        if name in progress or installed(name):
            return
        errors.pop(name, None)
        progress[name] = 0
        threading.Thread(target=run_download, args=(name,), daemon=True).start()


def remove(name):
    with lock:
        if name in progress:
            raise ValueError("Download in progress")
        for file in CATALOG[name]["files"]:
            (MODELS / name / file).unlink(missing_ok=True)
        errors.pop(name, None)


if __name__ == "__main__":
    import sys

    for model in sys.argv[1:]:
        if not installed(model):
            download(model)
        print(model, "ready")
