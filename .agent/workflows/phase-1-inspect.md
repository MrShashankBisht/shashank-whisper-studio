---
description: Phase 1 - Record verified machine baseline, create directory scaffold, and initialize PROJECT_STATE.md
---

# PHASE 1: ENVIRONMENT BASELINE & PROJECT SCAFFOLD

## EXECUTION STEPS
1. **Create `ENVIRONMENT_BASELINE.md`:** Document the verified machine specs (Apple M5, 16 GB RAM, macOS 27.0, 79 GiB free, Python 3.12.13 via `uv`, FFmpeg 9.0.2, Node v26.13.0, Docker 29.5.3, Port 5432 in use -> Docker Postgres mapped to `5433:5432`).
2. **Create Modular Directory Structure:**
   - `backend/app/{api,core,models,schemas,services,workers,repositories,middleware,utils}`
   - `backend/migrations`, `backend/tests`
   - `frontend/src/{components,pages,layouts,hooks,services,types,charts,timeline}`
   - `storage/{originals,extracted_audio,transcripts,exports,temporary,logs}`
   - `infrastructure/{docker,nginx,postgres,redis}`
   - `scripts/`, `benchmarks/`, `docs/`, `examples/`
3. **Create `.env.example` and `PROJECT_STATE.md`:**
   - Include environment variables for Postgres (port `5433`), Redis (`6379`), MLX model (`mlx-community/whisper-large-v3-turbo`), storage paths, and JWT/API key secrets.
   - Create Phase 1–8 checklists in `PROJECT_STATE.md`.
4. **Verification Gate:** Confirm directory tree and `PROJECT_STATE.md` exist. Mark Phase 1 complete.
