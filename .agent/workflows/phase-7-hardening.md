---
description: Phase 7 - Run full Pytest suite, 5-concurrent-upload load test, crash/restart recovery, and security audit
---

# PHASE 7: PRODUCTION HARDENING & LOAD TESTING

Read `PROJECT_STATE.md` first, produce an Implementation Plan Artifact, and execute Phase 7.

## EXECUTION STEPS
1. **Automated Test Suite:**
   - Run full `pytest` suite (uploads, SHA-256, duplicates, integrity check, extraction, transcription, timestamp invariants, exports, retry/cancel, auth, DB persistence).
   - Run frontend unit/component tests.
2. **Concurrency & Resilience Testing:**
   - Submit **5 simultaneous transcription requests** and verify they queue cleanly into the single MLX worker without OOM or duplicate model loads.
   - Restart FastAPI and the Celery worker mid-session and verify zero persisted data loss and stale-job recovery.
3. **Security Audit:**
   - Verify rate limiting, upload size/type limits, path traversal rejection, CORS restrictions, and zero leaked internal filesystem paths in API responses.
4. **Verification Gate:** Document test results and hardware limitations in `docs/HARDENING_REPORT.md` and update `PROJECT_STATE.md`.
