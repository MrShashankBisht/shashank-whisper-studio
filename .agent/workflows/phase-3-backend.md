---
description: Phase 3 - Build FastAPI, Docker Postgres (5433) + Redis (6379), Alembic 17-table schema, SHA-256 registry, and Celery worker
---

# PHASE 3: BACKEND, DATABASE, SHA-256 REGISTRY & NATIVE WORKER

Read `PROJECT_STATE.md` and `ENVIRONMENT_BASELINE.md` first, produce an Implementation Plan Artifact, and execute Phase 3.

## EXECUTION STEPS
1. **Docker Compose (`docker-compose.yml`):**
   - Configure PostgreSQL 16 mapped to **`5433:5432`** (avoiding host port 5432 conflict) and Redis 7 on `6379:6379` with persistent named volumes and healthchecks.
   - Verify Docker daemon is running before bringing containers up; if not running, pause and instruct the user to start Docker Desktop/OrbStack.
2. **Database Schema & Alembic Migrations (17 Normalized Tables, UUID PKs):**
   - `users`, `projects`, `media_files`, `file_integrity_records`, `transcription_jobs`, `transcription_results`, `transcript_segments`, `transcript_words`, `speakers`, `text_overlays`, `timeline_revisions`, `export_records`, `model_registry`, `worker_status`, `system_events`, `audit_logs`, `api_keys`.
   - Include foreign keys, indexes, unique constraints, timestamps, and soft-delete columns.
3. **Streaming SHA-256 File Registry (`backend/app/services/file_registry.py`):**
   - Stream-read uploads in chunks to compute SHA-256 without loading into RAM.
   - Enforce filename sanitization, MIME/type validation, size limits, atomic writes, and path-traversal protection.
   - Support duplicate detection via SHA-256 while keeping UUID + storage path as primary identity.
4. **FastAPI `/api/v1` & Native Celery MLX Worker:**
   - Implement all `/api/v1` endpoints (`health`, `files`, `transcriptions`, `segments`, `exports`, `projects`) with Pydantic schemas, pagination, idempotency keys, API key + JWT auth, and SSE progress streaming.
   - Configure native macOS Celery worker (`--pool=solo --concurrency=1`, `task_acks_late=True`, heartbeat updates, stale job recovery).
5. **Verification Gate:** Run Alembic migrations, start FastAPI + Celery worker, verify `GET /api/v1/health/ready` returns `200`, and update `PROJECT_STATE.md`.
