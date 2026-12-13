# Phase 1 checklist
- [x] Workspace inspection and scaffold
- [x] Hardware diagnostics and local transcription
- [x] Ingestion, migration, queue and recovery
- [x] Editor and exports
- [x] Models, dashboard and system pages
- [x] Windows scripts and documentation
- [x] Automated tests and real audio smoke test
- [x] Local speech level, noise and clipping analysis with a seekable timeline
- [x] Selective gain, spectral attenuation and time-aligned A/B playback
- [x] Targeted retries, missed speech review and manual acceptance
- [x] Generated Thai-English CER and WER check in isolated storage

## Verification scope

Tested on Windows with Python 3.11.9, Node 24.14.0, Ryzen 7 4800H and GTX 1650 Ti 4 GB. Ran inference on both CPU and CUDA. Browser checks covered importing an M4A, selecting device and language, waiting for completion, seeking, editing Thai, undo/redo, saving, preserving the original and downloading SRT.

Not exercised on a Quadro P2200, a clean second PC, a physically disconnected network, or every model and compute combination. CUDA failure is covered with fault injection. No accuracy guarantee is implied by a completed job. Phase 2 remains deferred.
