# Whisper Studio — System Architecture

## 1. Hybrid Execution Topology (Native macOS + Docker Compose)

Whisper Studio deliberately splits compute-bound AI/media execution onto native macOS while isolating stateful infrastructure inside Docker Compose:

### Why Native macOS for AI & Media?
1. **Apple Metal GPU Access:** Docker Desktop runs Linux containers inside a virtual machine without Metal GPU passthrough. Running Celery + `mlx-whisper` natively on macOS gives direct unified-memory and Metal GPU access (`6.15x–13.26x` RTF on Apple M5).
2. **16 GB Unified RAM Safety:** Running Celery with `--pool=solo --concurrency=1` ensures exactly **one** Python worker process holds **one** singleton `TranscriptionEngine` model instance (`~1.74 GB` RSS / `~2.09 GB` MLX peak). Concurrent requests queue safely in Redis rather than spawning multiple model processes.
3. **Zero Bind-Mount Penalty for Large Media:** Native FastAPI and FFmpeg (`9.0.2`) stream multi-gigabyte uploads, compute chunked SHA-256 digests, and extract 16 kHz mono WAV files directly on APFS without VirtioFS container I/O overhead.

### Why Docker Compose for PostgreSQL & Redis?
1. **Reproducible Database & Broker Versions:** `postgres:16-alpine` and `redis:7-alpine` provide consistent schemas, AOF persistence, and isolated healthchecks.
2. **Conflict-Free Host Port Mapping:** An existing host PostgreSQL instance occupies port `5432`. Docker Compose maps PostgreSQL to **`127.0.0.1:5433:5432`** and Redis to **`127.0.0.1:6379:6379`**, keeping host services untouched.

---

## 2. Transcription & Editing Pipeline Sequence

```mermaid
sequenceDiagram
    autonumber
    participant UI as Vite React UI (:5173)
    participant API as FastAPI (:8000)
    participant FS as Local Storage (./storage)
    participant DB as PostgreSQL (:5433)
    participant Q as Redis (:6379)
    participant W as Celery MLX Worker

    UI->>API: POST /api/v1/files/upload (multipart stream)
    API->>FS: Stream chunks -> SHA-256 + UUID file
    API->>DB: Insert MediaFile + FileIntegrityRecord
    API-->>UI: 201 Created (media_file_id, sha256_hash)

    UI->>API: POST /api/v1/transcriptions (Idempotency-Key)
    API->>DB: Insert TranscriptionJob (status=queued)
    API->>Q: Enqueue whisper_studio.transcribe_media
    API-->>UI: 201 Created (job_id, status=queued)

    UI->>API: GET /api/v1/transcriptions/{job_id}/events (SSE)
    W->>Q: Pop task (concurrency=1)
    W->>DB: status=processing, stage=extracting_audio
    W->>FS: FFmpeg -> 16 kHz mono WAV (preserve stream offset)
    W->>W: Singleton MLX Whisper + WebRTC VAD + word timestamps
    W->>DB: status=aligning -> validate start < end invariants
    W->>DB: Commit Result, Segments, Words, Revision -> status=completed
    W->>Q: Publish SSE progress events
    Q-->>API: Relay SSE events
    API-->>UI: SSE event (status=completed, progress_pct=100)
```

---

## 3. Durable Job State Machine

PostgreSQL is the single source of truth for `transcription_jobs.status`:

```mermaid
stateDiagram-v2
    [*] --> queued: POST /api/v1/transcriptions
    queued --> processing: Worker picks up task
    queued --> cancelled: POST /cancel
    processing --> aligning: MLX inference finished
    processing --> failed: Exception / Stale timeout recovered
    processing --> cancelled: POST /cancel
    aligning --> completed: Result + Segments + Words committed
    aligning --> failed: Alignment / DB error
    failed --> queued: POST /retry
    cancelled --> queued: POST /retry
```

- **Crash Recovery:** On worker startup (`worker_ready` signal), `recover_stale_jobs()` transitions orphaned `processing`/`aligning` jobs belonging to the restarted worker or past `STALE_JOB_TIMEOUT_SEC` to `failed` (`stage="stale_recovered"`), logs a `SystemEvent`, and allows explicit `POST /api/v1/transcriptions/{job_id}/retry`.
- **File Lifecycle:** `media_files.status` tracks `uploaded` -> `validated` -> `ready` (or `error`), paired with immutable `file_integrity_records` audit entries.

---

## 4. Relational Database Schema (17 Normalized Tables)

Defined in [`backend/migrations/versions/0001_initial_schema.py`](../backend/migrations/versions/0001_initial_schema.py) with UUID primary keys, foreign keys, indexes, unique constraints, and soft-delete timestamps (`deleted_at`):

| Domain | Tables |
| :--- | :--- |
| **Identity & Access** | `users`, `api_keys`, `audit_logs` |
| **Projects & Media Registry** | `projects`, `media_files`, `file_integrity_records` |
| **Transcription Pipeline** | `transcription_jobs`, `transcription_results`, `speakers`, `transcript_segments`, `transcript_words` |
| **Non-Destructive Editing & Exports** | `text_overlays`, `timeline_revisions`, `export_records` |
| **System & Worker Operations** | `model_registry`, `worker_status`, `system_events` |

---

## 5. Storage Layout

```text
storage/
├── originals/          # Immutable uploaded files: {media_uuid}/{sanitized_filename}
├── extracted_audio/    # Normalized 16kHz mono WAVs: {media_uuid}/extracted.wav
├── transcripts/        # Optional transcript artifact snapshots
├── exports/            # Generated exports: {result_uuid}/{export_uuid}.{ext}
├── temporary/          # Chunk staging + HuggingFace MLX cache (hf_cache/)
├── logs/               # backend.log, worker.log, frontend.log, pids/*.pid
└── backups/            # Timestamped PostgreSQL dumps + SHA-256 archives
```
