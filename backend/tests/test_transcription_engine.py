"""Unit and smoke tests for the MLX Whisper TranscriptionEngine."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import patch

import numpy as np
import pytest

from backend.app.core.config import Settings
from backend.app.services.transcription_engine import (
    TranscriptionEngine,
    detect_speech_segments,
    normalize_audio,
    resolve_language_options,
    resolve_model_id,
    sanitize_segments,
)


def _has_metal_device() -> bool:
    if os.environ.get("RUN_MLX_SMOKE") != "1":
        return False
    try:
        import mlx.core as mx

        return bool(getattr(mx.metal, "is_available", lambda: False)())
    except Exception:
        return False


def test_singleton_identity() -> None:
    TranscriptionEngine.reset_instance()
    try:
        eng1 = TranscriptionEngine.get_instance()
        eng2 = TranscriptionEngine.get_instance()
        assert eng1 is eng2
    finally:
        TranscriptionEngine.reset_instance()


def test_resolve_model_id_aliases_and_validation() -> None:
    settings = Settings()
    assert (
        resolve_model_id("large-v3-turbo", settings)
        == "mlx-community/whisper-large-v3-turbo"
    )
    assert resolve_model_id("small", settings) == "mlx-community/whisper-small"
    assert resolve_model_id(None, settings) == settings.mlx_default_model

    with pytest.raises(ValueError):
        resolve_model_id("nonexistent/unsupported-model", settings)


def test_resolve_language_options() -> None:
    assert resolve_language_options("auto", None) == (None, "auto", None)
    assert resolve_language_options("english", None) == ("en", "en", None)
    assert resolve_language_options("hi", None) == ("hi", "hi", None)

    lang, mode, prompt = resolve_language_options("hinglish", None)
    assert lang is None
    assert mode == "hinglish"
    assert prompt is not None and "Hinglish" in prompt

    with pytest.raises(ValueError):
        resolve_language_options("invalid_lang_123", None)


def test_normalize_audio_stereo_resample_and_dc_offset() -> None:
    sr = 48000
    t = np.linspace(0, 1.0, sr, endpoint=False, dtype=np.float32)
    mono = 0.05 * np.sin(2.0 * np.pi * 440.0 * t) + 0.1
    stereo = np.stack([mono, mono], axis=1)

    norm, duration = normalize_audio(stereo, sample_rate=sr, target_sample_rate=16000)
    assert norm.ndim == 1
    assert norm.shape[0] == 16000
    assert abs(duration - 1.0) < 1e-4
    assert abs(float(np.mean(norm))) < 1e-3
    assert 0.90 <= float(np.max(np.abs(norm))) <= 0.96


def test_vad_rejects_pure_silence() -> None:
    silence = np.zeros(16000 * 2, dtype=np.float32)
    segments = detect_speech_segments(silence, sample_rate=16000)
    assert segments == []

    engine = TranscriptionEngine(Settings())
    result = engine.transcribe(silence, sample_rate=16000)
    assert result.text == ""
    assert result.segments == []
    assert result.vad_segments == []


def test_sanitize_segments_enforces_honest_timestamp_invariants() -> None:
    raw: List[Dict[str, Any]] = [
        {
            "start": 0.12,
            "end": 1.45,
            "text": " Hello world ",
            "words": [
                {"word": " Hello", "start": 0.12, "end": 0.65, "probability": 0.95},
                {"word": " world", "start": 0.65, "end": 1.45, "probability": 0.91},
            ],
        },
        {
            "start": 1.50,
            "end": 1.50,
            "text": "   ",
            "words": [],
        },
        {
            "start": 2.0,
            "end": 3.0,
            "text": "No word array",
            "words": [],
        },
    ]

    sanitized = sanitize_segments(raw, audio_duration_sec=3.5, word_timestamps_enabled=True)
    assert len(sanitized) == 2
    assert sanitized[0].text == "Hello world"
    assert len(sanitized[0].words) == 2
    for seg in sanitized:
        assert 0.0 <= seg.start < seg.end <= 3.5
        for w in seg.words:
            assert 0.0 <= w.start < w.end <= 3.5
    # Must never fabricate word timestamps when Whisper omits them
    assert sanitized[1].words == []


def test_cpu_fallback_when_metal_fails() -> None:
    sr = 16000
    t = np.linspace(0, 1.0, sr, endpoint=False, dtype=np.float32)
    # Modulated tone so VAD treats it as active or disable VAD for deterministic call
    audio = 0.3 * np.sin(2.0 * np.pi * 300.0 * t)

    settings = Settings(whisper_engine="mlx", allow_cpu_fallback=True, enable_vad=False)
    engine = TranscriptionEngine(settings=settings)

    calls: List[bool] = []

    def fake_run_mlx(**kwargs: Any) -> Tuple[Dict[str, Any], float, str]:
        force_cpu = bool(kwargs["force_cpu"])
        calls.append(force_cpu)
        if not force_cpu:
            raise RuntimeError("Simulated Metal GPU failure")
        return (
            {
                "text": "Fallback test",
                "language": "en",
                "segments": [
                    {
                        "start": 0.0,
                        "end": 0.9,
                        "text": "Fallback test",
                        "words": [
                            {"word": "Fallback", "start": 0.0, "end": 0.4, "probability": 0.9},
                            {"word": "test", "start": 0.4, "end": 0.9, "probability": 0.9},
                        ],
                    }
                ],
                "_inference_duration_sec": 0.25,
                "_mlx_peak_memory_mb": None,
            },
            0.5,
            "cpu",
        )

    with patch.object(engine, "_run_mlx_transcribe", side_effect=fake_run_mlx):
        result = engine.transcribe(audio, sample_rate=sr, language="en")

    assert calls == [False, True]
    assert result.metrics.fallback_used is True
    assert result.metrics.device == "cpu"
    assert result.text == "Fallback test"
    assert len(result.segments[0].words) == 2


def test_faster_whisper_cuda_defaults_and_cpu_fallback() -> None:
    from types import SimpleNamespace
    from backend.app.services.transcription_engine import (
        detect_faster_whisper_device_and_compute,
        map_to_faster_whisper_model,
        select_engine,
    )

    assert select_engine(Settings(whisper_engine="faster-whisper")) == "faster-whisper"
    assert select_engine(Settings(whisper_engine="mlx")) == "mlx"
    assert map_to_faster_whisper_model("mlx-community/whisper-small") == "small"
    assert map_to_faster_whisper_model("mlx-community/whisper-large-v3-turbo") == "large-v3-turbo"

    fake_ct2 = SimpleNamespace(
        get_cuda_device_count=lambda: 1,
        get_supported_compute_types=lambda dev: {"int8_float16", "int8", "float32"} if dev == "cuda" else {"int8"},
    )
    with patch.dict("sys.modules", {"ctranslate2": fake_ct2}):
        dev, comp = detect_faster_whisper_device_and_compute(Settings())
        assert (dev, comp) == ("cuda", "int8_float16")
        dev_cpu, comp_cpu = detect_faster_whisper_device_and_compute(Settings(), force_cpu=True)
        assert (dev_cpu, comp_cpu) == ("cpu", "int8")

    sr = 16000
    t = np.linspace(0, 1.0, sr, endpoint=False, dtype=np.float32)
    audio = 0.3 * np.sin(2.0 * np.pi * 300.0 * t)
    engine = TranscriptionEngine(
        settings=Settings(whisper_engine="faster-whisper", allow_cpu_fallback=True, enable_vad=False)
    )
    calls: List[bool] = []

    def fake_run_fw(**kwargs: Any) -> Tuple[Dict[str, Any], float, str]:
        force_cpu = bool(kwargs["force_cpu"])
        calls.append(force_cpu)
        if not force_cpu:
            raise RuntimeError("Simulated CUDA OOM on 4GB VRAM")
        return (
            {
                "text": "FasterWhisper CPU fallback",
                "language": "en",
                "segments": [
                    {
                        "start": 0.0,
                        "end": 0.8,
                        "text": "FasterWhisper CPU fallback",
                        "words": [
                            {"word": "FasterWhisper", "start": 0.0, "end": 0.4, "probability": 0.92},
                            {"word": "CPU", "start": 0.4, "end": 0.6, "probability": 0.91},
                            {"word": "fallback", "start": 0.6, "end": 0.8, "probability": 0.90},
                        ],
                    }
                ],
                "_inference_duration_sec": 0.3,
                "_mlx_peak_memory_mb": None,
            },
            0.4,
            "cpu",
        )

    with patch.object(engine, "_run_faster_whisper_transcribe", side_effect=fake_run_fw):
        result = engine.transcribe(audio, sample_rate=sr, language="en")

    assert calls == [False, True]
    assert result.metrics.fallback_used is True
    assert result.metrics.device == "cpu"
    assert result.text == "FasterWhisper CPU fallback"
    assert len(result.segments[0].words) == 3


@pytest.mark.skipif(
    not _has_metal_device() or shutil.which("say") is None,
    reason="Requires native macOS Metal GPU and 'say' speech synthesis",
)
def test_real_speech_smoke_english(tmp_path: Path) -> None:
    aiff_path = tmp_path / "smoke.aiff"
    wav_path = tmp_path / "smoke.wav"
    subprocess.run(
        [
            "say",
            "-v",
            "Samantha",
            "-o",
            str(aiff_path),
            "Whisper Studio transcription smoke test on Apple Silicon.",
        ],
        check=True,
    )
    subprocess.run(
        [
            "/opt/homebrew/bin/ffmpeg",
            "-y",
            "-i",
            str(aiff_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            str(wav_path),
        ],
        check=True,
        capture_output=True,
    )

    engine = TranscriptionEngine.get_instance()
    model_override = os.environ.get("MLX_SMOKE_MODEL")
    result = engine.transcribe(wav_path, model=model_override, language="en")

    assert result.text
    assert result.detected_language == "en"
    assert len(result.segments) >= 1
    assert any(len(seg.words) > 0 for seg in result.segments)
    for seg in result.segments:
        assert seg.start < seg.end
        for word in seg.words:
            assert word.start < word.end
