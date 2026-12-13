# VoiceLab on Windows

## Start and stop

Use 64-bit CPython 3.11 with the Windows Python launcher, and Node 22.12+ or Node 24. Confirm with `py -3.11 --version`, `node --version` and `npm.cmd --version`. Windows PowerShell 5.1 and PowerShell 7 can run the scripts. If script execution is restricted and local policy permits, use `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start.ps1` for this invocation.

If setup fails, close the server and rerun `./setup.ps1` from the project folder. Check available space on both the Windows temp drive and the data drive. Avoid syncing the data folder through a cloud provider. When moving a checkout, create a fresh Python environment in its new location.

If startup fails, check `.voicelab.log` and `Get-NetTCPConnection -LocalPort 18764`. Visit `http://127.0.0.1:18764/api/health` and confirm the app name. Keep a single VoiceLab instance running. Use `./stop.ps1` before changing storage, copying the database or rebuilding. On restart, interrupted jobs start from the beginning. A cancelled job stays cancelled.

## Models and runtime

Initial installation, model downloads and importing a Teams recording by link require a connection. Use **Model manager** to retry an interrupted model download. This starts it again. A failed integrity check means the bytes or revision differ from the pinned catalog. Check the network and available space. Delete and reinstall a model if files have been manually modified. A model counts as installed when all local files have the expected sizes. Downloaded files are also hash checked.

Open **Hardware diagnostics** and refresh. The first NVIDIA device is checked with nvidia-smi and CTranslate2. A driver reporting CUDA does not ensure the inference DLLs will load. Missing or incompatible CUDA libraries, out-of-memory errors or native worker failures can cause a CPU retry. Check **Processing queue** for the reason. For Windows DLL issues check the Microsoft Visual C++ x64 runtime and the CUDA runtime required by the installed CTranslate2 build. CPU mode needs no CUDA libraries. Close GPU-heavy apps, reduce beam size or use a smaller model before retrying. CPU fallback can be considerably slower.

## Recording issues

Choose an actual audio file. A renamed extension, protected media or a video without an audio track can fail. The app uses the first audio track and accepts 100 ms to 10 hours. Allow about 115 MB per hour for the playback WAV in addition to the source copy. The original import may take time to decode before it appears in the queue. Wait for **Start transcription** to finish importing the selected files before changing pages.

For Thai lectures with English terms, try **Thai** and a short Thai initial prompt. For changes between languages, try **Thai + English (mixed)**. Hints and prompts can bias language and wording. Reduce the speech threshold for quiet voices, or disable voice detection and compare. Check technical terms, numbers, repeated words and quiet sections against playback. The time ruler and word alignment are estimates.

If an edit conflicts with another tab, copy the unsaved text first, then reload and reapply the change. If the browser blocks clipboard access, open the loopback URL directly and allow clipboard access for this site. CSV exports include a UTF-8 BOM. A leading apostrophe protects cells that might be interpreted as formulas. Use JSON for literal machine-readable content.

## Data and diagnostics

The API is a single-user local service. Any process running under an account with local access may be able to read the files or query the loopback API. Avoid exposing it through remote proxies or port forwarding. Logs and exports can contain sensitive information. Deleting a recording removes the managed copies, jobs and edits, while any exported files and external sources remain. SQLite deletion does not guarantee forensic erasure.
