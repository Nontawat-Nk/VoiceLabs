import hashlib
import shutil
import tempfile
import wave
from pathlib import Path

import av
import numpy as np

from . import AUDIO

FORMATS = {
    "m4a": "mov",
    "mp4": "mov",
    "mov": "mov",
    "mp3": "mp3",
    "wav": "wav",
    "aac": "aac",
    "flac": "flac",
    "ogg": "ogg",
    "webm": "matroska",
}


def copy_source(source, filename):
    return stage_source(iter(lambda: source.read(1024 * 1024), b""), filename)


def stage_source(chunks, filename):
    ext = Path(filename).suffix.lower()[1:]
    if ext not in FORMATS:
        raise ValueError("Choose an M4A, MP3, WAV, AAC, FLAC, OGG, MP4, MOV or WebM file.")
    digest = hashlib.sha256()
    tmp = tempfile.NamedTemporaryFile(dir=AUDIO, delete=False, suffix="." + ext)
    try:
        with tmp:
            for chunk in chunks:
                digest.update(chunk)
                tmp.write(chunk)
        return Path(tmp.name), digest.hexdigest()
    except Exception:
        Path(tmp.name).unlink(missing_ok=True)
        raise


def decode(src, dst):
    """Force an audio container and disable external protocol requests."""
    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    peaks = []
    frames = 0
    try:
        with (
            src.open("rb") as stream,
            av.open(
                stream, format=FORMATS[src.suffix[1:]], options={"protocol_whitelist": "pipe"}
            ) as media,
            wave.open(str(dst), "wb") as out,
        ):
            if not media.streams.audio:
                raise ValueError("No audio track found.")
            track = media.streams.audio[0]
            metadata = dict(
                codec=track.codec_context.name, rate=track.rate, channels=track.channels
            )
            out.setparams((1, 2, 16000, 0, "NONE", ""))
            for packet in media.demux(track):
                for frame in packet.decode():
                    for chunk in resampler.resample(frame):
                        buf = chunk.to_ndarray()
                        frames += chunk.samples
                        out.writeframesraw(buf.tobytes())
                        peaks.append(float(np.max(np.abs(buf.astype("float32")))) / 32768)
                if frames > 16000 * 36000 or (
                    frames % 160000 < 2048 and shutil.disk_usage(AUDIO).free < 128 * 1024**2
                ):
                    raise ValueError("Audio exceeds 10 hours or available storage.")
            for chunk in resampler.resample(None):
                frames += chunk.samples
                out.writeframesraw(chunk.to_ndarray().tobytes())
            if frames < 1600 or not peaks:
                raise ValueError("Audio is empty or shorter than 100 ms.")
    except av.FFmpegError as exc:
        raise ValueError("Invalid or unsupported audio stream.") from exc
    bars = [round(float(max(part)), 4) for part in np.array_split(peaks, min(220, len(peaks)))]
    return dict(**metadata, duration=frames / 16000, peaks=bars)
