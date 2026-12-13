# VoiceLab — Local Audio Intelligence
VoiceLab v0.1.0 is a personal Windows 11 transcription workspace for Thai, English and mixed speech. It runs FastAPI, SQLite, PyAV and Faster Whisper locally with a React client. Audio is never sent to a transcription service. No PyTorch, subscription or API key is used.

## Start

Install Python 3.11 x64 and Node.js 22.12+ or 24 with npm. Open PowerShell in the project folder.

```powershell
.\start.ps1
```

On a new checkout the launcher calls `setup.ps1`, which installs the pinned dependencies, builds the UI, applies migrations, verifies decoders, checks hardware and installs the multilingual small model. The browser opens at [VoiceLab](http://127.0.0.1:18764). Use `.\start.ps1 -NoBrowser` to start in the background. Close the server with `.\stop.ps1`. Closing the tab leaves processing active.

Run `.\setup.ps1 -Model none` to defer model downloads or choose tiny, base, small, medium, large-v3 or turbo. Change the default in **Settings** if installing a different model. Initial setup and explicit downloads require connectivity. After setup, the launcher and installed models work offline. Fonts and icons are bundled. The application sets Hugging Face offline and telemetry opt-out flags before importing the runtime.

## Use

1. Share an iPhone Voice Memo to Files, then copy the M4A to Windows. Drop it on Overview, or choose one or more M4A, MP3, WAV, AAC, FLAC, OGG, MP4, MOV or WebM files. VoiceLab copies each source, checks for duplicates and creates mono playback audio.
2. Choose an installed model, device and language. Auto detection chooses the main language. Mixed mode asks Whisper to detect language per window. A short prompt in the main spoken language can help with specialist vocabulary. Optional word timing is preserved in JSON. Click **Start transcription**.
3. Watch **Processing queue** for the most recent segments, device, compute type, progress and speed. Speed is audio seconds per processing second. Real-time factor (RTF) is the inverse. GPU requests fall back to CPU when memory or runtime support is insufficient. Jobs are serial. Retry or **Run again** creates a separate transcript from the same recording.
4. Open **Transcript workspace** to view any completed run. Click a segment to seek, choose playback speed, or click the target icon to locate the current segment. Search, edit, undo or redo and wait for **Saved**. Original switches to the unchanged machine output. Review names, dates, figures and repeated phrases against the audio.
5. Export TXT, Markdown, JSON, CSV, SRT or WebVTT. Subtitles always include timings. Other formats can omit them. Copy and export include the whole selected transcript, even when a search filter is active.

## Import a YouTube transcript

Open **New Transcript → YouTube**, paste an HTTPS link to a single finished video and click **Preview video**. The preview uses the installed yt-dlp provider. Choose a mode, check the source and confirm you have permission under YouTube’s terms before importing. Use only content you are allowed to save.

| Mode | What happens |
| --- | --- |
| Smart Auto (default) | Recommends manual captions in the identified original language, then automatic captions in that language. An empty manual track can fall back to original automatic captions. |
| Caption Retrieval | Select a Thai or English track explicitly. Machine-translated options show their source language when known. No audio, video or Whisper model is needed. |
| Local Transcription | Preview the audio, select an installed model and authorize the audio download. The existing local queue runs Faster Whisper with your settings. |

When the original language is uncertain or no suitable captions are available, choose a track explicitly or select **Use local transcription** and preview the audio. Switching to audio requires a separate confirmation. **Paste links** continues to use audio transcription for YouTube batch imports.

Caption imports open directly in **Transcripts**. You can search, edit, undo, view Original and export all six formats offline. Timestamps are read-only and playback, enhancement, signal analysis and Run again require an audio recording. Import audio separately if needed. Open the source section under the document title to inspect provenance. JSON exports include this information, including the canonical video URL and title. Consider this before sharing an export.

### Queue multiple YouTube videos

In **New Transcript → YouTube**, paste one video link per line. Two or more nonblank lines switch the form to batch mode. Review the selected count and expand the skipped lines to check duplicates, invalid URLs or links from other providers. Link checks run locally. The queue checks each video with YouTube after you click **Add to Queue**.

- **Smart Auto** checks original manual and automatic captions first. Confirm permission to save the captions. Optionally authorize audio for all selected videos and select an installed model. Only missing or empty matching captions trigger that fallback. Restricted videos, network failures and rate limits leave the item available for review.
- **Caption Retrieval** accepts original language, Thai or English for the entire batch. It never downloads audio or selects machine translations. Use single-video preview to choose a specific translated track.
- **Local Transcription** requires audio permission and an installed model. Each successful audio import enters the existing transcription queue.

The importer checks videos in input order. Each successful import creates a separate transcript. One failed link does not stop the others. **Queue → Link imports** shows line numbers, video IDs and status. Retry a failure with the same settings, or remove it and submit a new selection to change modes or permissions. Waiting links can be removed. The in-memory link list survives closing the tab but clears on server restart. Saved transcripts and queued local transcription jobs persist.

### Import an existing transcript

In **New Transcript → Local files** or **YouTube**, expand **Import a transcript file**. Select a UTF-8 TXT, SRT or WebVTT file up to 8 MiB and 100,000 lines or cues. The editor opens locally without a model or network request, including during a YouTube cooldown. SRT and VTT retain cue times. TXT uses one segment per nonblank line and supports untimed TXT, Markdown, JSON and CSV exports.

### YouTube limits

- Preview, discovery and import share a five-minute metadata cache per video. Parsed captions are cached for 30 minutes per video, language and track. The shared cache holds up to 32 entries in memory. Signed links stay in memory. Saved transcripts retain the video ID and canonical source URL locally.
- YouTube requests are serialized. A confirmed HTTP 429 stops new requests, including queued videos. Open **Error diagnostics** to inspect the stage, HTTP status, exception and retry delay. Wait for **Ready to retry** and retry the affected item manually. See [YouTube diagnostics and settings](TROUBLESHOOTING.md#youtube-diagnostics-and-settings).
- Only Thai and English JSON3 timed text on YouTube’s HTTPS timed-text endpoint is supported. The limit is 8 MiB and 100,000 events per track, with a maximum video length of 10 hours when known. Unsupported, missing and invalid cues are skipped. The picker groups variants by language, source type and translation source language. Importing the same track twice is blocked to protect existing edits.
- Language and translation labels depend on provider metadata. The app uses original audio and original caption markers or a single unambiguous language hint. It cannot verify the accuracy of subtitles or identify translations uploaded as manual captions. Timestamps are cue-level. Overlap removal is heuristic and may merge intentional repeated words.
- Restricted videos, sign-in, redirects on caption downloads and access-control workarounds are unsupported. A video that plays in your browser may still have unavailable tracks. If YouTube rate-limits requests, wait and retry later. Network errors do not trigger an audio download.
- Verification used simulated YouTube responses and local synthetic audio. Live YouTube access has not been verified. No additional paid API or Agent-Reach installation is needed.

## Queue recordings from links

1. Open **New transcription → Paste links**. Paste one HTTPS link per line. You can mix YouTube videos, Google Drive files and Teams MP4 recordings shared through OneDrive or SharePoint. Each link must allow downloading without sign-in.
2. Review the line numbers and selection count. VoiceLab checks link formats locally and skips invalid or repeated entries. Edit the text or remove a row with **×**. For YouTube, use **Preview videos** to check titles and audio details, then confirm your permission to download the audio. A watch link with a playlist parameter selects only the linked video.
3. Choose the settings for the batch and click **Queue**. In **Processing queue**, downloads run in order. Each successful import creates a transcription job. You can remove waiting links and retry failed downloads individually. A failed link does not stop later items.

The server holds pending links in memory, so the browser tab can close while downloads continue. Stopping the server clears pending links. Downloaded recordings and queued transcription jobs stay in local storage. For files requiring sign-in, download them through your browser if permitted and choose **Local files**.

VoiceLab uses yt-dlp with Node.js to request an M4A or WebM audio track without signing in. It accepts one download at a time, up to 4 GiB and 10 hours. Live broadcasts, upcoming videos, playlist-only links and recordings requiring sign-in are unsupported. Some publicly viewable videos may lack a downloadable audio track. The imported audio and transcript are stored locally.

For an existing installation, stop VoiceLab and run `.\setup.ps1 -Model none` to install the pinned YouTube dependencies and rebuild the interface. Start VoiceLab again with `.\start.ps1`.

## Sharing GPU memory

**Auto select** and **Prefer NVIDIA GPU** check free VRAM when each job starts. With Large-v3, VAD enabled and CUDA INT8/FP16 support, VoiceLabs can use a single speech window of up to 17 seconds when the regular 7,056 MiB estimate does not fit. **NVIDIA GPU · Low VRAM** explicitly requests one window at a time. The model, beam size, word timestamps and enhancement settings are preserved.

| Configuration | Free VRAM to start |
| --- | ---: |
| Large-v3 INT8/FP16 with VAD, beam 1–5, word timestamps off | 2,560 MiB |
| Large-v3 INT8/FP16 with VAD, beam 6–10 or word timestamps on | 2,688 MiB |
| Turbo in Low VRAM mode, INT8/FP16 | 1,536 MiB |
| Turbo in Low VRAM mode, other supported INT8 types | 1,792 MiB |

The lower Large-v3 estimates apply only to the tested compute type with VAD. Other configurations retain their regular checks. See [synthetic GPU measurements](tests/README.md#large-v3-on-a-4-gib-gpu). **Hardware diagnostics → Refresh** updates the displayed snapshot. The queue rechecks immediately before each job. If CUDA fails, the job restarts once on CPU. **CPU only** always stays on CPU.

## Audio enhancement

In **New transcription** or **Settings**, choose an **Audio enhancement** mode. The default is **Off** so existing workflows keep their speed and storage requirements.

- **Analyze only** adds a signal timeline and recognition indicators without changing the playback signal or requesting retries.
- **Enhance & compare** builds a separate time-aligned 16 kHz mono WAV. It costs about 115 MB per hour plus extra inference time. The app boosts quiet speech and attenuates noise only in flagged windows. Clipping is marked for review. No new models or packages are required.

For a saved recording, open its transcript and select **Enhance & compare** to queue a separate job with the same settings. To change language or model, choose **Run again** in Recordings and select the mode there. The original run and any edits remain available in Transcript workspace.

1. Open the completed job marked **A/B**. Click the signal timeline or use the arrows to jump between flagged regions. Measurements refer to the source. A dash means the estimate is unavailable.
2. Toggle **A · Original** and **B · Enhanced** to listen from the same point. The waveform changes with the selected track. Filter by **Different results** to review text suggestions. **Needs review** also includes uncertain recognition and possible omissions.
3. Use the play buttons beside a result to listen to just that segment. **Use B** replaces the editable text for that segment. **Use A** restores the initial text. Undo, redo and autosave work like ordinary edits. A possible missed segment stays blank until accepted. The Original checkbox shows and exports the unchanged A transcript, independent of the playback toggle.

Each run makes a full baseline pass and retries only affected source intervals. A retry may use different surrounding context. The average log probability (Log P) and estimated no-speech probability are review aids, not accuracy scores. A high score does not guarantee better wording. Close speakers, background music, echo and heavily clipped audio can defeat these estimates. The module does not reconstruct missing audio, remove echo or separate speakers.

## Storage and privacy

Keep the project and data in a local folder outside sync clients. The default data directory is `data`. To change it, stop the app and copy `.env.example` to `.env`. Set `VOICELAB_DATA` to a local folder. Optionally set `VOICELAB_MODELS` separately. Both accept absolute paths, spaces and Unicode. Move the entire data directory while stopped to keep existing history. A new empty path creates a new library.

The database stores settings, jobs, timings, revisions and logs. The audio folder stores source copies and 16 kHz WAV files. Logs and edit revisions default to 30 days. Settings allows other retention periods and a deletion preference for associated logs. Deleting recordings requires confirmation in Recordings and never deletes the external source. Files are local and unencrypted. No remote access or user accounts are provided.

## Development

See [Architecture](ARCHITECTURE.md), [Tests](tests/README.md), [Task checklist](TASKS.md) and [Windows troubleshooting](TROUBLESHOOTING.md). The Python lock targets CPython 3.11 on 64-bit Windows. Dependency inputs are in `requirements.in` and `frontend/package.json`. Use `npm.cmd --prefix frontend run dev` with the local API running to work on the client. Rebuild with `npm.cmd --prefix frontend run build`. Use a single backend process to prevent duplicate queue workers.
