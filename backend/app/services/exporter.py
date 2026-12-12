"""Versioned transcript and editing timeline exporter service."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.app.core.config import Settings, get_settings
from backend.app.models.editing import TextOverlay
from backend.app.models.media import MediaFile
from backend.app.models.transcription import (
    TranscriptionResultRecord,
    TranscriptSegmentRecord,
)
from backend.app.services.file_registry import resolve_safe_storage_path

EXPORT_SCHEMA_VERSION = "1.0.0"


def _format_srt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _format_vtt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def render_export_bytes(
    *,
    fmt: str,
    result: TranscriptionResultRecord,
    media_file: MediaFile,
    segments: List[TranscriptSegmentRecord],
    overlays: List[TextOverlay],
    options: Optional[Dict[str, Any]] = None,
) -> tuple[bytes, str]:
    """Serialize a transcription result into the requested format and return (bytes, ext)."""
    opts = options or {}
    if fmt == "txt":
        text = "\n".join(seg.text for seg in segments if seg.deleted_at is None).strip()
        if not text:
            text = result.full_text
        return (text + "\n").encode("utf-8"), ".txt"

    if fmt == "srt":
        lines: List[str] = []
        active_segs = [s for s in segments if s.deleted_at is None]
        for idx, seg in enumerate(active_segs, start=1):
            lines.append(str(idx))
            lines.append(f"{_format_srt_ts(seg.start_sec)} --> {_format_srt_ts(seg.end_sec)}")
            lines.append(seg.text.strip())
            lines.append("")
        return "\n".join(lines).encode("utf-8"), ".srt"

    if fmt == "vtt":
        lines = ["WEBVTT", ""]
        active_segs = [s for s in segments if s.deleted_at is None]
        for idx, seg in enumerate(active_segs, start=1):
            lines.append(str(idx))
            lines.append(f"{_format_vtt_ts(seg.start_sec)} --> {_format_vtt_ts(seg.end_sec)}")
            lines.append(seg.text.strip())
            lines.append("")
        return "\n".join(lines).encode("utf-8"), ".vtt"

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["segment_index", "start_sec", "end_sec", "text", "is_edited"])
        for seg in segments:
            if seg.deleted_at is not None:
                continue
            writer.writerow([seg.segment_index, seg.start_sec, seg.end_sec, seg.text, seg.is_edited])
        return buf.getvalue().encode("utf-8"), ".csv"

    segment_dicts = []
    for seg in segments:
        if seg.deleted_at is not None:
            continue
        word_dicts = [
            {
                "word_index": w.word_index,
                "word": w.word,
                "start": w.start_sec,
                "end": w.end_sec,
                "probability": w.probability,
                "is_edited": w.is_edited,
            }
            for w in seg.words
            if w.deleted_at is None
        ]
        segment_dicts.append(
            {
                "id": str(seg.id),
                "segment_index": seg.segment_index,
                "start": seg.start_sec,
                "end": seg.end_sec,
                "text": seg.text,
                "original_text": seg.original_text,
                "is_edited": seg.is_edited,
                "avg_logprob": seg.avg_logprob,
                "no_speech_prob": seg.no_speech_prob,
                "compression_ratio": seg.compression_ratio,
                "words": word_dicts,
            }
        )

    if fmt == "json":
        payload = {
            "schema_version": EXPORT_SCHEMA_VERSION,
            "result_id": str(result.id),
            "job_id": str(result.job_id),
            "media_file_id": str(media_file.id),
            "detected_language": result.detected_language,
            "timing_granularity": result.timing_granularity,
            "word_timestamps_enabled": result.word_timestamps_enabled,
            "text": result.full_text,
            "segments": segment_dicts,
            "metrics": result.metrics_json,
        }
        return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"), ".json"

    if fmt == "timeline_json":
        overlay_dicts = [
            {
                "id": str(o.id),
                "overlay_type": o.overlay_type,
                "text": o.text,
                "start": o.start_sec,
                "end": o.end_sec,
                "track_index": o.track_index,
                "is_enabled": o.is_enabled,
                "style": o.style_json,
            }
            for o in overlays
            if o.deleted_at is None
        ]
        payload = {
            "schema_version": EXPORT_SCHEMA_VERSION,
            "export_type": "editing_timeline",
            "source_media": {
                "media_file_id": str(media_file.id),
                "filename": media_file.sanitized_filename,
                "sha256_hash": media_file.sha256_hash,
                "duration_sec": media_file.duration_sec,
                "fps": media_file.fps,
                "time_base": "seconds",
                "audio_stream_offset_sec": media_file.audio_stream_offset_sec,
            },
            "transcript": {
                "result_id": str(result.id),
                "detected_language": result.detected_language,
                "timing_granularity": result.timing_granularity,
                "segments": segment_dicts,
            },
            "overlays": overlay_dicts,
            "options": opts,
        }
        return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"), ".timeline.json"

    raise ValueError(f"Unsupported export format: {fmt}")


def write_export_artifact(
    *,
    result_id: uuid.UUID,
    export_id: uuid.UUID,
    content: bytes,
    extension: str,
    settings: Optional[Settings] = None,
) -> tuple[str, int, str]:
    """Atomically write export bytes to storage/exports and return (rel_path, size, sha256)."""
    cfg = settings or get_settings()
    cfg.ensure_storage_dirs()

    export_dir = resolve_safe_storage_path(str(result_id), cfg.storage_exports_dir)
    export_dir.mkdir(parents=True, exist_ok=True)
    target_path = resolve_safe_storage_path(
        export_dir / f"{export_id}{extension}",
        cfg.storage_exports_dir,
    )
    tmp_path = resolve_safe_storage_path(
        f"export_{export_id}.part",
        cfg.storage_temporary_dir,
    )

    sha256_hex = hashlib.sha256(content).hexdigest()
    try:
        with tmp_path.open("wb") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    rel_path = str(target_path.relative_to(cfg.storage_root))
    return rel_path, len(content), sha256_hex
