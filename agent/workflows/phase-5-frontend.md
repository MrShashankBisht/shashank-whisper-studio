---
description: Phase 5 - Build React + TypeScript + Vite + Tailwind + Recharts dark Web Dashboard (all 7 pages)
---

# PHASE 5: WEB DASHBOARD (REACT + TYPESCRIPT + VITE + TAILWIND)

Read `PROJECT_STATE.md` first, produce an Implementation Plan Artifact, and execute Phase 5.

## EXECUTION STEPS
1. **Scaffold Frontend (`frontend/`):**
   - Initialize React + TypeScript + Vite + Tailwind CSS + Lucide Icons + Recharts with a sleek dark professional theme and clean typography.
2. **Implement All 7 Required Pages:**
   - **A. Overview Dashboard:** KPI cards (files, jobs, audio hours, speed, queue, loaded model, RAM/CPU/storage) + Recharts visualizations (daily volume, audio hours, processing trends, success/failure rate, model distribution).
   - **B. File Manager:** Searchable/filterable/paginated table showing UUID, SHA-256, size, duration, status, integrity verification trigger, and download.
   - **C. Transcription Requests:** Full job lifecycle table (Job ID, file, model, language, queue wait, processing time, status, errors) linking to detail view.
   - **D. Transcription Detail Page:** Audio/video player with click-to-seek words, live synchronized word/segment highlighting, search, confidence display, and export buttons.
   - **E. Timeline Editor:** Audio waveform, segment blocks, word markers, text overlay tracks, segment edit/split/merge, overlay creation/preview, non-destructive revision history, and timeline JSON export.
   - **F. System Monitoring:** Model status, RAM/CPU/disk/queue/worker metrics (explicitly showing "Unavailable" for unmeasurable hardware stats rather than faking values).
   - **G. Settings:** Model/language defaults, inference/queue/storage config, API key management, retention policy, and logging level.
3. **Verification Gate:** Run `npm run build` and TypeScript typecheck (`npx tsc --noEmit`) with zero errors. Update `PROJECT_STATE.md`.
