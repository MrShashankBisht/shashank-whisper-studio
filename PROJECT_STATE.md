# Whisper Studio — Project State & Phase Tracker

**Last Updated:** 2026-12-14  
**Current Phase:** WESHOT Shared HS256 JWT Authentication & JIT User Provisioning Implemented (`WESHOT_JWT_SECRET` / `WESHOT_JWT_ISSUER` wired across `dev`, `staging`, `prod`)

## Architectural Baseline Summary
- **Project / Folder Name:** `shashank-whisper-studio` (UI brand `Whisper Studio`; PostgreSQL DB/user `whisper_studio` preserved)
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
- [x] Run full backend `pytest` suite (`23 passed` with `RUN_MLX_SMOKE=1`) and frontend unit/component tests (`11 passed` via Vitest + `tsc --noEmit` + `vite build`)
- [x] Execute 5-concurrent-upload load test verifying single MLX worker queuing without OOM or duplicate model loads (`model_load_calls == 1`, `max_concurrent_workers == 1`)
- [x] Verify crash/restart recovery for FastAPI (`uvicorn` `SIGKILL` + restart) and worker stale-job recovery (zero persisted data loss, `stale_job_recovered` event, post-restart retry)
- [x] Complete security audit (rate limiting `429`, upload size/type limits `413`/`400`, path traversal rejection, CORS restrictions, and remediated internal filesystem path leaks in health/media error responses)
- [x] Document findings in `docs/HARDENING_REPORT.md` and pass Phase 7 verification gate (live Docker `5433`/`6379` check documented as pending Docker Desktop start)

### Phase 8: Operational Scripts & Final Delivery (`/phase-8-delivery`)
- [ ] Finalize `scripts/setup.sh`, `scripts/start.sh`, `scripts/stop.sh`, `scripts/health.sh`, `scripts/benchmark.sh`, `scripts/backup.sh`
- [ ] Finalize `README.md` and `docs/` (architecture diagram, OpenAPI guide, native-vs-Docker breakdown, restore docs, roadmap)
- [ ] Run `./scripts/stop.sh && ./scripts/start.sh && ./scripts/health.sh` and confirm all checks pass
- [ ] Mark Phase 8 complete

### WESHOT Companion Auth Integration
- [x] Add `WESHOT_JWT_SECRET` & `WESHOT_JWT_ISSUER` settings in `backend/app/core/config.py` and `.env.example`
- [x] Implement WESHOT HS256 key derivation (`>= 32` raw UTF-8 bytes, else SHA-256) and issuer-enforced verification (`decode_weshot_jwt_token`) in `backend/app/core/security.py`
- [x] Update `get_current_auth` in `backend/app/api/deps.py` to authenticate WESHOT JWTs and JIT-provision local `users` rows (`id = UUID(sub)`) with per-user isolation while preserving local JWT & `X-API-Key` auth
- [x] Wire `WESHOT_JWT_SECRET` and `WESHOT_JWT_ISSUER` across live `dev`, `staging`, and `prod` `.env` deployments
- [x] Add integration and rejection tests in `backend/tests/test_weshot_jwt_auth.py`
- [x] Expose Whisper Studio backend in `infrastructure/docker/docker-compose.prod.yml` on both `127.0.0.1` and `${DOCKER_GATEWAY_IP:-172.17.0.1}` (auto-detected in `scripts/deploy.sh`) so sibling Docker services (`weshot-server`) can reach `http://host.docker.internal:<port>/api/v1` without exposing API ports publicly
