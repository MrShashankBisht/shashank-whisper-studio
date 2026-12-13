"""Cross-platform Whisper Transcription Engine (Apple Silicon MLX + Faster-Whisper CUDA/CPU).

Provides a thread-safe singleton model loader sized for 16 GB Unified RAM (macOS MLX)
and 4 GB VRAM NVIDIA GPUs (GTX 1050 via CTranslate2 int8_float16/int8 with CPU fallback),
supporting Hindi, English, Hinglish, auto language detection, manual language overrides,
audio normalization, WebRTC VAD silence handling, and word-level timestamps.
"""

from __future__ import annotations

import gc
import importlib.util
import logging
import platform
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import psutil
import soundfile as sf
import webrtcvad
from scipy import signal as scipy_signal

from backend.app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

MODEL_ALIASES: Dict[str, str] = {
    "small": "mlx-community/whisper-small",
    "medium": "mlx-community/whisper-medium",
    "large-v3": "mlx-community/whisper-large-v3",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
}

FASTER_WHISPER_MODEL_MAP: Dict[str, str] = {
    "mlx-community/whisper-small": "small",
    "mlx-community/whisper-medium": "medium",
    "mlx-community/whisper-large-v3": "large-v3",
    "mlx-community/whisper-large-v3-turbo": "large-v3-turbo",
    "Systran/faster-whisper-small": "small",
    "Systran/faster-whisper-medium": "medium",
    "Systran/faster-whisper-large-v3": "large-v3",
    "mobiuslabsgmbh/faster-whisper-large-v3-turbo": "large-v3-turbo",
}

VALID_ENGINES = {"auto", "mlx", "faster-whisper"}

LANGUAGE_ALIASES: Dict[str, Optional[str]] = {
    "auto": None,
    "en": "en",
    "english": "en",
    "hi": "hi",
    "hindi": "hi",
    "hinglish": None,
    "hi-en": None,
}

DEFAULT_HINGLISH_PROMPT = (
    "Hinglish conversation mixing Hindi and English words naturally."
)


class TranscriptionEngineError(RuntimeError):
    """Raised when transcription cannot complete on Metal GPU or CPU."""


@dataclass
class WordTimestamp:
    """Single aligned word with honest start/end timestamps in seconds."""

    word: str
    start: float
    end: float
    probability: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TranscriptSegment:
    """Transcribed audio segment containing text and aligned words."""

    index: int
    start: float
    end: float
    text: str
    words: List[WordTimestamp] = field(default_factory=list)
    avg_logprob: Optional[float] = None
    no_speech_prob: Optional[float] = None
    compression_ratio: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "start": self.start,
            "end": self.end,
            "text": self.text,
            "words": [w.to_dict() for w in self.words],
            "avg_logprob": self.avg_logprob,
            "no_speech_prob": self.no_speech_prob,
            "compression_ratio": self.compression_ratio,
        }


@dataclass
class VADSegment:
    """Detected speech activity interval in seconds."""

    start: float
    end: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TranscriptionMetrics:
    """Measured runtime performance and resource usage metrics."""

    model_id: str
    device: str
    fallback_used: bool
    model_load_time_sec: float
    audio_duration_sec: float
    vad_duration_sec: float
    speech_duration_sec: float
    processing_duration_sec: float
    rtf: float
    peak_rss_mb: float
    mlx_peak_memory_mb: Optional[float]
    cpu_percent: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TranscriptionResult:
    """Complete structured output from a transcription run."""

    text: str
    language_mode: str
    detected_language: Optional[str]
    segments: List[TranscriptSegment]
    vad_segments: List[VADSegment]
    metrics: TranscriptionMetrics
    word_timestamps_enabled: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "language_mode": self.language_mode,
            "detected_language": self.detected_language,
            "segments": [s.to_dict() for s in self.segments],
            "vad_segments": [v.to_dict() for v in self.vad_segments],
            "metrics": self.metrics.to_dict(),
            "word_timestamps_enabled": self.word_timestamps_enabled,
        }


def select_engine(settings: Settings) -> str:
    """Resolve active transcription backend ('mlx' or 'faster-whisper')."""
    configured = (settings.whisper_engine or "auto").strip().lower()
    if configured not in VALID_ENGINES:
        raise ValueError(
            f"Unsupported WHISPER_ENGINE '{settings.whisper_engine}'. Must be one of {sorted(VALID_ENGINES)}"
        )
    if configured != "auto":
        return configured
    if (
        sys.platform == "darwin"
        and platform.machine() == "arm64"
        and importlib.util.find_spec("mlx_whisper") is not None
    ):
        return "mlx"
    return "faster-whisper"


def map_to_faster_whisper_model(model_id: str) -> str:
    """Map canonical/MLX model IDs to Faster-Whisper model names or local paths."""
    local_candidate = Path(model_id)
    if local_candidate.exists():
        return str(local_candidate.resolve())
    return FASTER_WHISPER_MODEL_MAP.get(model_id, model_id)


def detect_faster_whisper_device_and_compute(
    settings: Settings,
    *,
    force_cpu: bool = False,
) -> Tuple[str, str]:
    """Select CTranslate2 device and compute_type tuned for 4 GB VRAM GPUs and CPU fallback."""
    import ctranslate2

    req_device = (settings.faster_whisper_device or "auto").strip().lower()
    req_compute = (settings.faster_whisper_compute_type or "auto").strip().lower()

    if force_cpu or req_device == "cpu":
        compute_type = "int8" if req_compute == "auto" else req_compute
        return "cpu", compute_type

    try:
        cuda_count = int(ctranslate2.get_cuda_device_count())
    except Exception:
        cuda_count = 0

    if cuda_count > 0 and req_device in {"auto", "cuda"}:
        if req_compute == "auto":
            try:
                supported = set(ctranslate2.get_supported_compute_types("cuda"))
            except Exception:
                supported = set()
            # Safe defaults for 4 GB VRAM GPUs (e.g., GTX 1050): prefer int8_float16 then int8
            for candidate in ("int8_float16", "int8", "float16", "float32"):
                if candidate in supported:
                    return "cuda", candidate
            return "cuda", "int8"
        return "cuda", req_compute

    if req_device == "cuda" and cuda_count == 0:
        raise RuntimeError(
            "FASTER_WHISPER_DEVICE=cuda requested, but no CUDA devices are available."
        )

    compute_type = "int8" if req_compute == "auto" else req_compute
    return "cpu", compute_type


def resolve_model_id(model_name_or_alias: Optional[str], settings: Settings) -> str:
    """Resolve shorthand model names or validate configured Whisper model IDs."""
    raw = (model_name_or_alias or settings.mlx_default_model).strip()
    resolved = MODEL_ALIASES.get(raw.lower(), raw)

    local_candidate = Path(resolved)
    if local_candidate.exists():
        return str(local_candidate.resolve())

    allowed = set(settings.mlx_allowed_models) | set(FASTER_WHISPER_MODEL_MAP.keys())
    if settings.mlx_allowed_models and resolved not in allowed:
        raise ValueError(
            f"Model '{resolved}' is not in allowed models: {sorted(settings.mlx_allowed_models)}"
        )
    return resolved


def resolve_language_options(
    language: Optional[str],
    initial_prompt: Optional[str],
    supported_languages: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[str], str, Optional[str]]:
    """Map requested language/mode into (whisper_lang, language_mode, prompt)."""
    mode = (language or "auto").strip().lower()
    if mode in LANGUAGE_ALIASES:
        whisper_lang = LANGUAGE_ALIASES[mode]
        prompt = initial_prompt
        if mode in {"hinglish", "hi-en"} and not prompt:
            prompt = DEFAULT_HINGLISH_PROMPT
        canonical_mode = "hinglish" if mode in {"hinglish", "hi-en"} else (
            whisper_lang or "auto"
        )
        return whisper_lang, canonical_mode, prompt

    if supported_languages and mode in supported_languages:
        return mode, mode, initial_prompt

    # Allow standard 2-letter / short Whisper codes when tokenizer is validated later
    if len(mode) in (2, 3) and mode.isalpha():
        return mode, mode, initial_prompt

    raise ValueError(f"Unsupported language or mode: '{language}'")


def normalize_audio(
    samples: np.ndarray,
    sample_rate: int,
    target_sample_rate: int = 16000,
) -> Tuple[np.ndarray, float]:
    """Convert audio to 16 kHz mono float32, remove DC offset, and normalize peak."""
    arr = np.asarray(samples, dtype=np.float32)
    if arr.ndim == 2:
        arr = np.mean(arr, axis=1, dtype=np.float32)
    elif arr.ndim != 1:
        raise ValueError(f"Expected 1D or 2D audio array, got shape {arr.shape}")

    if arr.size == 0:
        return np.zeros(0, dtype=np.float32), 0.0

    if sample_rate <= 0:
        raise ValueError(f"Invalid sample rate: {sample_rate}")

    if sample_rate != target_sample_rate:
        gcd = int(np.gcd(sample_rate, target_sample_rate))
        up = target_sample_rate // gcd
        down = sample_rate // gcd
        arr = scipy_signal.resample_poly(arr, up, down).astype(np.float32)

    # Remove DC bias and guard against non-finite samples
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
    arr = arr - float(np.mean(arr))

    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak > 1e-4:
        target_peak = 0.95
        if peak < 0.1 or peak > 1.0:
            arr = (arr / peak) * target_peak

    duration_sec = float(arr.size / float(target_sample_rate))
    return np.ascontiguousarray(arr, dtype=np.float32), duration_sec


def load_audio_file(
    audio_path: Union[str, Path],
    target_sample_rate: int = 16000,
    ffmpeg_path: Optional[str] = None,
) -> Tuple[np.ndarray, float]:
    """Load audio from disk via soundfile with FFmpeg fallback for video/containers."""
    path = Path(audio_path)
    if not path.is_file():
        raise FileNotFoundError(f"Audio file not found: {path}")

    resolved_ffmpeg = ffmpeg_path or shutil.which("ffmpeg") or (
        "/opt/homebrew/bin/ffmpeg"
        if sys.platform == "darwin" and Path("/opt/homebrew/bin/ffmpeg").is_file()
        else "ffmpeg"
    )

    try:
        samples, sr = sf.read(str(path), dtype="float32", always_2d=True)
        return normalize_audio(samples, sr, target_sample_rate=target_sample_rate)
    except Exception as sf_exc:
        logger.debug(
            "soundfile could not read %s (%s); falling back to ffmpeg", path, sf_exc
        )
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tmp_wav:
            cmd = [
                resolved_ffmpeg,
                "-y",
                "-i",
                str(path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(target_sample_rate),
                "-f",
                "wav",
                tmp_wav.name,
            ]
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise TranscriptionEngineError(
                    f"Failed to decode audio '{path}': {proc.stderr.strip()}"
                ) from sf_exc
            samples, sr = sf.read(tmp_wav.name, dtype="float32", always_2d=True)
            return normalize_audio(samples, sr, target_sample_rate=target_sample_rate)


def detect_speech_segments(
    audio: np.ndarray,
    sample_rate: int = 16000,
    aggressiveness: int = 2,
    frame_ms: int = 30,
    pad_sec: float = 0.25,
    min_gap_sec: float = 0.40,
    min_speech_sec: float = 0.15,
    energy_floor: float = 1e-4,
) -> List[VADSegment]:
    """Detect active speech intervals using WebRTC VAD plus RMS floor gating."""
    if audio.size == 0:
        return []

    duration_sec = float(audio.size / float(sample_rate))
    rms_total = float(np.sqrt(np.mean(np.square(audio))))
    if rms_total < energy_floor:
        return []

    if frame_ms not in (10, 20, 30):
        raise ValueError("WebRTC VAD requires frame_ms in {10, 20, 30}")

    frame_len = int(sample_rate * frame_ms / 1000)
    vad = webrtcvad.Vad(aggressiveness)

    pcm16 = np.clip(audio * 32767.0, -32768.0, 32767.0).astype(np.int16)
    num_frames = len(pcm16) // frame_len
    if num_frames == 0:
        return [VADSegment(start=0.0, end=duration_sec)]

    speech_flags: List[bool] = []
    for idx in range(num_frames):
        start_idx = idx * frame_len
        end_idx = start_idx + frame_len
        frame_float = audio[start_idx:end_idx]
        frame_rms = float(np.sqrt(np.mean(np.square(frame_float))))
        if frame_rms < energy_floor:
            speech_flags.append(False)
            continue
        frame_bytes = pcm16[start_idx:end_idx].tobytes()
        speech_flags.append(bool(vad.is_speech(frame_bytes, sample_rate)))

    raw_intervals: List[Tuple[float, float]] = []
    in_speech = False
    seg_start = 0.0
    frame_sec = frame_ms / 1000.0

    for idx, active in enumerate(speech_flags):
        t = idx * frame_sec
        if active and not in_speech:
            in_speech = True
            seg_start = t
        elif not active and in_speech:
            in_speech = False
            raw_intervals.append((seg_start, t))

    if in_speech:
        raw_intervals.append((seg_start, duration_sec))

    if not raw_intervals:
        return []

    # Filter tiny isolated spikes before padding
    filtered: List[Tuple[float, float]] = [
        (s, e) for s, e in raw_intervals if (e - s) >= min_speech_sec
    ]
    if not filtered:
        # Fallback if speech consisted of short bursts above energy threshold
        filtered = raw_intervals

    padded: List[Tuple[float, float]] = [
        (max(0.0, s - pad_sec), min(duration_sec, e + pad_sec))
        for s, e in filtered
    ]

    merged: List[Tuple[float, float]] = [padded[0]]
    for s, e in padded[1:]:
        prev_s, prev_e = merged[-1]
        if s - prev_e <= min_gap_sec:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))

    return [
        VADSegment(start=round(s, 3), end=round(e, 3))
        for s, e in merged
        if e > s
    ]


def sanitize_segments(
    raw_segments: List[Dict[str, Any]],
    audio_duration_sec: float,
    word_timestamps_enabled: bool,
) -> List[TranscriptSegment]:
    """Enforce honest timestamp invariants without fabricating word alignments."""
    sanitized: List[TranscriptSegment] = []
    min_span = 0.01
    prev_seg_end = 0.0

    for raw_seg in raw_segments:
        text = str(raw_seg.get("text", "")).strip()
        if not text:
            continue

        seg_start = max(prev_seg_end, min(float(raw_seg.get("start", 0.0)), audio_duration_sec))
        seg_end = max(0.0, min(float(raw_seg.get("end", 0.0)), audio_duration_sec))

        raw_words = raw_seg.get("words") or []
        words: List[WordTimestamp] = []

        if word_timestamps_enabled and raw_words:
            prev_word_end = seg_start
            for raw_word in raw_words:
                w_text = str(raw_word.get("word", "")).strip()
                if not w_text:
                    continue
                w_start = float(raw_word.get("start", seg_start))
                w_end = float(raw_word.get("end", w_start))

                w_start = max(prev_word_end, min(w_start, audio_duration_sec))
                w_end = max(0.0, min(w_end, audio_duration_sec))

                w_start_r = round(w_start, 3)
                w_end_r = round(w_end, 3)

                if w_end_r <= w_start_r:
                    # Only keep zero-width Whisper token if a tiny real boundary exists
                    # inside the audio bounds; never evenly divide segment durations.
                    candidate_end = round(min(audio_duration_sec, w_start_r + min_span), 3)
                    if candidate_end <= w_start_r:
                        continue
                    w_end_r = candidate_end

                prob_raw = raw_word.get("probability")
                prob = float(prob_raw) if prob_raw is not None else None
                words.append(
                    WordTimestamp(
                        word=w_text,
                        start=w_start_r,
                        end=w_end_r,
                        probability=round(prob, 4) if prob is not None else None,
                    )
                )
                prev_word_end = w_end_r

            if words:
                seg_start = max(prev_seg_end, min(seg_start, words[0].start))
                seg_end = max(seg_end, words[-1].end)

        seg_start_r = round(max(prev_seg_end, seg_start), 3)
        seg_end_r = round(seg_end, 3)
        if seg_end_r <= seg_start_r:
            candidate_end = round(min(audio_duration_sec, seg_start_r + min_span), 3)
            if candidate_end <= seg_start_r:
                continue
            seg_end_r = candidate_end

        if words:
            words = [w for w in words if seg_start_r <= w.start < w.end <= seg_end_r]

        avg_lp = raw_seg.get("avg_logprob")
        no_sp = raw_seg.get("no_speech_prob")
        comp_r = raw_seg.get("compression_ratio")

        sanitized.append(
            TranscriptSegment(
                index=len(sanitized),
                start=seg_start_r,
                end=seg_end_r,
                text=text,
                words=words,
                avg_logprob=round(float(avg_lp), 4) if avg_lp is not None else None,
                no_speech_prob=round(float(no_sp), 4) if no_sp is not None else None,
                compression_ratio=round(float(comp_r), 4) if comp_r is not None else None,
            )
        )
        prev_seg_end = seg_end_r

    return sanitized


class TranscriptionEngine:
    """Thread-safe singleton Whisper transcription engine (MLX / Faster-Whisper)."""

    _instance: Optional["TranscriptionEngine"] = None
    _instance_lock = threading.Lock()

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._op_lock = threading.Lock()
        self._loaded_model_id: Optional[str] = None
        self._loaded_local_path: Optional[str] = None
        self._loaded_dtype_name: Optional[str] = None
        self._fw_model: Any = None
        self._fw_device: Optional[str] = None
        self._fw_compute_type: Optional[str] = None
        self._active_device: str = "cpu"
        self._last_load_time_sec: float = 0.0

    @classmethod
    def get_instance(
        cls, settings: Optional[Settings] = None
    ) -> "TranscriptionEngine":
        """Return the process-wide singleton engine instance."""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls(settings=settings)
            return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset singleton instance (primarily for isolated tests)."""
        with cls._instance_lock:
            if cls._instance is not None:
                cls._instance.unload_model()
            cls._instance = None

    @property
    def loaded_model_id(self) -> Optional[str]:
        return self._loaded_model_id

    @property
    def active_device(self) -> str:
        return self._active_device

    def unload_model(self) -> None:
        """Release any resident Whisper weights from GPU/Unified/System memory."""
        with self._op_lock:
            self._clear_model_holder()

    def _clear_model_holder(self) -> None:
        if "mlx.core" in sys.modules:
            try:
                import mlx.core as mx
                from mlx_whisper.transcribe import ModelHolder

                ModelHolder.model = None
                ModelHolder.model_path = None
                if hasattr(mx, "clear_cache"):
                    mx.clear_cache()
            except Exception:
                pass
        self._fw_model = None
        self._fw_device = None
        self._fw_compute_type = None
        self._loaded_model_id = None
        self._loaded_local_path = None
        self._loaded_dtype_name = None
        gc.collect()

    def _ensure_model_loaded(
        self, model_id: str, force_cpu: bool = False
    ) -> Tuple[str, float, str]:
        """Ensure exactly one model instance is loaded for the requested target."""
        import mlx.core as mx
        from huggingface_hub import snapshot_download
        from mlx_whisper.transcribe import ModelHolder

        if force_cpu:
            mx.set_default_device(mx.cpu)
            device_name = "cpu"
            dtype = mx.float32
            dtype_name = "float32"
        else:
            device_obj = mx.default_device()
            device_name = "cpu" if "cpu" in str(device_obj).lower() else "gpu"
            dtype = mx.float32 if device_name == "cpu" else mx.float16
            dtype_name = "float32" if device_name == "cpu" else "float16"

        if (
            self._loaded_model_id == model_id
            and self._loaded_dtype_name == dtype_name
            and ModelHolder.model is not None
            and self._loaded_local_path is not None
        ):
            self._active_device = device_name
            return self._loaded_local_path, 0.0, device_name

        # Evict any prior model before loading a new one (16 GB RAM safety)
        if ModelHolder.model is not None:
            self._clear_model_holder()

        load_start = time.perf_counter()

        model_path_obj = Path(model_id)
        if model_path_obj.exists():
            local_path = str(model_path_obj.resolve())
        else:
            cache_dir = self.settings.mlx_model_cache_dir
            cache_dir.mkdir(parents=True, exist_ok=True)
            try:
                local_path = str(
                    snapshot_download(
                        repo_id=model_id,
                        cache_dir=str(cache_dir),
                        local_files_only=True,
                    )
                )
            except Exception:
                local_path = str(
                    snapshot_download(
                        repo_id=model_id,
                        cache_dir=str(cache_dir),
                    )
                )

        ModelHolder.get_model(local_path, dtype)
        load_time = time.perf_counter() - load_start

        self._loaded_model_id = model_id
        self._loaded_local_path = local_path
        self._loaded_dtype_name = dtype_name
        self._active_device = device_name
        self._last_load_time_sec = load_time
        return local_path, load_time, device_name

    def transcribe(
        self,
        audio: Union[str, Path, np.ndarray],
        *,
        sample_rate: int = 16000,
        model: Optional[str] = None,
        language: Optional[str] = None,
        initial_prompt: Optional[str] = None,
        word_timestamps: Optional[bool] = None,
        condition_on_previous_text: Optional[bool] = None,
        enable_vad: Optional[bool] = None,
        vad_aggressiveness: int = 2,
        task: str = "transcribe",
    ) -> TranscriptionResult:
        """Transcribe speech audio with VAD gating, word timestamps, and CPU fallback."""
        process = psutil.Process()
        process.cpu_percent(interval=None)
        rss_before_mb = process.memory_info().rss / (1024.0 * 1024.0)

        target_sr = self.settings.audio_sample_rate
        if isinstance(audio, np.ndarray):
            waveform, audio_duration_sec = normalize_audio(
                audio, sample_rate=sample_rate, target_sample_rate=target_sr
            )
        else:
            waveform, audio_duration_sec = load_audio_file(
                audio,
                target_sample_rate=target_sr,
                ffmpeg_path=self.settings.ffmpeg_path,
            )

        model_id = resolve_model_id(model, self.settings)
        use_word_ts = (
            self.settings.enable_word_timestamps
            if word_timestamps is None
            else bool(word_timestamps)
        )
        cond_prev = (
            self.settings.condition_on_previous_text
            if condition_on_previous_text is None
            else bool(condition_on_previous_text)
        )
        use_vad = self.settings.enable_vad if enable_vad is None else bool(enable_vad)

        whisper_lang, lang_mode, resolved_prompt = resolve_language_options(
            language or self.settings.default_language,
            initial_prompt,
        )

        vad_start = time.perf_counter()
        if use_vad:
            vad_segments = detect_speech_segments(
                waveform,
                sample_rate=target_sr,
                aggressiveness=vad_aggressiveness,
            )
        else:
            vad_segments = (
                [VADSegment(start=0.0, end=round(audio_duration_sec, 3))]
                if audio_duration_sec > 0.0
                else []
            )
        vad_duration_sec = time.perf_counter() - vad_start
        speech_duration_sec = sum(v.end - v.start for v in vad_segments)

        # If VAD found zero active speech, return cleanly without invoking Whisper
        if audio_duration_sec == 0.0 or (use_vad and not vad_segments):
            rss_now_mb = process.memory_info().rss / (1024.0 * 1024.0)
            cpu_pct = process.cpu_percent(interval=None)
            return TranscriptionResult(
                text="",
                language_mode=lang_mode,
                detected_language=None,
                segments=[],
                vad_segments=[],
                metrics=TranscriptionMetrics(
                    model_id=model_id,
                    device=self._active_device,
                    fallback_used=False,
                    model_load_time_sec=0.0,
                    audio_duration_sec=round(audio_duration_sec, 4),
                    vad_duration_sec=round(vad_duration_sec, 4),
                    speech_duration_sec=0.0,
                    processing_duration_sec=round(vad_duration_sec, 4),
                    rtf=0.0,
                    peak_rss_mb=round(max(rss_before_mb, rss_now_mb), 2),
                    mlx_peak_memory_mb=None,
                    cpu_percent=round(cpu_pct, 2),
                ),
                word_timestamps_enabled=use_word_ts,
            )

        clip_timestamps: Union[str, List[float]] = "0"
        if use_vad and vad_segments:
            flat_clips: List[float] = []
            for seg in vad_segments:
                flat_clips.extend([seg.start, seg.end])
            clip_timestamps = flat_clips

        engine_kind = select_engine(self.settings)
        runner = (
            self._run_mlx_transcribe
            if engine_kind == "mlx"
            else self._run_faster_whisper_transcribe
        )

        with self._op_lock:
            fallback_used = False
            load_time_sec = 0.0
            device_name = self._active_device
            raw_result: Dict[str, Any]

            try:
                raw_result, load_time_sec, device_name = runner(
                    waveform=waveform,
                    model_id=model_id,
                    whisper_lang=whisper_lang,
                    initial_prompt=resolved_prompt,
                    word_timestamps=use_word_ts,
                    condition_on_previous_text=cond_prev,
                    clip_timestamps=clip_timestamps,
                    task=task,
                    force_cpu=False,
                )
            except Exception as gpu_exc:
                if not self.settings.allow_cpu_fallback:
                    raise TranscriptionEngineError(
                        f"{engine_kind} transcription failed and CPU fallback is disabled: {gpu_exc}"
                    ) from gpu_exc

                logger.warning(
                    "%s primary execution failed (%s); falling back to CPU.",
                    engine_kind,
                    gpu_exc,
                )
                fallback_used = True
                self._clear_model_holder()
                try:
                    raw_result, cpu_load_time, device_name = runner(
                        waveform=waveform,
                        model_id=model_id,
                        whisper_lang=whisper_lang,
                        initial_prompt=resolved_prompt,
                        word_timestamps=use_word_ts,
                        condition_on_previous_text=cond_prev,
                        clip_timestamps=clip_timestamps,
                        task=task,
                        force_cpu=True,
                    )
                    load_time_sec += cpu_load_time
                except Exception as cpu_exc:
                    raise TranscriptionEngineError(
                        f"Transcription failed on both primary device and CPU ({engine_kind}): {cpu_exc}"
                    ) from cpu_exc

        # Measure processing time excluding cold model load for pure inference RTF,
        # and also expose total model load time separately.
        # Note: `_run_mlx_transcribe` tracks inference_duration_sec directly.
        inference_duration_sec = float(raw_result.pop("_inference_duration_sec", 0.0))
        mlx_peak_mb = raw_result.pop("_mlx_peak_memory_mb", None)

        segments = sanitize_segments(
            raw_result.get("segments", []),
            audio_duration_sec=audio_duration_sec,
            word_timestamps_enabled=use_word_ts,
        )
        full_text = " ".join(seg.text for seg in segments).strip()
        if not full_text:
            full_text = str(raw_result.get("text", "")).strip()

        rss_after_mb = process.memory_info().rss / (1024.0 * 1024.0)
        ru_maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        maxrss_mb = (
            ru_maxrss / (1024.0 * 1024.0)
            if sys.platform == "darwin"
            else ru_maxrss / 1024.0
        )
        peak_rss_mb = max(rss_before_mb, rss_after_mb, maxrss_mb)
        cpu_pct = process.cpu_percent(interval=None)
        rtf = (
            audio_duration_sec / inference_duration_sec
            if inference_duration_sec > 0.0
            else 0.0
        )

        metrics = TranscriptionMetrics(
            model_id=model_id,
            device=device_name,
            fallback_used=fallback_used,
            model_load_time_sec=round(load_time_sec, 4),
            audio_duration_sec=round(audio_duration_sec, 4),
            vad_duration_sec=round(vad_duration_sec, 4),
            speech_duration_sec=round(speech_duration_sec, 4),
            processing_duration_sec=round(inference_duration_sec, 4),
            rtf=round(rtf, 4),
            peak_rss_mb=round(peak_rss_mb, 2),
            mlx_peak_memory_mb=(
                round(float(mlx_peak_mb), 2) if mlx_peak_mb is not None else None
            ),
            cpu_percent=round(cpu_pct, 2),
        )

        return TranscriptionResult(
            text=full_text,
            language_mode=lang_mode,
            detected_language=raw_result.get("language"),
            segments=segments,
            vad_segments=vad_segments,
            metrics=metrics,
            word_timestamps_enabled=use_word_ts,
        )

    def _run_mlx_transcribe(
        self,
        *,
        waveform: np.ndarray,
        model_id: str,
        whisper_lang: Optional[str],
        initial_prompt: Optional[str],
        word_timestamps: bool,
        condition_on_previous_text: bool,
        clip_timestamps: Union[str, List[float]],
        task: str,
        force_cpu: bool,
    ) -> Tuple[Dict[str, Any], float, str]:
        import mlx.core as mx
        import mlx_whisper

        local_path, load_time_sec, device_name = self._ensure_model_loaded(
            model_id, force_cpu=force_cpu
        )

        if hasattr(mx, "reset_peak_memory"):
            mx.reset_peak_memory()

        decode_kwargs: Dict[str, Any] = {
            "path_or_hf_repo": local_path,
            "word_timestamps": word_timestamps,
            "condition_on_previous_text": condition_on_previous_text,
            "clip_timestamps": clip_timestamps,
            "task": task,
            "fp16": False if device_name == "cpu" else True,
            "verbose": None,
        }
        if whisper_lang is not None:
            decode_kwargs["language"] = whisper_lang
        if initial_prompt:
            decode_kwargs["initial_prompt"] = initial_prompt

        infer_start = time.perf_counter()
        result = mlx_whisper.transcribe(waveform, **decode_kwargs)
        infer_duration = time.perf_counter() - infer_start

        mlx_peak_mb: Optional[float] = None
        if hasattr(mx, "get_peak_memory"):
            try:
                mlx_peak_mb = float(mx.get_peak_memory()) / (1024.0 * 1024.0)
            except Exception:
                mlx_peak_mb = None

        result["_inference_duration_sec"] = infer_duration
        result["_mlx_peak_memory_mb"] = mlx_peak_mb
        return result, load_time_sec, device_name

    def _ensure_faster_whisper_loaded(
        self,
        model_id: str,
        *,
        force_cpu: bool = False,
    ) -> Tuple[Any, float, str, str]:
        """Ensure exactly one Faster-Whisper model is loaded (4 GB VRAM safe)."""
        from faster_whisper import WhisperModel

        device, compute_type = detect_faster_whisper_device_and_compute(
            self.settings,
            force_cpu=force_cpu,
        )
        fw_model_name = map_to_faster_whisper_model(model_id)

        if (
            self._fw_model is not None
            and self._loaded_model_id == model_id
            and self._fw_device == device
            and self._fw_compute_type == compute_type
        ):
            self._active_device = device
            return self._fw_model, 0.0, device, compute_type

        if self._fw_model is not None:
            self._clear_model_holder()

        cache_dir = self.settings.mlx_model_cache_dir
        cache_dir.mkdir(parents=True, exist_ok=True)

        load_start = time.perf_counter()
        fw_model = WhisperModel(
            fw_model_name,
            device=device,
            compute_type=compute_type,
            cpu_threads=self.settings.faster_whisper_cpu_threads,
            download_root=str(cache_dir),
        )
        load_time = time.perf_counter() - load_start

        self._fw_model = fw_model
        self._fw_device = device
        self._fw_compute_type = compute_type
        self._loaded_model_id = model_id
        self._loaded_local_path = fw_model_name
        self._loaded_dtype_name = compute_type
        self._active_device = device
        self._last_load_time_sec = load_time
        return fw_model, load_time, device, compute_type

    def _run_faster_whisper_transcribe(
        self,
        *,
        waveform: np.ndarray,
        model_id: str,
        whisper_lang: Optional[str],
        initial_prompt: Optional[str],
        word_timestamps: bool,
        condition_on_previous_text: bool,
        clip_timestamps: Union[str, List[float]],
        task: str,
        force_cpu: bool,
    ) -> Tuple[Dict[str, Any], float, str]:
        fw_model, load_time_sec, device_name, _compute_type = (
            self._ensure_faster_whisper_loaded(model_id, force_cpu=force_cpu)
        )

        decode_kwargs: Dict[str, Any] = {
            "beam_size": self.settings.faster_whisper_beam_size,
            "word_timestamps": word_timestamps,
            "condition_on_previous_text": condition_on_previous_text,
            "task": task,
            "vad_filter": False,
        }
        if isinstance(clip_timestamps, list) and clip_timestamps:
            decode_kwargs["clip_timestamps"] = clip_timestamps
        if whisper_lang is not None:
            decode_kwargs["language"] = whisper_lang
        if initial_prompt:
            decode_kwargs["initial_prompt"] = initial_prompt

        infer_start = time.perf_counter()
        segments_gen, info = fw_model.transcribe(waveform, **decode_kwargs)
        raw_segments: List[Dict[str, Any]] = []
        for seg in segments_gen:
            words_list: List[Dict[str, Any]] = []
            if word_timestamps and getattr(seg, "words", None):
                for w in seg.words:
                    words_list.append(
                        {
                            "word": w.word,
                            "start": w.start,
                            "end": w.end,
                            "probability": getattr(w, "probability", None),
                        }
                    )
            raw_segments.append(
                {
                    "start": seg.start,
                    "end": seg.end,
                    "text": seg.text,
                    "words": words_list,
                    "avg_logprob": getattr(seg, "avg_logprob", None),
                    "no_speech_prob": getattr(seg, "no_speech_prob", None),
                    "compression_ratio": getattr(seg, "compression_ratio", None),
                }
            )
        infer_duration = time.perf_counter() - infer_start

        result: Dict[str, Any] = {
            "text": " ".join(str(s["text"]).strip() for s in raw_segments).strip(),
            "language": getattr(info, "language", whisper_lang),
            "segments": raw_segments,
            "_inference_duration_sec": infer_duration,
            "_mlx_peak_memory_mb": None,
        }
        return result, load_time_sec, device_name


def get_transcription_engine(
    settings: Optional[Settings] = None,
) -> TranscriptionEngine:
    """Convenience accessor for the singleton TranscriptionEngine."""
    return TranscriptionEngine.get_instance(settings=settings)
