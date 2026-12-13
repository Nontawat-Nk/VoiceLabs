"""Child process. JSON lines are the only communication channel to the dispatcher."""

import json
import re
import sys
import wave
from contextlib import ExitStack
from pathlib import Path

import numpy as np

from . import AUDIO, MODELS
from .signal_tools import RATE, analyze, enhanced_path


def emit(**event):
    print(json.dumps(event, ensure_ascii=True), flush=True)


def chunks(source):
    # Bound memory on long meetings. Prefer a low-energy boundary in the last 5 s.
    with wave.open(str(source), "rb") as track:
        while track.tell() < track.getnframes():
            start = track.tell()
            samples = np.frombuffer(track.readframes(600 * 16000), dtype="<i2")
            if track.tell() < track.getnframes():
                tail = samples[-80000:].astype("float32").reshape(-1, 1600)
                end = len(samples) - 80000 + int(np.argmin((tail * tail).mean(axis=1))) * 1600 + 800
                samples = samples[:end]
                track.setpos(start + end)
            yield start / 16000, samples.astype("float32") / 32768


def reliability(parts):
    """Compare decoded evidence, not a calibrated probability of correctness."""
    if not parts:
        return None
    weights = [max(0.01, p.end - p.start) for p in parts]
    logp = float(np.average([p.avg_logprob for p in parts], weights=weights))
    silence = float(np.average([p.no_speech_prob for p in parts], weights=weights))
    content = "".join(p.text for p in parts).replace(" ", "")
    repeat = bool(re.search(r"(.{2,25})\1{3,}", content))
    return dict(
        logp=round(logp, 3),
        silence=round(silence, 3),
        repeated=repeat,
        uncertain=logp < -0.85 or silence > 0.55 or repeat,
    )


def retry_segment(model, audio, args, lang, baseline):
    # Keep each retry aligned to the source interval even when Whisper changes
    # its internal segment boundaries. Never merge a candidate into the original.
    config = dict(
        args,
        language=lang,
        vad_filter=False,
        word_timestamps=False,
        condition_on_previous_text=False,
    )
    raw, _ = model.transcribe(audio, **config)
    parts = [p for p in raw if p.text.strip()]
    candidate = "".join(p.text for p in parts).strip()
    after = reliability(parts)
    prefer = bool(
        after
        and baseline
        and not after["uncertain"]
        and after["logp"] > baseline["logp"] + 0.15
        and 0.5 <= len(candidate) / max(1, len(baseline["text"])) <= 2
    )
    return dict(text=candidate, metrics=after, prefer=prefer)


def recognize(model, engine, audio, processed, windows, offset, args, extra, compare):
    results, info = engine.transcribe(audio, **args, **extra)
    if info.duration_after_vad:
        emit(language=info.language)
    end = offset + len(audio) / RATE
    last = offset

    def candidate(t0, t1, base):
        a, b = round((t0 - offset) * RATE), round((t1 - offset) * RATE)
        if not compare or b - a < RATE * 0.25 or np.array_equal(audio[a:b], processed[a:b]):
            return None
        return retry_segment(model, processed[a:b], args, info.language, base)

    def missing(t0, t1):
        # Offer speech that the baseline skipped as a blank, editable interval.
        # A reviewer must explicitly accept it before it enters any export.
        if not compare or t1 - t0 < 0.8:
            return
        ranges = []
        for w in windows:
            a, b = max(t0, w["start"]), min(t1, w["end"])
            if b <= a or not w["changed"] or w["vad"] < 0.65:
                continue
            if ranges and a - ranges[-1][1] < 0.3 and b - ranges[-1][0] < 25:
                ranges[-1][1] = b
            else:
                ranges.append([a, b])
        for a, b in ranges:
            if b - a < 0.8:
                continue
            retry = candidate(a, b, None)
            if retry and retry["text"]:
                emit(
                    segment=dict(
                        start=a, end=b, text="", words=[], comparison=dict(source=None, retry=retry)
                    )
                )

    for segment in results:
        t0 = max(last, offset + segment.start)
        t1 = min(end, offset + segment.end)
        if t1 - t0 < 0.001 or not segment.text.strip():
            continue
        missing(last, t0)
        words = [
            dict(start=w.start + offset, end=w.end + offset, text=w.word)
            for w in segment.words or []
        ]
        text = segment.text.strip()
        comparison = None
        if windows:
            source = reliability([segment])
            retry = candidate(t0, t1, dict(**source, text=text))
            comparison = dict(source=source, retry=retry)
        emit(segment=dict(start=t0, end=t1, text=text, words=words, comparison=comparison))
        last = t1
    missing(last, end)
    emit(position=end)


def transcribe(path: Path, options, device, compute, job):
    from faster_whisper import BatchedInferencePipeline, WhisperModel

    model = WhisperModel(
        str(MODELS / options["model"]),
        device=device,
        compute_type=compute,
        local_files_only=True,
        cpu_threads=options.get("threads", 4),
    )
    lang = options["language"]
    compact_large = (
        options["model"] == "large-v3"
        and options["device"] == "cuda_low"
        and compute == "int8_float16"
    )
    batch = (
        device == "cuda"
        and options["vad"]
        and (compact_large or options["model"] in ("tiny", "base", "small", "turbo"))
    )
    extra = {}
    engine = model
    if batch:
        engine = BatchedInferencePipeline(model=model)
        extra = dict(
            batch_size=1
            if options["device"] == "cuda_low"
            else max(1, min(4, 12 // options["beam"])),
            without_timestamps=False,
            chunk_length=17 if compact_large or lang in ("th", "mixed", "auto") else 25,
        )
    args = dict(
        task="transcribe",
        language=lang if lang in ("th", "en") else None,
        multilingual=lang == "mixed",
        beam_size=options["beam"],
        initial_prompt=options["prompt"] or None,
        hotwords=options["hints"] or None,
        word_timestamps=options["words"],
        vad_filter=options["vad"],
        no_repeat_ngram_size=10,
        repetition_penalty=1.03,
        vad_parameters={
            "min_silence_duration_ms": options["silence"],
            "threshold": options.get("threshold", 0.35),
        },
    )
    mode = options.get("enhancement", "off")
    compare = mode == "compare"
    with ExitStack() as stack:
        if compare:
            writer = stack.enter_context(wave.open(str(enhanced_path(job, True)), "wb"))
            writer.setparams((1, 2, RATE, 0, "NONE", ""))
        for offset, audio in chunks(path):
            windows, processed = [], audio
            if mode != "off":
                windows, processed = analyze(audio, offset, compare)
                emit(windows=windows)
            if compare:
                pcm = np.rint(processed * 32768).clip(-32768, 32767).astype("<i2")
                writer.writeframesraw(pcm.tobytes())
                processed = pcm.astype("float32") / 32768
            recognize(model, engine, audio, processed, windows, offset, args, extra, compare)


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        transcribe(
            AUDIO / (request["audio"] + ".wav"),
            request["options"],
            request["device"],
            request["compute"],
            request["job"],
        )
        emit(done=True)
    except Exception as error:
        emit(error=str(error) or type(error).__name__)
        sys.exit(1)
