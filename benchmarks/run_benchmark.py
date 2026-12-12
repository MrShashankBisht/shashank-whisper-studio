"""Real speech verification & performance benchmark for MLX Whisper Engine.

Generates genuine English, Hindi, and Hinglish speech clips via macOS `say` +
FFmpeg (never synthetic silence), runs real MLX Whisper transcriptions, measures
Model Load Time, Audio Duration, Processing Duration, RTF (Audio / Processing),
Peak Unified RAM, and CPU usage, and writes factual results to
`benchmarks/baseline_report.md`.
"""

from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import psutil
import soundfile as sf

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.core.config import get_settings
from backend.app.services.transcription_engine import (
    TranscriptionEngine,
    TranscriptionResult,
)


def _run_cmd(cmd: List[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({' '.join(cmd)}): {proc.stderr.strip()}"
        )


def _generate_speech_samples(samples_dir: Path, ffmpeg_path: str) -> Dict[str, Path]:
    """Generate genuine 16 kHz mono WAV speech clips using macOS speech synthesis."""
    samples_dir.mkdir(parents=True, exist_ok=True)

    en_wav = samples_dir / "english_speech.wav"
    hi_wav = samples_dir / "hindi_speech.wav"
    hinglish_wav = samples_dir / "hinglish_speech.wav"

    en_text = (
        "Welcome to Whisper Studio running natively on Apple Silicon. "
        "This benchmark verifies real speech transcription, word level timestamps, "
        "and unified memory efficiency."
    )
    hi_text = (
        "नमस्ते, यह व्हिस्पर स्टूडियो का हिंदी परीक्षण है। "
        "आज हम अपनी आवाज़, शब्दों के समय और मॉडल की गति की जांच कर रहे हैं।"
    )

    # Generate English WAV
    en_aiff = samples_dir / "english_speech.aiff"
    _run_cmd(["say", "-v", "Samantha", "-o", str(en_aiff), en_text])
    _run_cmd(
        [
            ffmpeg_path,
            "-y",
            "-i",
            str(en_aiff),
            "-ac",
            "1",
            "-ar",
            "16000",
            str(en_wav),
        ]
    )
    en_aiff.unlink(missing_ok=True)

    # Generate Hindi WAV
    hi_aiff = samples_dir / "hindi_speech.aiff"
    _run_cmd(["say", "-v", "Lekha", "-o", str(hi_aiff), hi_text])
    _run_cmd(
        [
            ffmpeg_path,
            "-y",
            "-i",
            str(hi_aiff),
            "-ac",
            "1",
            "-ar",
            "16000",
            str(hi_wav),
        ]
    )
    hi_aiff.unlink(missing_ok=True)

    # Generate Hinglish WAV (Indian English + Hindi code-switched clips)
    part1_aiff = samples_dir / "hinglish_part1.aiff"
    part2_aiff = samples_dir / "hinglish_part2.aiff"
    part3_aiff = samples_dir / "hinglish_part3.aiff"
    part1_wav = samples_dir / "hinglish_part1.wav"
    part2_wav = samples_dir / "hinglish_part2.wav"
    part3_wav = samples_dir / "hinglish_part3.wav"

    _run_cmd(
        [
            "say",
            "-v",
            "Rishi",
            "-o",
            str(part1_aiff),
            "Hello team, aaj ka project update ready hai.",
        ]
    )
    _run_cmd(
        [
            "say",
            "-v",
            "Lekha",
            "-o",
            str(part2_aiff),
            "कृपया ऑडियो टाइमस्टैम्प और ट्रांसक्रिप्शन क्वालिटी चेक करें।",
        ]
    )
    _run_cmd(
        [
            "say",
            "-v",
            "Rishi",
            "-o",
            str(part3_aiff),
            "Thank you, let us deploy the pipeline after verification.",
        ]
    )

    for src, dst in [
        (part1_aiff, part1_wav),
        (part2_aiff, part2_wav),
        (part3_aiff, part3_wav),
    ]:
        _run_cmd(
            [
                ffmpeg_path,
                "-y",
                "-i",
                str(src),
                "-ac",
                "1",
                "-ar",
                "16000",
                str(dst),
            ]
        )
        src.unlink(missing_ok=True)

    # Concatenate with 0.35s natural silence gap between utterances
    p1, _ = sf.read(str(part1_wav), dtype="float32")
    p2, _ = sf.read(str(part2_wav), dtype="float32")
    p3, _ = sf.read(str(part3_wav), dtype="float32")
    gap = np.zeros(int(16000 * 0.35), dtype=np.float32)
    combined = np.concatenate([p1, gap, p2, gap, p3])
    sf.write(str(hinglish_wav), combined, 16000, subtype="PCM_16")

    for p in (part1_wav, part2_wav, part3_wav):
        p.unlink(missing_ok=True)

    # Verify non-silence on every sample
    for label, path in [
        ("english", en_wav),
        ("hindi", hi_wav),
        ("hinglish", hinglish_wav),
    ]:
        data, sr = sf.read(str(path), dtype="float32")
        if data.size == 0:
            raise RuntimeError(f"Generated {label} sample is empty (0 samples): {path}")
        rms = float(np.sqrt(np.mean(np.square(data))))
        if not np.isfinite(rms) or rms < 0.01:
            raise RuntimeError(f"Generated {label} sample has unexpectedly low RMS: {rms}")

    return {
        "english": en_wav,
        "hindi": hi_wav,
        "hinglish": hinglish_wav,
    }


def _verify_result_invariants(name: str, result: TranscriptionResult) -> None:
    if not result.text.strip():
        raise AssertionError(f"[{name}] Empty transcript returned.")
    if not result.segments:
        raise AssertionError(f"[{name}] No segments returned.")
    word_count = sum(len(seg.words) for seg in result.segments)
    if word_count == 0:
        raise AssertionError(f"[{name}] No word-level timestamps returned.")
    for seg in result.segments:
        if not (0.0 <= seg.start < seg.end <= result.metrics.audio_duration_sec + 0.05):
            raise AssertionError(
                f"[{name}] Segment timestamp invariant failed: {seg.start} .. {seg.end}"
            )
        for w in seg.words:
            if not (0.0 <= w.start < w.end <= result.metrics.audio_duration_sec + 0.05):
                raise AssertionError(
                    f"[{name}] Word timestamp invariant failed for '{w.word}': {w.start} .. {w.end}"
                )


def _get_chip_name() -> str:
    try:
        out = subprocess.check_output(
            ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
        ).strip()
        return out or platform.machine()
    except Exception:
        return platform.machine()


def _write_baseline_report(
    report_path: Path,
    runs: List[Dict[str, Any]],
    total_ram_gb: float,
    chip_name: str,
) -> None:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    cold_load_sec = max(r["result"].metrics.model_load_time_sec for r in runs)
    model_id = runs[0]["result"].metrics.model_id
    device = runs[0]["result"].metrics.device

    lines: List[str] = [
        "# Whisper Studio — MLX Whisper Baseline Benchmark Report",
        "",
        f"- **Measured At:** `{now_iso}`",
        f"- **Hardware:** `{chip_name}` (`{platform.machine()}`), `{total_ram_gb:.2f} GB` Unified RAM",
        f"- **OS / Python:** `macOS {platform.mac_ver()[0]}` / `Python {platform.python_version()}`",
        f"- **Model:** `{model_id}` (`word_timestamps=True`, `condition_on_previous_text=False`, `VAD=True`)",
        f"- **Execution Device:** `{device}` (CPU fallback used: `{any(r['result'].metrics.fallback_used for r in runs)}`)",
        f"- **Cold Model Load Time:** `{cold_load_sec:.4f} s`",
        "",
        "> **Formula Note:** `RTF = Audio Duration / Processing Duration` (higher means faster than real-time; e.g., `10.0x` means 10 seconds of audio transcribed in 1 second).",
        "",
        "## Benchmark Runs (Measured)",
        "",
        "| Run | Language Mode | Detected Lang | Audio (s) | Speech VAD (s) | Load (s) | Processing (s) | RTF (Audio/Proc) | Peak RSS (MB) | MLX Peak (MB) | Process CPU (%) | Words |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for run in runs:
        res: TranscriptionResult = run["result"]
        m = res.metrics
        word_count = sum(len(s.words) for s in res.segments)
        mlx_peak = f"{m.mlx_peak_memory_mb:.2f}" if m.mlx_peak_memory_mb is not None else "Unavailable"
        lines.append(
            f"| {run['label']} | `{res.language_mode}` | `{res.detected_language or 'none'}` | "
            f"{m.audio_duration_sec:.2f} | {m.speech_duration_sec:.2f} | "
            f"{m.model_load_time_sec:.4f} | {m.processing_duration_sec:.4f} | "
            f"**{m.rtf:.2f}x** | {m.peak_rss_mb:.2f} | {mlx_peak} | {m.cpu_percent:.1f} | {word_count} |"
        )

    lines.extend(["", "## Sample Transcripts & Word Timestamps", ""])

    for run in runs:
        res = run["result"]
        lines.append(f"### {run['label']} (`{res.language_mode}` -> `{res.detected_language}`)")
        lines.append(f"- **Audio File:** `{run['audio_path']}`")
        lines.append(f"- **Transcript:** {res.text}")
        first_words = [w for s in res.segments for w in s.words][:8]
        if first_words:
            formatted = ", ".join(
                f"`{w.word}` [{w.start:.2f}s–{w.end:.2f}s]" for w in first_words
            )
            lines.append(f"- **Sample Word Timestamps (first {len(first_words)}):** {formatted}")
        lines.append("")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run real MLX Whisper transcription benchmark."
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Model repo ID or alias (small, medium, large-v3, large-v3-turbo).",
    )
    parser.add_argument(
        "--report",
        default=str(PROJECT_ROOT / "benchmarks" / "baseline_report.md"),
        help="Path to write Markdown benchmark report.",
    )
    args = parser.parse_args()

    settings = get_settings()
    samples_dir = settings.storage_temporary_dir / "benchmark_samples"
    samples = _generate_speech_samples(samples_dir, settings.ffmpeg_path)

    engine = TranscriptionEngine.get_instance(settings=settings)
    runs: List[Dict[str, Any]] = []

    run_specs = [
        ("English (Cold Load + Auto-Detect)", samples["english"], "auto"),
        ("English (Warm Cache, Manual EN)", samples["english"], "en"),
        ("Hindi (Warm Cache, Manual HI)", samples["hindi"], "hi"),
        ("Hinglish (Warm Cache, Mixed HI/EN)", samples["hinglish"], "hinglish"),
    ]

    for label, audio_path, lang in run_specs:
        print(f"Running: {label} -> {audio_path.name} (language={lang})")
        result = engine.transcribe(
            audio_path,
            model=args.model,
            language=lang,
            word_timestamps=True,
            condition_on_previous_text=False,
            enable_vad=True,
        )
        _verify_result_invariants(label, result)
        m = result.metrics
        print(
            f"  [OK] device={m.device} load={m.model_load_time_sec:.3f}s "
            f"audio={m.audio_duration_sec:.2f}s proc={m.processing_duration_sec:.3f}s "
            f"RTF={m.rtf:.2f}x peak_rss={m.peak_rss_mb:.1f}MB "
            f"text='{result.text[:75]}...'"
        )
        runs.append(
            {
                "label": label,
                "audio_path": str(audio_path.relative_to(PROJECT_ROOT)),
                "result": result,
            }
        )

    total_ram_gb = psutil.virtual_memory().total / (1024.0**3)
    chip_name = _get_chip_name()
    report_path = Path(args.report)
    _write_baseline_report(report_path, runs, total_ram_gb, chip_name)
    print(f"Benchmark report written to {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
