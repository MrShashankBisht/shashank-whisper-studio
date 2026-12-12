---
description: Phase 4 - Implement FFmpeg audio extraction, timestamp/word validation, and versioned subtitle & editing timeline exports
---

# PHASE 4: MEDIA PROCESSING, WORD TIMESTAMPS & EDITING EXPORTS

Read `PROJECT_STATE.md` first, produce an Implementation Plan Artifact, and execute Phase 4.

## EXECUTION STEPS
1. **FFmpeg / FFprobe Pipeline (`backend/app/services/media_processor.py`):**
   - Probe container metadata (duration, fps, audio stream start_time offset).
   - Extract normalized 16kHz mono WAV to `storage/extracted_audio/{file_uuid}/extracted.wav` while preserving original video timeline offset.
2. **Timestamp Integrity & Alignment:**
   - Persist structured `Project -> MediaFile -> Transcription -> Segments -> Words` in PostgreSQL.
   - Enforce invariants: `segment.start < segment.end`, `word.start < word.end`, monotonic ordering, and bounds within media duration. Clearly flag timing granularity if word alignment is unavailable.
3. **Media Editing & Export Module (`backend/app/services/exporters.py`):**
   - Implement versioned exports: `JSON`, `SRT`, `VTT`, `TXT`, `CSV`, and **`Editing Timeline JSON`** (preserving source SHA-256, fps, time base, audio offset, segments, words, and text overlay definitions).
   - Support sentence overlays, word overlays, highlighted/karaoke captions, and separate visual styling metadata.
   - Save example exports to `examples/` and document consumption in `docs/EXPORT_SCHEMA.md`.
4. **Verification Gate:** Run `pytest` covering SHA-256, audio extraction, timestamp invariants, and all 6 export formats. Update `PROJECT_STATE.md`.
