import av
import numpy as np
import pytest

from backend import audio


@pytest.mark.parametrize(
    "ext,container,codec",
    [
        ("aac", "adts", "aac"),
        ("mp3", "mp3", "libmp3lame"),
        ("ogg", "ogg", "libopus"),
        ("m4a", "mp4", "alac"),
        ("mov", "mov", "aac"),
        ("mp4", "mp4", "aac"),
        ("flac", "flac", "flac"),
        ("wav", "wav", "pcm_s16le"),
    ],
)
def test_audio_formats(tmp_path, ext, container, codec):
    path = tmp_path / ("บันทึก เสียง." + ext)
    with av.open(str(path), "w", format=container) as output:
        stream = output.add_stream(codec, rate=48000)
        stream.layout = "mono"
        samples = np.sin(440 * np.arange(48000) * np.pi / 24000)
        frame = av.AudioFrame.from_ndarray(
            (samples * 16384).astype("int16")[None, :], format="s16", layout="mono"
        )
        frame.sample_rate = 48000
        output.mux(stream.encode(frame))
        output.mux(stream.encode(None))
    original = path.read_bytes()
    info = audio.decode(path, tmp_path / "decoded.wav")
    assert info["duration"] == pytest.approx(1, abs=0.06)
    assert max(info["peaks"]) > 0.3
    assert path.read_bytes() == original
