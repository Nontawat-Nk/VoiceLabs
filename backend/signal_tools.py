"""Local speech diagnostics and conservative, sample-aligned signal processing."""

from pathlib import Path

import numpy as np

from . import AUDIO

RATE = 16_000
FRAME = 512  # Silero v6 uses 32 ms frames.
STEP = 32  # 1.024 seconds per displayed measurement.
CHANGED = {"weak", "noisy", "weak_noisy"}


def enhanced_path(job: int, temporary=False) -> Path:
    return AUDIO / f"enhanced-{job}.{'part' if temporary else 'wav'}"


def db(value):
    return 20 * np.log10(np.maximum(value, 1e-5))


def rms(frames):
    return np.sqrt(np.mean(frames * frames, axis=-1))


def speech_probabilities(frames, levels):
    from faster_whisper.vad import get_vad_model

    # Only lift the detector input. The analysis itself uses the original levels.
    # A smooth envelope avoids making frame boundaries sound like transients.
    probe = frames.copy()
    envelope = np.repeat(np.maximum.reduceat(levels, np.arange(0, len(levels), STEP)), STEP)
    factors = np.clip(0.06 / np.maximum(envelope[: len(frames)], 1e-5), 1, 32)
    probe *= factors[:, None]
    blend = np.linspace(0, 1, FRAME, dtype="float32")
    for i in np.flatnonzero(np.diff(factors)):
        probe[i] = frames[i] * (factors[i] + blend * (factors[i + 1] - factors[i]))
    return get_vad_model()(np.clip(probe.ravel(), -1, 1)).reshape(-1)


def denoise(audio, noise):
    """Overlap-add spectral attenuation using nearby non-speech frames."""
    hop = FRAME // 2
    window = np.sqrt(np.hanning(FRAME + 1)[:-1]).astype("float32")
    padded = np.pad(audio, (hop, hop))
    frames = np.lib.stride_tricks.sliding_window_view(padded, FRAME)[::hop]
    spec = np.fft.rfft(frames * window)
    power = np.abs(spec) ** 2
    profile = np.mean(np.abs(np.fft.rfft(noise * window)) ** 2, axis=0)
    gain = np.clip(1 - 1.1 * profile / (power + 1e-10), 0.35, 1)
    # Smooth in time and frequency to avoid isolated narrow-band changes.
    for axis in (0, 1):
        gain = (2 * gain + np.roll(gain, 1, axis) + np.roll(gain, -1, axis)) / 4
    restored = np.fft.irfft(spec * gain, n=FRAME) * window
    out = np.zeros_like(padded)
    for i, frame in enumerate(restored):
        out[i * hop : i * hop + FRAME] += frame
    return out[hop:-hop]


def analyze(audio, offset=0.0, enhance=True):
    """Return time-indexed measurements and an equally long playback signal."""
    pad = (-len(audio)) % FRAME
    frames = np.pad(audio, (0, pad)).reshape(-1, FRAME)
    levels = rms(frames)
    prob = speech_probabilities(frames, levels)
    speech = (prob >= 0.30) & (levels > 0.0001)
    # Exclude speech edges from the noise reference.
    quiet = (prob < 0.08) & (np.convolve(np.pad(speech, 3), np.ones(7), mode="valid") == 0)
    target = float(np.percentile(db(levels[speech]), 80)) if speech.any() else -30
    result = frames.copy()
    gains = np.ones(len(frames), dtype="float32")
    windows = []
    for i in range(0, len(frames), STEP):
        j = min(i + STEP, len(frames))
        src = frames[i:j].ravel()
        voiced = speech[i:j]
        active = int(voiced.sum()) >= min(4, j - i)
        measure = levels[i:j][voiced] if active else levels[i:j]
        level = float(db(rms(measure)))
        nearby = np.arange(max(i - 6 * STEP, 0), min(j + 6 * STEP, len(frames)))
        noise_ids = nearby[quiet[nearby]]
        floor = snr = None
        if len(noise_ids) >= 7:
            floor = float(db(np.median(levels[noise_ids])))
            if active:
                snr = float(10 * np.log10(max(0.1, 10 ** ((level - floor) / 10) - 1)))
        clipped = np.count_nonzero(np.abs(src) >= 0.998) >= 3
        weak = level < -34 or (level < -25 and level < target - 12)
        noisy = snr is not None and snr < 14
        if clipped:
            kind = "clipped"
        elif not active:
            kind = "pause"
        elif noisy:
            kind = "weak_noisy" if weak else "noisy"
        else:
            kind = "weak" if weak else "clear"

        gain = 0.0
        if enhance and kind in CHANGED:
            y = src
            if noisy:
                y = denoise(src, frames[noise_ids])
            if weak:
                gain = min(9 if noisy else 18, -23 - level)
                # Reserve headroom and keep impulses from overloading the output.
                gain = max(0.0, min(gain, float(-1 - db(np.max(np.abs(y))))))
            # Blend changes inside speech only. Never alter adjacent clean windows.
            mask = np.convolve(np.pad(voiced, 2), np.ones(5), mode="valid") > 0
            centers = (np.arange(len(mask)) + 0.5) * FRAME
            mix = np.interp(np.arange(len(src)), np.r_[0, centers, len(src) - 1], np.r_[0, mask, 0])
            result[i:j] = (src + mix * (y - src)).reshape(-1, FRAME)
            gains[i:j] = np.where(mask, 10 ** (gain / 20), 1)
        windows.append(
            dict(
                start=offset + i * FRAME / RATE,
                end=offset + min(len(audio), j * FRAME) / RATE,
                kind=kind,
                level=round(level, 1),
                floor=None if floor is None else round(floor, 1),
                snr=None if snr is None else round(snr, 1),
                vad=round(float(prob[i:j].max()), 3),
                gain=round(gain, 1),
            )
        )
    # Smooth adjacent active gains without dipping to unity at every window.
    # Leave every sample outside the requested gain mask untouched.
    detail = max(1, int(np.ceil(220 / len(windows))))
    boundaries = np.ones(len(gains) + 1, dtype="float32")
    adjacent = (gains[1:] > 1) & (gains[:-1] > 1)
    boundaries[1:-1] = np.where(adjacent, (gains[1:] + gains[:-1]) / 2, 1)
    for n, w in enumerate(windows):
        i = n * STEP
        j = min(i + STEP, len(frames))
        out = result[i:j]
        if gains[i:j].max() > 1:
            edges = np.empty(2 * (j - i) + 1)
            edges[::2] = boundaries[i : j + 1]
            edges[1::2] = gains[i:j]
            ramp = np.interp(np.arange(out.size), np.arange(len(edges)) * FRAME / 2, edges)
            out *= ramp.reshape(-1, FRAME)
            np.clip(out, -0.999, 0.999, out=out)
        valid = min(out.size, len(audio) - i * FRAME)
        w["changed"] = bool(np.any(out != frames[i:j]))
        if enhance:
            # Both tracks share the same sample bins, including the last partial one.
            bins = max(1, round(detail * valid / (FRAME * STEP)))
            points = np.linspace(0, valid, bins, endpoint=False, dtype=int)
            for key, track in (("dry", frames[i:j]), ("wet", out)):
                wave = np.abs(track.ravel()[:valid])
                w[key] = np.maximum.reduceat(wave, points).astype(float).round(4).tolist()
    return windows, result.ravel()[: len(audio)]
