---
description: Phase 6 - Connect Frontend and Backend end-to-end with live SSE progress, audio sync, and auth
---

# PHASE 6: END-TO-END INTEGRATION

Read `PROJECT_STATE.md` first, produce an Implementation Plan Artifact, and execute Phase 6.

## EXECUTION STEPS
1. **API Client & Auth Wiring:**
   - Connect React services to FastAPI `/api/v1` (JWT auth for dashboard, API key management for mobile/external clients).
   - Wire SSE/WebSocket client for live transcription progress bars and stage transitions (`queued -> processing -> aligning -> completed`).
2. **End-to-End Verification:**
   - Test uploading MP3/WAV/M4A/MP4 from the dashboard, verifying SHA-256 registry entry, running transcription, click-to-seek word playback, editing a segment/overlay without overwriting the original transcript, and exporting SRT/VTT/Timeline JSON.
3. **Verification Gate:** Confirm all 15 Final Success Criteria work locally. Update `PROJECT_STATE.md`.
