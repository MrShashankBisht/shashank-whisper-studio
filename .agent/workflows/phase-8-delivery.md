---
description: Phase 8 - Finalize operational scripts (setup, start, stop, health, benchmark), backup/restore docs, and final delivery
---

# PHASE 8: OPERATIONAL SCRIPTS & FINAL DELIVERY

Read `PROJECT_STATE.md` first, produce an Implementation Plan Artifact, and execute Phase 8.

## EXECUTION STEPS
1. **Operational Scripts (`scripts/`):**
   - `setup.sh`: Creates Python 3.12 venv via `uv`, installs backend & frontend deps, runs Alembic migrations.
   - `start.sh`: Starts Docker Compose (Postgres on 5433, Redis on 6379), native FastAPI, native Celery MLX worker, and Vite frontend.
   - `stop.sh`: Gracefully stops native processes and Docker services.
   - `health.sh`: Checks Postgres, Redis, FastAPI `/health/ready`, MLX model status, and worker heartbeat.
   - `benchmark.sh`: Runs the MLX Whisper benchmark suite.
   - `backup.sh`: Dumps PostgreSQL and archives storage metadata.
2. **Documentation (`README.md` & `docs/`):**
   - Architecture diagram, OpenAPI docs guide, native-vs-Docker breakdown, restore documentation, benchmark report, known limitations, and future roadmap (S3 migration, diarization).
3. **Final Verification Gate:**
   - Run `./scripts/stop.sh && ./scripts/start.sh && ./scripts/health.sh` and confirm all checks pass.
   - Mark Phase 8 complete in `PROJECT_STATE.md`.
