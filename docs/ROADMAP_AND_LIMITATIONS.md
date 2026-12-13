# Whisper Studio — Known Limitations & Future Roadmap

## 1. Verified Known Limitations

1. **16 GB Unified RAM Single-Worker Constraint:**
   - Loading `mlx-community/whisper-large-v3-turbo` requires `~1.74 GB` process RSS / `~2.09 GB` MLX peak memory on Apple M5 (`benchmarks/baseline_report.md`).
   - Celery must run with `--pool=solo --concurrency=1` and singleton model caching. Increasing concurrency or running parallel MLX workers on a 16 GB machine risks Unified Memory exhaustion and swap thrashing.
2. **Unmeasurable Apple Silicon GPU Telemetry:**
   - Standard user-space macOS APIs (`psutil`) do not expose Apple Metal GPU utilization percentage or GPU die temperature without privileged `powermetrics`.
   - `/api/v1/health/system` and the System Monitoring UI explicitly display `"Unavailable"` rather than estimating or fabricating telemetry values.
3. **Host Port `5432` Collision:**
   - Host port `5432` is occupied by an existing local PostgreSQL service. Whisper Studio's Docker Compose maps PostgreSQL 16 exclusively to `127.0.0.1:5433:5432`.
4. **Word Timestamp Availability & Language Code-Switching:**
   - Word timestamps depend on cross-attention alignment from Whisper; when disabled or unavailable for specific segments, Whisper Studio refuses to invent evenly divided word timestamps and reports `timing_granularity` honestly as `"partial"` or `"segment"`.
   - Hinglish audio (mixed Hindi/English) uses `language=None` with a priming prompt (`DEFAULT_HINGLISH_PROMPT`) and may transcribe Romanized or Devanagari words depending on acoustic phrasing.
5. **Local Filesystem Storage & Single-Host Topology:**
   - Media originals, extracted WAVs, and exports currently live on local APFS under `./storage/`. Multi-host horizontal scaling requires shared object storage.
6. **Development Frontend Server & TLS:**
   - `scripts/start.sh` launches Vite's dev server on `127.0.0.1:5173` for local studio use. Production multi-user exposure requires serving the built `frontend/dist/` bundle behind a TLS-terminating reverse proxy (`infrastructure/nginx/`).

---

## 2. Future Roadmap

### Phase A: S3-Compatible Object Storage Migration
- **Goal:** Decouple media persistence from single-node APFS so multiple API/worker nodes can access uploads and exports reliably.
- **Design Plan:**
  - Introduce a `StorageBackend` protocol in `backend/app/services/storage.py` (`LocalStorageBackend` and `S3StorageBackend` using `boto3` / `aioboto3` with MinIO or AWS S3).
  - Keep `MediaFile.storage_path` relative (`originals/{uuid}/{filename}`) and add an optional `storage_uri` / `storage_provider` field in `MediaFile.metadata_json` or a migration.
  - Stream multipart uploads directly through SHA-256 hashing into S3 multipart upload parts without buffering whole files in RAM, and issue short-lived pre-signed download URLs or streamed proxy responses.

### Phase B: Speaker Diarization (`speakers` Table Integration)
- **Goal:** Automatically attribute segments to distinct speakers (`Speaker 1`, `Speaker 2`, etc.) and support custom speaker renaming in the Timeline Editor.
- **Design Plan:**
  - Note that the PostgreSQL schema already includes the normalized `speakers` table and `transcript_segments.speaker_id` foreign key (`0001_initial_schema.py`).
  - Integrate an Apple Silicon–compatible diarization stage (e.g., `pyannote.audio` / CoreML or MLX speaker embeddings + agglomerative clustering) executed sequentially *after* MLX Whisper completes and releases peak inference buffers to stay within the 16 GB RAM budget.
  - Expose `PATCH /api/v1/segments/speakers/{speaker_id}` and speaker color badges in the Timeline Editor and `.srt` / `.vtt` / `.timeline.json` exports.

### Phase C: Multi-Node Worker Pool & Production Reverse Proxy
- **Goal:** Scale transcription throughput across multiple Apple Silicon Mac Minis / Mac Studios on a LAN.
- **Design Plan:**
  - Point remote MLX workers to shared PostgreSQL, Redis, and S3 storage while keeping `--pool=solo --concurrency=1` per Mac node.
  - Add production Nginx config (`infrastructure/nginx/`) serving `frontend/dist/`, proxying `/api/v1` with `proxy_buffering off` for SSE streams and `client_max_body_size 2048m` for large media uploads.

### Phase D: Custom Vocabulary & Domain Glossary Biasing
- Support project-level vocabulary lists stored in `projects.settings_json` that automatically populate `initial_prompt` for domain jargon, Indian names, and technical acronyms.
