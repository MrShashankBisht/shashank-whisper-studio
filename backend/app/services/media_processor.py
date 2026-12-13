"""FFmpeg / FFprobe media processing pipeline for Whisper Studio.

Probes container metadata (duration, fps, audio stream offset) and extracts
normalized 16 kHz mono PCM WAV audio to ``storage/extracted_audio/{file_uuid}/extracted.wav``
without mutating original uploaded files while preserving original timeline offset.
"""

from __future__ import annotations

import os
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from backend.app.core.config import PROJECT_ROOT, Settings, get_settings
from backend.app.services.file_registry import resolve_safe_storage_path, stream_hash_file
from backend.app.services.media_probe import ProbedMediaInfo, probe_media_file


def _redact_internal_paths(text: str, settings: Settings) -> str:
    """Strip host filesystem root prefixes before surfacing errors to API callers."""
    redacted = text
    for prefix in (
        str(settings.storage_root.resolve()),
        str(settings.storage_root),
        str(PROJECT_ROOT.resolve()),
        str(PROJECT_ROOT),
    ):
        if prefix:
            redacted = redacted.replace(prefix, "<storage>")
    return redacted


class MediaProcessingError(RuntimeError):
    """Raised when FFprobe or FFmpeg media extraction fails."""


@dataclass(frozen=True)
class ExtractedAudioResult:
    """Metadata and disk location for an extracted 16 kHz mono WAV asset."""

    extracted_path: Path
    relative_path: str
    sha256_hash: str
    size_bytes: int
    duration_sec: float
    sample_rate: int
    channels: int
    audio_stream_offset_sec: float
    timeline_offset_preserved: bool
    source_probe: ProbedMediaInfo


class MediaProcessor:
    """Non-destructive FFprobe/FFmpeg media inspector and audio extractor."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_storage_dirs()

    def probe(self, file_path: Path) -> ProbedMediaInfo:
        """Probe container and stream metadata for a media file."""
        if not file_path.is_file():
            raise MediaProcessingError(f"Media file does not exist: {file_path.name}")
        return probe_media_file(file_path, settings=self.settings)

    def extract_audio(
        self,
        source_path: Path,
        *,
        file_uuid: uuid.UUID,
        overwrite: bool = False,
    ) -> ExtractedAudioResult:
        """Extract normalized 16 kHz mono PCM WAV while preserving timeline offset metadata.

        Writes atomically to ``storage/extracted_audio/{file_uuid}/extracted.wav`` via a
        temporary staging file in ``storage/temporary`` and never modifies ``source_path``.
        """
        if not source_path.is_file():
            raise MediaProcessingError(f"Source media file not found: {source_path.name}")

        source_probe = self.probe(source_path)

        target_dir = resolve_safe_storage_path(
            str(file_uuid),
            self.settings.storage_extracted_audio_dir,
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = resolve_safe_storage_path(
            target_dir / "extracted.wav",
            self.settings.storage_extracted_audio_dir,
        )

        if not target_path.is_file() or overwrite:
            tmp_part_path = resolve_safe_storage_path(
                f"extract_{file_uuid}_{uuid.uuid4().hex[:8]}.part.wav",
                self.settings.storage_temporary_dir,
            )
            cmd = [
                self.settings.ffmpeg_path,
                "-y",
                "-i",
                str(source_path),
                "-vn",
                "-ac",
                str(self.settings.audio_channels),
                "-ar",
                str(self.settings.audio_sample_rate),
                "-c:a",
                "pcm_s16le",
                "-f",
                "wav",
                str(tmp_part_path),
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=600,
                    check=False,
                )
                if proc.returncode != 0 or not tmp_part_path.is_file():
                    err_tail = _redact_internal_paths(
                        (proc.stderr or "").strip()[-800:],
                        self.settings,
                    )
                    raise MediaProcessingError(
                        f"FFmpeg audio extraction failed (code={proc.returncode}): {err_tail}"
                    )
                if tmp_part_path.stat().st_size <= 44:
                    raise MediaProcessingError(
                        "Extracted WAV contains no audio frames (file has no valid audio stream)."
                    )
                os.replace(tmp_part_path, target_path)
            finally:
                tmp_part_path.unlink(missing_ok=True)

        wav_probe = self.probe(target_path)
        sha256_hex, size_bytes = stream_hash_file(
            target_path,
            chunk_size=self.settings.upload_chunk_size_bytes,
        )
        duration_sec = (
            wav_probe.duration_sec
            if wav_probe.duration_sec is not None
            else (source_probe.duration_sec or 0.0)
        )
        rel_path = str(target_path.relative_to(self.settings.storage_root))

        return ExtractedAudioResult(
            extracted_path=target_path,
            relative_path=rel_path,
            sha256_hash=sha256_hex,
            size_bytes=size_bytes,
            duration_sec=round(float(duration_sec), 4),
            sample_rate=wav_probe.sample_rate or self.settings.audio_sample_rate,
            channels=wav_probe.channels or self.settings.audio_channels,
            audio_stream_offset_sec=source_probe.audio_stream_offset_sec,
            timeline_offset_preserved=True,
            source_probe=source_probe,
        )
