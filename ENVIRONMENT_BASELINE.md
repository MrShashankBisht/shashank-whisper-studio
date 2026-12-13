# Whisper Studio — Environment Baseline

Verified during Phase 1 inspection on `2026-12-13` (originally in `/Users/shashank/Antigravity/whisper-studio-antigravity-pack`, configured for `/Users/shashank/Antigravity/shashank-whisper-studio`).

## 1. Hardware & Operating System
| Component | Verified Value | Notes |
| --- | --- | --- |
| **Machine** | MacBook Air (Apple Silicon) | Native ARM64 (`aarch64-apple-darwin`) |
| **Chip / GPU** | Apple M5 | Apple Metal GPU used natively via MLX |
| **Unified Memory** | 16 GB (`17,179,869,184` bytes) | Single-model worker constraint (`--pool=solo --concurrency=1`) |
| **OS** | macOS `27.0` (Build `26A428`) | — |
| **Disk (`/System/Volumes/Data`)** | 460 GiB total / 329 GiB used / 76 GiB free (82% used) | ~76–79 GiB available headroom for models, venv, and media |

## 2. Verified Toolchain
| Tool | Version | Binary Path | Notes |
| --- | --- | --- | --- |
| **Python (Project)** | `3.12.13` | `/opt/homebrew/bin/python3.12` | Managed via `uv` (`uv venv --python /opt/homebrew/bin/python3.12`) |
| **System Python** | `3.9.6` | `/usr/bin/python3` | Never modified |
| **`uv`** | `0.12.15` (`d35f1f270 2026-09-15`) | `/Users/shashank/.local/bin/uv` | Fast Python environment & dependency manager |
| **FFmpeg** | `9.0.2` | `/opt/homebrew/bin/ffmpeg` | Built with Apple clang `21.0.0` |
| **FFprobe** | `9.0.2` | `/opt/homebrew/bin/ffprobe` | Media metadata probing (`duration`, `fps`, `start_time`) |
| **Node.js** | `v26.13.0` | `/Users/shashank/.nvm/versions/node/v26.13.0/bin/node` | Managed via NVM |
| **npm** | `11.20.0` | NVM alongside Node v26.13.0 | Frontend dependency & build tool |
| **Docker CLI** | `29.5.3` (build `d1c06ef6b4`) | `/opt/homebrew/bin/docker` | Daemon currently stopped (`DOCKER_RUNNING=false`); start Docker Desktop/OrbStack before Phase 3 |

## 3. Port Allocation & Conflict Resolution
| Service | Host Port | Container Port | Status at Baseline | Strategy |
| --- | --- | --- | --- | --- |
| **Host PostgreSQL (Existing)** | `5432` | — | **IN USE** (`postgres` PID `2138` on IPv4/IPv6 localhost) | Leave completely untouched |
| **Docker PostgreSQL 16 (Whisper Studio)** | `5433` | `5432` | **FREE** | Map Docker Postgres to `5433:5432` |
| **Docker Redis 7 (Whisper Studio)** | `6379` | `6379` | **FREE** | Map Docker Redis to `6379:6379` |
| **FastAPI Backend (Native)** | `8000` | — | **FREE** | Run natively on macOS using `backend/.venv` |
| **Vite Frontend (Native)** | `5173` | — | **FREE** | Run natively on macOS via Node/Vite |

## 4. Runtime Execution Topology
- **Native macOS (Apple Metal GPU access):**
  - FastAPI API server (`uvicorn` on `:8000`)
  - Celery MLX Whisper worker (`--pool=solo --concurrency=1` so only one Whisper model instance is resident in 16 GB Unified RAM)
  - FFmpeg / FFprobe media extraction & probing
  - React + Vite frontend (`:5173` during development)
- **Docker Compose:**
  - PostgreSQL 16 (`5433:5432`, persistent named volume + healthcheck)
  - Redis 7 (`6379:6379`, persistent named volume + healthcheck)
  - Future optional Nginx reverse proxy config (`infrastructure/nginx`)

## 5. Non-Negotiable Guardrails
1. **No CUDA / NVIDIA:** Use Apple Silicon MLX (`mlx-community/whisper-large-v3-turbo` default).
2. **Memory Safety:** Singleton model load per worker process; Celery `--pool=solo --concurrency=1`.
3. **SHA-256 + UUID Registry:** Stream-hash every upload in chunks; never overwrite originals; prevent path traversal; store UUID + storage path as primary identity alongside SHA-256.
4. **Honest Timestamps & Benchmarks:** Never fabricate word timestamps by evenly dividing sentence durations, and never fabricate benchmark or hardware metrics.
5. **Durable State:** PostgreSQL is the source of truth for job lifecycle states (`uploaded`, `validated`, `queued`, `processing`, `aligning`, `completed`, `failed`, `cancelled`).
