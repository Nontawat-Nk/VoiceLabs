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

## Large-v3 on a 4 GiB GPU

Run the opt-in queue check in PowerShell with Large-v3 already installed, the local Microsoft Pattara and Zira Desktop voices, and an available CUDA GPU. It uses a temporary data folder, generated speech and the real Auto selector. It checks the CUDA output, saved settings, signal comparison and exports. The printed wall time includes loading the model and enhancement retries.

```powershell
$env:VOICELAB_TEST_LARGE = "1"
try {
    .\.venv\Scripts\python.exe -X utf8 -m pytest tests/test_mixed.py -k large -q -s -rs
} finally {
    Remove-Item Env:VOICELAB_TEST_LARGE
}
```

Measurements on a GTX 1650 Ti (4,096 MiB), driver 555.99 and CTranslate2 4.9.2 used the bilingual script in test_mixed.py. The direct worker trials repeated the 16.24 s quiet sample three times with automatic language detection, VAD, INT8/FP16 and enhancement off. Baseline trials explicitly requested CUDA outside the selector. The compact trials used Faster Whisper batched inference with batch size 1 and 17 s windows. Each trial loaded a fresh worker. NVML sampled GPU-wide free memory about every 25 ms. The drop is initial free memory minus minimum free memory, including other applications. Each row is a single trial.

| Path | Audio | Beam | Word times | Wall time | Free at start | Minimum free | Drop |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| Regular CUDA | 48.72 s | 5 | Off | 58.22 s | 3,205 MiB | 172 MiB | 3,033 MiB |
| Compact CUDA | 48.72 s | 5 | Off | 29.65 s | 3,264 MiB | 1,140 MiB | 2,124 MiB |
| Regular CUDA | 48.72 s | 10 | On | 68.42 s | 2,807 MiB | 122 MiB | 2,685 MiB |
| Compact CUDA | 48.72 s | 10 | On | 34.51 s | 3,172 MiB | 951 MiB | 2,221 MiB |
| Auto queue, Enhance & Compare | 16.24 s | 5 | Off | 36.12 s | 3,151 MiB | 1,123 MiB | 2,028 MiB |

The queue trial measured free VRAM from before starting pytest. The selector saw 3,167 MiB immediately before starting inference. The two compact thresholds leave 436 and 467 MiB over the observed drops. Longer recordings, prompts, different drivers and other workloads can change peak consumption. Windowing may change segment boundaries and recognition. This benchmark does not establish accuracy or throughput on personal recordings.
