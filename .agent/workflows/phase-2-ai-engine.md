---
description: Phase 2 - Setup Python 3.12 venv via uv, install mlx-whisper, test Hindi/English/Hinglish, and run real benchmark
---

# PHASE 2: MLX WHISPER AI ENGINE & BENCHMARKING

Read `PROJECT_STATE.md` and `ENVIRONMENT_BASELINE.md` first, produce an Implementation Plan Artifact, and execute Phase 2.

## EXECUTION STEPS
1. **Isolated Python 3.12 Environment:**
   - Create `backend/.venv` using `uv venv --python /opt/homebrew/bin/python3.12 backend/.venv`.
   - Install `mlx`, `mlx-whisper`, `psutil`, `soundfile`, `numpy`, and VAD dependencies (`silero-vad` or `webrtcvad`).
2. **Reusable Transcription Engine (`backend/app/services/transcription_engine.py`):**
   - Implement singleton model loader for `mlx-community/whisper-large-v3-turbo` (configurable via env for `small`, `medium`, `large-v3`, `large-v3-turbo`).
   - Support Hindi, English, Hinglish, auto-detection, manual language override, audio normalization, VAD/silence handling, `word_timestamps=True`, `condition_on_previous_text=False`, and CPU fallback if Metal fails.
3. **Real Verification & Benchmark (`scripts/benchmark.sh` & `benchmarks/run_benchmark.py`):**
   - Generate or use a real speech audio clip (avoid synthetic silence) and run a genuine transcription verifying Hindi/English output and word-level timestamps.
   - Measure real Model Load Time, Audio Duration, Processing Duration, `RTF = Audio Duration / Processing Duration`, Peak Unified RAM, and CPU usage.
   - Log real results to `benchmarks/baseline_report.md` (zero fabricated numbers).
4. **Verification Gate:** Run the transcription smoke test and benchmark script; confirm exit code `0` and update `PROJECT_STATE.md`.
