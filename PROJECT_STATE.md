# Whisper Studio — Project State & Phase Tracker

**Last Updated:** 2026-12-13  
**Current Phase:** Phase 6 Wiring & E2E API Integration Tests Verified (`18 passed, 1 skipped` in `pytest`, `npx tsc --noEmit` & `npm run build` clean); Live Docker (`postgres:5433`, `redis:6379`) + Native MLX Worker + Browser E2E Verification blocked until Docker Desktop is started on host

## Architectural Baseline Summary
- **Platform:** MacBook Air, Apple M5, 16 GB Unified RAM, macOS 27.0 (`26A428`)
- **Python:** `3.12.13` (`/opt/homebrew/bin/python3.12`) via `uv` `0.12.15` (`backend/.venv` starting Phase 2)
- **AI Execution:** Native macOS MLX Whisper (`mlx-community/whisper-large-v3-turbo` default), single model per worker (`--pool=solo --concurrency=1`)
- **Stateful Services:** Docker Compose PostgreSQL 16 on **`5433:5432`** (preserving local Postgres on `5432`) and Redis 7 on `6379:6379`
- **Integrity & State:** Streaming SHA-256 + UUID file registry, non-destructive media/transcript editing, honest timestamps and benchmarks

---

## Phase Checklists (Phases 1–8)

### Phase 1: Environment Baseline & Project Scaffold
- [x] Verify hardware, macOS, Python 3.12.13, `uv`, FFmpeg/FFprobe 9.0.2, Node v26.13.0, Docker 29.5.3, and port availability (`5432` in use -> `5433:5432`)
- [x] Create `ENVIRONMENT_BASELINE.md`
- [x] Create modular directory structure (`backend/`, `frontend/`, `storage/`, `infrastructure/`, `scripts/`, `benchmarks/`, `docs/`, `examples/`)
- [x] Create `.env.example` with Postgres (`5433`), Redis (`6379`), MLX model, storage paths, and JWT/API key secrets
- [x] Initialize `PROJECT_STATE.md` with Phase 1–8 checklists
- [x] Pass Phase 1 verification gate

### Phase 2: MLX Whisper AI Engine & Benchmarking (`/phase-2-ai-engine`)
- [x] Create isolated Python 3.12 venv at `backend/.venv` via `uv`
- [x] Install `mlx`, `mlx-whisper`, `psutil`, `soundfile`, `numpy`, and VAD dependencies (`webrtcvad-wheels`, `scipy`, `pydantic-settings`, `pytest`)
- [x] Implement singleton `TranscriptionEngine` in `backend/app/services/transcription_engine.py` (Hindi, English, Hinglish, auto-detect, manual override, VAD, `word_timestamps=True`, `condition_on_previous_text=False`, CPU fallback)
- [x] Implement `scripts/benchmark.sh` and `benchmarks/run_benchmark.py` using real speech audio
- [x] Record real measured results to `benchmarks/baseline_report.md` (zero fabricated metrics: `0.57s` local model load, `6.15x–13.26x` RTF on Apple M5 Metal GPU, `~1735 MB` peak RSS / `~2088 MB` MLX peak)
- [x] Pass Phase 2 verification gate (`8/8` pytest tests including `RUN_MLX_SMOKE=1` and `./scripts/benchmark.sh` exit `0`)

### Phase 3: Backend, Database, SHA-256 Registry & Native Worker (`/phase-3-backend`)
- [ ] Confirm Docker daemon is running (prompt user to start Docker Desktop/OrbStack if stopped)
- [ ] Create `docker-compose.yml` for PostgreSQL 16 (`5433:5432`) and Redis 7 (`6379:6379`) with volumes and healthchecks
- [ ] Implement 17 normalized SQLAlchemy models (UUID PKs, FKs, indexes, unique constraints, timestamps, soft deletes) and Alembic migrations
- [ ] Implement streaming SHA-256 `FileRegistry` in `backend/app/services/file_registry.py`
- [ ] Implement FastAPI `/api/v1` endpoints (`health`, `files`, `transcriptions`, `segments`, `exports`, `projects`), auth (JWT + API keys), idempotency keys, and SSE progress
- [ ] Configure native Celery MLX worker (`--pool=solo --concurrency=1`, `task_acks_late=True`, heartbeat, stale job recovery)
- [ ] Pass Phase 3 verification gate (`GET /api/v1/health/ready` -> `200`)

### Phase 4: Media Processing, Word Timestamps & Editing Exports (`/phase-4-media-exports`)
- [x] Implement FFmpeg/FFprobe `MediaProcessor` (`backend/app/services/media_processor.py`) extracting 16 kHz mono WAV while preserving audio stream offset
- [x] Persist `Project -> MediaFile -> Transcription -> Segments -> Words` with strict timestamp invariants (`start < end`, monotonic ordering, duration bounds)
- [x] Implement versioned `exporters.py` (`JSON`, `SRT`, `VTT`, `TXT`, `CSV`, and `Editing Timeline JSON` with overlays and styling metadata)
- [x] Save sample exports in `examples/` and write `docs/EXPORT_SCHEMA.md`
- [x] Pass Phase 4 verification gate (`pytest` covering SHA-256, audio extraction, timestamp invariants, all 6 export formats)

### Phase 5: Web Dashboard — React + TypeScript + Vite + Tailwind (`/phase-5-frontend`)
- [x] Scaffold Vite + React + TypeScript + Tailwind + Lucide + Recharts dark theme in `frontend/`
- [x] Implement Page A: Overview Dashboard
- [x] Implement Page B: File Manager
- [x] Implement Page C: Transcription Requests
- [x] Implement Page D: Transcription Detail Page (audio/video sync, click-to-seek words, live highlights)
- [x] Implement Page E: Timeline Editor (waveform, segments, words, overlays, split/merge, non-destructive revisions, Timeline JSON export)
- [x] Implement Page F: System Monitoring (explicit `"Unavailable"` for unmeasurable stats)
- [x] Implement Page G: Settings
- [x] Pass Phase 5 verification gate (`npm run build` and `npx tsc --noEmit` with 0 errors)

### Phase 6: End-to-End Integration (`/phase-6-integration`)
- [x] Wire React API client to FastAPI `/api/v1` with automatic JWT refresh, `X-API-Key` support, and File-to-Job handoff
- [x] Wire SSE live progress streaming on Requests & Detail views (`queued -> processing -> aligning -> completed`) and real media playback sync in Timeline Editor
- [x] Verify automated E2E API integration flow across MP3/WAV/M4A/MP4 upload, SHA-256 registry/verify, transcription persistence, SSE snapshot, non-destructive edits/overlays, and SRT/VTT/Timeline JSON exports (`backend/tests/test_phase6_e2e_integration.py`)
- [ ] Run live Docker Compose (`5433`/`6379`) + Alembic migrations + native FastAPI/Celery MLX worker + browser E2E gate across all 15 Final Success Criteria (blocked: Docker Desktop daemon stopped on host)

### Phase 7: Production Hardening & Load Testing (`/phase-7-hardening`)
- [ ] Run full backend `pytest` suite and frontend unit/component tests
- [ ] Execute 5-concurrent-upload load test verifying single MLX worker queuing without OOM or duplicate model loads
- [ ] Verify crash/restart recovery for FastAPI and Celery worker (zero data loss, stale job recovery)
- [ ] Complete security audit (rate limiting, upload limits, path traversal rejection, CORS, no leaked internal paths)
- [ ] Document findings in `docs/HARDENING_REPORT.md` and pass Phase 7 verification gate

### Phase 8: Operational Scripts & Final Delivery (`/phase-8-delivery`)
- [ ] Finalize `scripts/setup.sh`, `scripts/start.sh`, `scripts/stop.sh`, `scripts/health.sh`, `scripts/benchmark.sh`, `scripts/backup.sh`
- [ ] Finalize `README.md` and `docs/` (architecture diagram, OpenAPI guide, native-vs-Docker breakdown, restore docs, roadmap)
- [ ] Run `./scripts/stop.sh && ./scripts/start.sh && ./scripts/health.sh` and confirm all checks pass
- [ ] Mark Phase 8 complete
