import os
import threading

import uvicorn

from . import ROOT

stop_file = ROOT / f".voicelab-stop-{os.getpid()}"


def monitor(server):
    while not server.should_exit:
        if stop_file.exists():
            server.should_exit = True
            break
        threading.Event().wait(0.4)


if __name__ == "__main__":
    stop_file.unlink(missing_ok=True)
    server = uvicorn.Server(
        uvicorn.Config(
            "backend.app:app", host="127.0.0.1", port=18764, proxy_headers=False, access_log=False
        )
    )
    # Reserve the port before recovering jobs. Never run two dispatchers.
    sock = server.config.bind_socket()
    threading.Thread(target=monitor, args=(server,), daemon=True).start()
    try:
        server.run(sockets=[sock])
    finally:
        stop_file.unlink(missing_ok=True)
