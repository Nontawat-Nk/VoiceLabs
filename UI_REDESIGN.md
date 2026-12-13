# VoiceLabs Experience Update

The frontend on `feat/premium-ui-redesign` uses the existing React application, local server and transcript schema. The proposed 0.2.0 release name is a design milestone. Package and server versions remain unchanged.

## Design decisions

- Home puts local file selection, paste-link import, active work and recent recordings first. The violet curves are decorative SVGs hidden from assistive technology. Only the transcript player uses audio peaks.
- Four destinations share a collapsible sidebar. The previous hash routes still work. Settings groups General, AI Models, Hardware, Storage, Activity and About. Processing totals and speed live in Activity.
- Import, configure and start stay together so batch selection and validation remain visible. Advanced Options includes device and speech detection controls. Recordings support compact rows and per-recording actions.
- The transcript uses paragraph-sized editable fields with separate timestamp buttons. Clicking text positions the caret without restarting playback. The player stays visible while reading. Audio analysis reveals the signal timeline, review filters, alternatives and available word timestamps. Focus Mode hides navigation and analysis. Export uses the current Original or Transcript view.
- Dark is the initial theme. Light and System are available in the top bar and General. Only the appearance choice goes into browser local storage. Inter, Noto Sans Thai and JetBrains Mono are bundled locally. Thai text is saved without inserted token spaces.

## Screenshots

Captured in Chromium with a separate database and Windows synthetic speech. The later library includes additional batch tests. The first paragraph in the updated document is a Thai edit used to check persistence.

| View | Before | After |
| --- | --- | --- |
| Home | ![Previous home](docs/ui/before-home.png) | ![Home](docs/ui/dark1440-overview.png) |
| Transcript | ![Previous editor](docs/ui/before-editor.png) | ![Document](docs/ui/dark1440-editor3.png) |

Additional views include [light desktop](docs/ui/light1920-overview.png), [tablet](docs/ui/dark768-editor3.png), [mobile Home](docs/ui/light390-overview.png), [mobile transcript](docs/ui/light390-editor3.png) and [Focus Mode](docs/ui/focus.png).

## Files

| Location | Change |
| --- | --- |
| `frontend/index.html`, `frontend/public/mark.svg` | Browser title and local brand mark |
| `frontend/package.json`, `frontend/package-lock.json` | Thai variable font |
| `frontend/src/main.tsx` | Navigation, theme preference, loading and local engine status |
| `frontend/src/shared.tsx`, `frontend/src/workspace.tsx` | Import, settings fields, library and queue |
| `frontend/src/editor.tsx` | Playback, document, review and export presentation |
| `frontend/src/system.tsx` | Settings, model descriptions, storage and activity |
| `frontend/src/style.css`, `frontend/src/signal.css`, `frontend/src/signal.tsx` | Shared tokens, responsive layouts, focus styles and theme-aware canvas |
| `UI_REDESIGN.md`, `docs/ui/` | Verification notes and selected screenshots |

## Verification

- `npm.cmd --prefix frontend run build` passed before and after the changes. The script runs TypeScript with `--noEmit` followed by Vite. No separate frontend test script exists.
- `.venv\Scripts\python.exe -X utf8 -m pytest -q` passed all 45 tests.
- The standard server port was occupied. A temporary copy of the Windows startup script used an isolated `VOICELAB_DATA` directory and loopback port 18789 with the installed models. Playwright blocked browser requests outside that origin. No external requests, page exceptions or console errors were observed in these checks.
- Layout checks covered 1920×1080, 1440×900, 1280×720, 768×1024 and 390×844 in both Light and Dark. The 130 combinations covered Home, both import modes, recordings, transcript list and document, queue and six settings pages. No horizontal page overflow or clipped textarea content was detected. Screenshots were visually sampled across all five sizes. Filenames intentionally truncate in compact spaces.
- Browser checks passed for theme persistence and System changes, mobile drawer keyboard dismissal and focus return, sidebar collapse, drag feedback, removing a selection, batch import, model and CPU selection, cancellation and retry, library filtering, compact rows and dismissing the delete confirmation.
- Playback, speed, timestamp and five-second seeking, A/B switching, signal display, retry filtering, alternative display, Thai editing, undo/redo, reload after autosave, original text, search, Focus Mode and TXT download content were checked with local audio.

## Limits

Testing used Chromium on Windows with emulated viewport sizes. Physical touch devices, other browser engines, screen readers and a formal accessibility audit remain unverified. Browser tests did not download a model, access live recording providers, apply an alternative, or exercise every export format. The suite uses isolated test data. No personal recordings were opened.
