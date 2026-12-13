# Whisper Studio — Phase 7 Production Hardening & Load Testing Report

**Date:** `2026-12-13`  
**Platform:** MacBook Air, Apple M5 (`arm64`), 16 GB Unified RAM, macOS `27.0`  
**Runtime:** Python `3.12.13` (`backend/.venv`), Node.js `v26.13.0`, FFmpeg/FFprobe `9.0.2`

---

## 1. Executive Summary

Phase 7 automated testing, concurrency/resilience verification, and security auditing completed cleanly across backend (`23 passed, 0 skipped, 0 failed` with `RUN_MLX_SMOKE=1` in `14.77s`) and frontend (`3 test files, 11 passed` in `494ms`, `tsc --noEmit` with 0 errors, `vite build` in `1.27s`).

During the security audit, internal host path leaks and missing explicit job-retry handling were identified and remediated directly in source code before re-running all suites.

> **Environment Boundary Note:** Docker Desktop was stopped on the host (`DOCKER_UP=false`) during execution. Consequently, backend integration, 5-job concurrency, and crash/restart recovery tests were executed against real in-process/subprocess FastAPI (`uvicorn`), SQLAlchemy 17-table file-backed SQLite persistence, real FFmpeg/FFprobe, and real native Apple Silicon MLX Whisper (`mlx-community/whisper-large-v3-turbo`) on Metal GPU. Live Docker PostgreSQL (`5433`) and Redis (`6379`) container orchestration remains gated on starting Docker Desktop.

---

## 2. Automated Test Suite Results

### 2.1 Backend (`pytest`)
- **Command:** `RUN_MLX_SMOKE=1 backend/.venv/bin/pytest -v`
- **Outcome:** **`23 passed, 0 skipped, 0 failed`** (`14.77s`)
- **Coverage Verified:**
  - `test_file_registry_and_api.py` (`5 passed`): 17-table ORM metadata verification, traversal/null-byte filename sanitization, streaming SHA-256 registration & upload size limits, bcrypt/JWT/HMAC API key security, FastAPI liveness & auth enforcement.
  - `test_phase4_media_exports.py` (`5 passed`): FFprobe/FFmpeg 16 kHz mono WAV extraction with audio stream offset preservation, strict timestamp invariants (`segment.start < segment.end`, `word.start < word.end`, honest `timing_granularity`), DB hierarchy persistence, all 6 export formats (`json`, `srt`, `vtt`, `txt`, `csv`, `timeline_json`), and `examples/` schema validation.
  - `test_phase6_e2e_integration.py` (`1 passed`): Full end-to-end API flow across WAV/MP3/M4A/MP4 uploads, duplicate SHA-256 detection, integrity re-verification, `Idempotency-Key` deduplication, SSE status stream, non-destructive segment edits, text overlays, revisions, and SRT/VTT/Timeline JSON downloads.
  - `test_phase7_hardening.py` (`4 passed`): Security audit, cancel/retry lifecycle, 5-simultaneous-request single-worker MLX serialization, and mid-session FastAPI/worker `SIGKILL` crash & restart recovery.
  - `test_transcription_engine.py` (`8 passed`, including real Apple M5 Metal GPU smoke test): Singleton identity, model alias resolution, Hindi/English/Hinglish options, audio normalization, WebRTC VAD silence rejection, timestamp sanitization, CPU fallback, and real speech transcription.

### 2.2 Frontend (`vitest` + `tsc` + `vite`)
- **Commands:** `cd frontend && npm test && npm run typecheck && npm run build`
- **Outcome:**
  - **Unit & Component Tests (`vitest run`):** **`3 test files, 11 passed`** (`494ms`)
    - `src/__tests__/format.test.ts` (`4 passed`): byte/duration/SRT/VTT formatting, hash truncation, status/confidence styling, local SRT/VTT/CSV/Timeline JSON export serialization.
    - `src/__tests__/api.test.ts` (`4 passed`): Bearer JWT / `X-API-Key` header injection, automatic `401` token refresh retry, `Idempotency-Key` & `retryTranscription` calls, and `ApiError` detail parsing.
    - `src/__tests__/components.test.tsx` (`3 passed`): `StatusBadge`, `MonitoringPage` explicit `"Unavailable"` rendering for unmeasurable GPU stats, and `RequestsPage` Retry/Cancel controls.
  - **Typecheck (`tsc --noEmit`):** 0 errors.
  - **Production Bundle (`tsc -b && vite build`):** Built cleanly in `1.27s`.

---

## 3. Concurrency & Crash-Recovery Testing

### 3.1 5 Simultaneous Transcription Requests (Single MLX Worker)
- **Test:** `test_five_concurrent_transcriptions_single_mlx_worker`
- **Setup:** 5 copies of real speech audio (`storage/temporary/benchmark_samples/english_speech.wav`) uploaded, followed by 5 simultaneous `POST /api/v1/transcriptions` requests synchronized via `threading.Barrier(5)` across a `ThreadPoolExecutor(max_workers=5)` feeding a single serialized worker (`concurrency=1`) running real `MediaProcessor` + `TranscriptionEngine` (`mlx-community/whisper-large-v3-turbo` on Apple M5 Metal GPU).
- **Verified Outcomes:**
  - All 5 requests returned `201 Created` (`status="queued"`) with distinct job UUIDs.
  - Worker serialized execution strictly (`max_concurrent_workers == 1`).
  - `mlx_whisper.transcribe.load_model` was invoked **exactly once** (`model_load_calls == 1`) across all 5 jobs — zero duplicate model loads and zero OOM (`rss_mb < 12000`).
  - All 5 jobs reached `completed` with persisted `TranscriptionResultRecord`, `TranscriptSegmentRecord`, `TranscriptWordRecord`, and `start_sec < end_sec` invariants.

### 3.2 Mid-Session Crash & Restart Recovery
- **Test:** `test_fastapi_and_worker_crash_restart_recovery`
- **Setup:** Live `uvicorn` FastAPI subprocess + worker process connected to a persistent file-backed SQLite database. Job A was persisted as `completed` (`"Persisted before crash."`); Job B was placed in-flight (`status="processing"`, `stage="transcribing"`). Both the `uvicorn` API process and worker process were abruptly terminated with `SIGKILL`.
- **Verified Outcomes:**
  - Restarted `uvicorn` on a fresh port + invoked `worker_tasks.recover_stale_jobs()` against the persisted DB.
  - **Zero data loss:** User login, uploaded `MediaFile` byte-for-byte SHA-256 verification (`verified`), and Job A's completed transcript survived intact.
  - **Stale-job recovery:** Interrupted Job B automatically transitioned to `status="failed"`, `stage="stale_recovered"` with a `SystemEvent(event_type="stale_job_recovered")` audit record.
  - **Post-recovery retry:** `POST /api/v1/transcriptions/{job_b_id}/retry` cleanly re-queued Job B (`status="queued"`).

---

## 4. Security Audit & Remediations

| Check | Result | Implementation / Evidence |
| --- | --- | --- |
| **Per-IP Rate Limiting** | **PASS** | `SecurityAndRateLimitMiddleware` enforces sliding-window per-IP limit (`429 Too Many Requests`, `Retry-After: 60`, `X-Request-ID`); `/api/v1/health` and `/health/ready` remain exempt for orchestrator probes. |
| **Upload Size & Type Limits** | **PASS** | Streaming chunk size check aborts oversized uploads with `413` without buffering full files in RAM; empty files (`0 B`), disallowed extensions (`.exe`, no extension, dot-only), and disallowed MIME types (`application/x-msdownload`) return `400`. |
| **Path Traversal Rejection** | **PASS** | `sanitize_filename` strips POSIX/Windows separators and null bytes; `resolve_safe_storage_path` rejects `..` and escapes outside `storage_root`; corrupted DB `storage_path` values return `400` on `/download` and `/extract-audio`. |
| **CORS Restrictions** | **PASS** | `CORSMiddleware` allows configured origins (`http://localhost:5173`, `http://127.0.0.1:5173`) and omits `Access-Control-Allow-Origin` for untrusted origins (`https://evil.example.com`). |
| **No Leaked Internal Paths** | **PASS (Hardened)** | **Remediated** `backend/app/api/v1/health.py` (`"./storage"` instead of `str(settings.storage_root)`, sanitized readiness error details), `backend/app/services/media_processor.py` (`_redact_internal_paths` strips host paths from FFmpeg errors), and `backend/app/services/file_registry.py` (generic traversal/conflict error text). Verified zero occurrences of `/Users/`, `PROJECT_ROOT`, or `tmp_path` across all API responses. |
| **Security Headers** | **PASS** | All responses include `X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: strict-origin-when-cross-origin`. |
| **Explicit Job Retry & Cancel** | **PASS (Added)** | Added `POST /api/v1/transcriptions/{job_id}/retry` (plus frontend `retryTranscription` button) for `failed`/`cancelled` jobs with `409 Conflict` state guards. |
| **Offline Model Cache Resilience** | **PASS (Hardened)** | `TranscriptionEngine._ensure_model_loaded` attempts `snapshot_download(..., local_files_only=True)` first so cached models load without network roundtrips. |

---

## 5. Documented Hardware & Operational Limitations

1. **16 GB Unified RAM Ceiling (Apple M5):** Loading `mlx-community/whisper-large-v3-turbo` consumes `~1.74 GB` process RSS / `~2.09 GB` MLX peak memory (Phase 2 measured baseline). Running multiple MLX worker processes or `--concurrency > 1` risks Unified Memory pressure and swap thrashing; `--pool=solo --concurrency=1` with single-model eviction on model switch is mandatory.
2. **Unmeasurable Apple Silicon Telemetry:** macOS user-space APIs (`psutil`) do not expose Apple Metal GPU utilization percentage or GPU die temperature without privileged `powermetrics`; `/api/v1/health/system` and the Monitoring UI explicitly report `"Unavailable"` rather than fabricating values.
3. **Host Port `5432` Collision:** An existing local PostgreSQL instance occupies host port `5432`; Docker PostgreSQL 16 remains bound exclusively to `127.0.0.1:5433`.
4. **Docker Desktop Stopped During Phase 7:** Live multi-container Docker Compose (`postgres:5433`, `redis:6379`) + Celery-over-Redis worker validation could not run while Docker Desktop is stopped and should be executed once Docker Desktop is started in Phase 8.
