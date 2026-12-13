# Verification

Run from the project root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m backend.models tiny
.\.venv\Scripts\python.exe -X utf8 -m pytest -q
npm.cmd --prefix frontend run build
```

The first command requires a connection only if tiny is missing. The suite uses a temporary data folder with Unicode characters and reads models from data/models. Set TEST_MODEL_DIR to a different installed model directory if needed. No personal audio is required.

The Windows speech smoke test creates a WAV using System.Speech, encodes actual AAC in an M4A container, imports it through the API, runs local CPU inference, checks recognized speech, seeks playback with a byte-range request, saves a Thai edit, verifies conflict handling and reopens the database before exporting. It skips without tiny. The CUDA exception test injects a failure at the worker boundary and checks the selected fallback. It does not require making the GPU run out of memory. Format tests encode fresh audio for each container and check duration, signal and input preservation.

## Signal tests

`tests/test_signal.py` uses locally synthesized speech, attenuated copies, deterministic noise, silence and clipping. It checks the signal, sample count, comparison storage, audio byte ranges, edits, export isolation and deletion. The pipeline test needs tiny.

Run `.\.venv\Scripts\python.exe -X utf8 -m pytest tests/test_mixed.py -q -s` to print the original and retry error rates for a generated Thai-English sample. This requires PowerShell 7, local Microsoft Pattara and Zira Desktop voices and the small model. Missing prerequisites skip the speech check. The reference is the synthesis script. Thai CER counts Thai code points. English WER uses lowercased English words. Each metric ignores the other script. These are small diagnostic checks. A retry uses a shorter context and may detect a different language, so any improvement cannot be attributed to gain or noise reduction alone.
