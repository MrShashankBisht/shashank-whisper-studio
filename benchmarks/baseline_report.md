# Whisper Studio — MLX Whisper Baseline Benchmark Report

- **Measured At:** `2026-12-12 20:59:53 UTC`
- **Hardware:** `Apple M5` (`arm64`), `16.00 GB` Unified RAM
- **OS / Python:** `macOS 27.0` / `Python 3.12.13`
- **Model:** `mlx-community/whisper-large-v3-turbo` (`word_timestamps=True`, `condition_on_previous_text=False`, `VAD=True`)
- **Execution Device:** `gpu` (CPU fallback used: `False`)
- **Cold Model Load Time:** `0.5693 s`

> **Formula Note:** `RTF = Audio Duration / Processing Duration` (higher means faster than real-time; e.g., `10.0x` means 10 seconds of audio transcribed in 1 second).

## Benchmark Runs (Measured)

| Run | Language Mode | Detected Lang | Audio (s) | Speech VAD (s) | Load (s) | Processing (s) | RTF (Audio/Proc) | Peak RSS (MB) | MLX Peak (MB) | Process CPU (%) | Words |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| English (Cold Load + Auto-Detect) | `auto` | `en` | 10.38 | 10.38 | 0.5693 | 1.6868 | **6.15x** | 1735.36 | 2087.73 | 52.7 | 22 |
| English (Warm Cache, Manual EN) | `en` | `en` | 10.38 | 10.38 | 0.0000 | 0.7827 | **13.26x** | 1735.36 | 2087.53 | 8.6 | 22 |
| Hindi (Warm Cache, Manual HI) | `hi` | `hi` | 8.33 | 8.33 | 0.0000 | 1.0745 | **7.75x** | 1735.36 | 2087.42 | 13.2 | 23 |
| Hinglish (Warm Cache, Mixed HI/EN) | `hinglish` | `en` | 12.20 | 12.20 | 0.0000 | 1.1243 | **10.85x** | 1735.36 | 2087.81 | 8.0 | 26 |

## Sample Transcripts & Word Timestamps

### English (Cold Load + Auto-Detect) (`auto` -> `en`)
- **Audio File:** `storage/temporary/benchmark_samples/english_speech.wav`
- **Transcript:** Welcome to Whisper Studio running natively on Apple Silicon. This benchmark verifies real speech transcription, word-level timestamps, and unified memory efficiency.
- **Sample Word Timestamps (first 8):** `Welcome` [0.00s–0.32s], `to` [0.32s–0.52s], `Whisper` [0.52s–0.86s], `Studio` [0.86s–1.26s], `running` [1.26s–1.62s], `natively` [1.62s–2.16s], `on` [2.16s–2.34s], `Apple` [2.34s–2.62s]

### English (Warm Cache, Manual EN) (`en` -> `en`)
- **Audio File:** `storage/temporary/benchmark_samples/english_speech.wav`
- **Transcript:** Welcome to Whisper Studio running natively on Apple Silicon. This benchmark verifies real speech transcription, word-level timestamps, and unified memory efficiency.
- **Sample Word Timestamps (first 8):** `Welcome` [0.00s–0.32s], `to` [0.32s–0.52s], `Whisper` [0.52s–0.86s], `Studio` [0.86s–1.26s], `running` [1.26s–1.62s], `natively` [1.62s–2.16s], `on` [2.16s–2.34s], `Apple` [2.34s–2.62s]

### Hindi (Warm Cache, Manual HI) (`hi` -> `hi`)
- **Audio File:** `storage/temporary/benchmark_samples/hindi_speech.wav`
- **Transcript:** नमस्ते, यह वहिस्पर स्थूदियों का हिंदी परिक्षन है. आज हम अपनी आवास, शब्दों के समय और मौदल की गतिकी जाच कर रहे हैं.
- **Sample Word Timestamps (first 8):** `नमस्ते,` [0.00s–0.54s], `यह` [0.72s–1.00s], `वहिस्पर` [1.00s–1.42s], `स्थूदियों` [1.42s–1.96s], `का` [1.96s–2.12s], `हिंदी` [2.12s–2.40s], `परिक्षन` [2.40s–2.92s], `है.` [2.92s–3.12s]

### Hinglish (Warm Cache, Mixed HI/EN) (`hinglish` -> `en`)
- **Audio File:** `storage/temporary/benchmark_samples/hinglish_speech.wav`
- **Transcript:** Hello team, aaj ka project update ready hai. Kripia audio timers tank or transcription quality check kare. Thank you, let us deploy the pipeline after verification.
- **Sample Word Timestamps (first 8):** `Hello` [0.00s–0.20s], `team,` [0.20s–0.56s], `aaj` [0.92s–1.16s], `ka` [1.16s–1.34s], `project` [1.34s–1.80s], `update` [1.80s–2.16s], `ready` [2.16s–2.60s], `hai.` [2.60s–2.84s]
