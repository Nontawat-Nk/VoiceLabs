import json
import tempfile
import wave
from pathlib import Path

import av

from . import DATA, MODELS, audio, db, hardware


def verify():
    db.migrate()
    for codec in ("aac", "alac", "mp3", "flac", "vorbis", "opus", "pcm_s16le"):
        av.Codec(codec, "r")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "sample.wav"
        with wave.open(str(src), "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", ""))
            stream.writeframes(bytes(16000))
        if audio.decode(src, src.with_name("copy.wav"))["duration"] != 0.5:
            raise RuntimeError("Audio decoder verification failed")
    print(DATA, MODELS)
    print(json.dumps(hardware.detect(), indent=2))


if __name__ == "__main__":
    verify()
