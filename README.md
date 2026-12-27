# Whisper Studio

**Self-hosted Apple Silicon AI transcription and media intelligence platform.**

Whisper Studio pairs native macOS **Apple Metal MLX Whisper** (`mlx-community/whisper-large-v3-turbo` default) and **FFmpeg/FFprobe** processing with a durable **PostgreSQL 16 + Redis 7** backend, a streaming **SHA-256 + UUID file registry**, non-destructive **Timeline Editing**, and 6 deterministic export formats (`JSON`, `SRT`, `VTT`, `TXT`, `CSV`, and **Editing Timeline JSON**).

---

## Architecture Overview

```mermaid
flowchart LR
    User["Browser / API Client"] -->|":5173 (Vite Dev UI)"| Frontend["React + TypeScript + Tailwind<br/>(Native macOS Node v26)"]
    User -->|":8000 /api/v1 & /docs"| API["FastAPI + Uvicorn<br/>(Native macOS Python 3.12)"]
    Frontend -->|"/api/v1 + SSE"| API

    API -->|"Async SQLAlchemy (5433)"| PG[("PostgreSQL 16<br/>Docker 127.0.0.1:5433->5432<br/>17 Normalized Tables")]
    API -->|"Enqueue & SSE Pub/Sub (6379)"| Redis[("Redis 7<br/>Docker 127.0.0.1:6379")]
    API <-->|"Streaming SHA-256 & Exports"| Storage[("Local Storage<br/>./storage/")]

    Redis -->|"Task Queue"| Worker["Celery MLX Worker<br/>(Native macOS, --pool=solo --concurrency=1)"]
    Worker -->|"Sync SQLAlchemy (5433)"| PG
    Worker <-->|"16kHz Mono WAV Extraction"| FFmpeg["FFmpeg / FFprobe 9.0.2<br/>(Native macOS)"]
    Worker -->|"Metal GPU Singleton"| MLX["MLX Whisper<br/>whisper-large-v3-turbo"]
    Worker <-->|"Read Audio / Persist Artifacts"| Storage
```

### Native vs. Docker Execution Breakdown

| Component | Execution Mode | Host Port | Rationale |
| :--- | :--- | :--- | :--- |
| **MLX Whisper Worker** | **Native macOS** (`backend/.venv`, Celery `--pool=solo --concurrency=1`) | — | Docker Desktop Linux VMs on macOS cannot access the Apple Silicon Metal GPU. Native execution provides full Metal acceleration and enforces a single-model-in-RAM ceiling on 16 GB Unified Memory. |
| **FastAPI Backend** | **Native macOS** (`uvicorn`, Python 3.12 via `uv`) | `127.0.0.1:8000` | Low-latency local file streaming, SSE progress, FFprobe inspection, and zero container bind-mount overhead for large media files. |
| **FFmpeg / FFprobe** | **Native macOS** (`/opt/homebrew/bin/ffmpeg`) | — | Uses native ARM64 builds (`9.0.2`) for fast 16 kHz mono WAV extraction and container stream-offset probing. |
| **React + Vite Dashboard** | **Native macOS** (`frontend/`, Node v26) | `127.0.0.1:5173` | Instant HMR development UI with audio/video playback, word-level click-to-seek, and non-destructive timeline editing. |
| **PostgreSQL 16** | **Docker Compose** (`postgres:16-alpine`) | `127.0.0.1:5433` -> `5432` | Containerized durable state with named volume (`whisper_studio_postgres_data`) and healthchecks; mapped to **`5433`** so an existing local Postgres instance on `5432` remains untouched. |
| **Redis 7** | **Docker Compose** (`redis:7-alpine`) | `127.0.0.1:6379` -> `6379` | Containerized Celery broker, result backend, and SSE event pub/sub with AOF persistence (`whisper_studio_redis_data`). |

---

## Quick Start (Apple Silicon macOS)

> **Prerequisite:** Ensure **Docker Desktop** (or OrbStack) is running before running setup or start scripts.

```bash
# 1. Bootstrap Python 3.12 venv (uv), frontend deps, storage dirs, and Alembic migrations
./scripts/setup.sh

# 2. Start Docker Postgres (5433) + Redis (6379), FastAPI (:8000), Celery MLX Worker, and Vite UI (:5173)
./scripts/start.sh

# 3. Verify Postgres, Redis, /api/v1/health/ready, MLX runtime, and worker heartbeat
./scripts/health.sh

# 4. Gracefully stop native processes and Docker services
./scripts/stop.sh
```

Once running:
- **Web Dashboard:** `http://localhost:5173`
- **Swagger / OpenAPI Docs:** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`
- **Readiness Probe:** `http://127.0.0.1:8000/api/v1/health/ready`

---

## Operational Scripts (`scripts/`)

| Script | Purpose | Key Options |
| :--- | :--- | :--- |
| `scripts/setup.sh` | Verifies host toolchain (`python3.12`, `uv`, `ffmpeg`, `node`, `docker`), copies `.env.example` to `.env` if absent, creates `backend/.venv`, installs backend & frontend dependencies, starts Postgres/Redis, and runs `alembic upgrade head`. | `--skip-migrations` |
| `scripts/start.sh` | Starts Docker Compose (`postgres`, `redis`), waits for healthchecks, applies Alembic migrations, launches native `uvicorn`, Celery MLX worker (`--pool=solo --concurrency=1`), and Vite frontend, and verifies `/api/v1/health/ready`. | — |
| `scripts/stop.sh` | Gracefully sends `SIGTERM` to Vite, Celery worker (allowing `worker_shutdown` DB status update), and FastAPI, cleans PID files, and stops Docker Compose containers without deleting volumes. | — |
| `scripts/health.sh` | Checks Docker Postgres (`5433`), Docker Redis (`6379`), FastAPI `/api/v1/health/ready`, worker heartbeat freshness, MLX Metal/model cache status, and Vite UI reachability. | — |
| `scripts/benchmark.sh` | Runs the real-speech Apple Silicon MLX Whisper benchmark suite (`benchmarks/run_benchmark.py`) and updates `benchmarks/baseline_report.md`. | Pass-through args (`--help`, etc.) |
| `scripts/backup.sh` | Dumps PostgreSQL (`db.dump` custom format + `db.sql.gz`), archives `storage/transcripts` and `storage/exports`, and generates SHA-256 manifests under `storage/backups/`. | `--include-media`, `--output-dir PATH` |

---

## Measured Apple Silicon Benchmark Highlights

Measured on **MacBook Air (Apple M5, 16 GB Unified RAM, macOS 27.0, Python 3.12.13)** using `mlx-community/whisper-large-v3-turbo` (`word_timestamps=True`, `condition_on_previous_text=False`, `VAD=True`) — full details in [`benchmarks/baseline_report.md`](benchmarks/baseline_report.md):

| Run | Mode -> Detected | Audio (s) | Load (s) | Proc (s) | RTF (Audio/Proc) | Peak RSS (MB) | MLX Peak (MB) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| English (Cold Load) | `auto` -> `en` | 10.38 | 0.5693 | 1.6868 | **6.15x** | 1735.36 | 2087.73 |
| English (Warm Cache) | `en` -> `en` | 10.38 | 0.0000 | 0.7827 | **13.26x** | 1735.36 | 2087.53 |
| Hindi (Warm Cache) | `hi` -> `hi` | 8.33 | 0.0000 | 1.0745 | **7.75x** | 1735.36 | 2087.42 |
| Hinglish (Warm Cache) | `hinglish` -> `en` | 12.20 | 0.0000 | 1.1243 | **10.85x** | 1735.36 | 2087.81 |

---

## Documentation Index

- **[System Architecture & Native-vs-Docker Guide](docs/ARCHITECTURE.md)**
- **[Multi-Environment Deployment, Nginx & Hybrid CloudFront Routing](docs/DEPLOYMENT_AND_CICD.md)**
- **[OpenAPI & REST/SSE API Guide](docs/API_GUIDE.md)**
- **[Export Schema & Editing Timeline JSON Guide](docs/EXPORT_SCHEMA.md)**
- **[Backup & Disaster Recovery Restore Runbook](docs/BACKUP_RESTORE.md)**
- **[Production Hardening & Security Audit Report](docs/HARDENING_REPORT.md)**
- **[Baseline MLX Whisper Benchmark Report](benchmarks/baseline_report.md)**
- **[Known Limitations & Future Roadmap](docs/ROADMAP_AND_LIMITATIONS.md)**
