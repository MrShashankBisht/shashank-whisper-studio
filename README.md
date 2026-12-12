# Whisper Studio — Antigravity Multi-Agent Orchestration Pack

## Pre-Flight Notes (From Your Machine Inspection)
- **Python 3.12.13** and **uv 0.12.15** are already installed.
- **FFmpeg 9.0.2** and **Node v26.13.0** are already installed.
- **Port 5432 is in use:** Workflows automatically map Docker PostgreSQL to **`5433:5432`** so your existing local Postgres is untouched.
- **Docker daemon is currently stopped:** Start Docker Desktop / OrbStack before running `/phase-3-backend`.

## Quick Setup
1. Create an empty `whisper-studio` folder and copy `agent/` and `install.sh` into it.
2. Run in terminal:
   ```bash
   chmod +x install.sh && ./install.sh
   ```
3. Open `whisper-studio` in **Google Antigravity** (Planning Mode) and run sequentially:
   - `/phase-1-inspect`
   - `/phase-2-ai-engine`
   - `/phase-3-backend`
   - `/phase-4-media-exports`
   - `/phase-5-frontend`
   - `/phase-6-integration`
   - `/phase-7-hardening`
   - `/phase-8-delivery`
