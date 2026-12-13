# VoiceLab 0.1.0
One loopback FastAPI process serves the built React client and JSON API. SQLite holds history, settings, jobs and editable segments. A separate data directory holds immutable copies, playback audio and models. A serial dispatcher runs a fresh inference process per job, isolating native CUDA failures and releasing memory on cancel. PyAV decodes audio locally. Faster Whisper consumes 16 kHz mono audio. Only explicit Model Manager actions contact the model host.

Extension points are the ingestion service, the job boundary, the timed transcript representation and the REST API. Future folder watchers and Shortcuts can call import. Future speaker and local LLM processors can read completed snapshots and persist separate annotations. Search and NEXUS can consume versioned exports.

## Boundaries

- The server reserves 127.0.0.1 port 18764 before recovering jobs. Host and Origin checks and the X-VoiceLab header restrict browser writes. The API is intended for a trusted single-user machine.
- A SHA-256 key prevents duplicate imports. Files use generated IDs. Formats are constrained before demuxing. FFmpeg libraries are included in the PyAV wheels. Audio processing uses bounded ten-minute blocks with a low-energy cut near each boundary.
- One queue worker claims SQLite rows atomically. A child process reads JSON from stdin and sends segment events to stdout. Progress uses processed audio time. A CPU retry clears the partial segments of the failed attempt. Interrupting the server requeues unfinished work on the next launch.
- Original segment text and word boundaries remain immutable. Edits update current text and add a revision in a single version-checked transaction. Undo/redo history is per editor session. Schema changes are ordered SQL migrations tracked by SQLite user_version.
- Model downloads use pinned repository revisions, size checks and SHA-256 or Git blob hashes from catalog.json. The turbo entry is the CTranslate2 conversion from mobiuslabsgmbh. Downloads use temporary files and atomic replacement. Inference always receives a local model path.

## Signal analysis and comparison

The CPU analyzer in `backend/signal_tools.py` runs in the existing child process before recognition on each block. It uses NumPy and the Silero ONNX detector bundled with Faster Whisper. The detector sees a level-adjusted probe. Measurements always use unmodified PCM. The detector is independent of the optional VAD filter that Whisper uses for its baseline pass.

- Each 1.024 s window contains up to 32 detector frames. Speech RMS uses frames with a speech probability of at least 0.30. The noise floor is the median RMS of nearby low-probability frames, excluding speech edges. SNR estimates subtract noise power from the measured speech-plus-noise power. Estimates use a lower level limit of -100 dBFS and require seven background frames. The timeline shows the maximum speech probability in each window.
- Initial heuristics flag speech below -34 dBFS or relatively quiet speech over 12 dB below the block reference and below -25 dBFS. Estimated SNR below 14 dB activates overlap-add spectral attenuation. Gain is limited by available peak headroom, with a cap of 18 dB for quiet speech and 9 dB for noisy speech. Three or more samples reaching 99.8% of full scale trigger a clipping warning. Clear, non-speech and clipped windows pass through.
- A remains the normal recognition pass. B retries source segments with changed PCM and at least 250 ms of audio. An additional check covers changed speech in gaps of at least 800 ms, requiring a peak speech probability of 0.65. Retries use the same local model and skip redundant VAD. Neither model scores nor text comparisons overwrite the baseline. Original word times always belong to A.
- Migration 002 stores the timeline per job and the alternatives per segment. A partial WAV becomes available only on successful completion. Cancellation, restart and deletion clean up derived audio. The original source copy and decoded playback WAV are never rewritten by the analyzer.
