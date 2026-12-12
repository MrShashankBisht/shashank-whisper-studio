"""Versioned transcript and Editing Timeline JSON exporter service.

Supports versioned exports (``EXPORT_SCHEMA_VERSION = "1.0.0"``) across:
- ``json``: Structured transcript JSON with segments, words, and runtime metrics.
- ``srt``: SubRip subtitle cues.
- ``vtt``: WebVTT cues with optional inline karaoke word timing tags.
- ``txt``: Plain-text transcript with optional timestamps.
- ``csv``: Segment-level or word-level CSV.
- ``timeline_json``: Non-destructive Editing Timeline JSON preserving source SHA-256,
  FPS, time base, audio stream offset, segments, words, sentence/word/karaoke overlays,
  and separated visual styling metadata.
"""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from backend.app.core.config import Settings, get_settings
from backend.app.models.editing import TextOverlay
from backend.app.models.media import MediaFile
from backend.app.models.transcription import (
    TranscriptionResultRecord,
    TranscriptSegmentRecord,
)
from backend.app.services.file_registry import resolve_safe_storage_path

EXPORT_SCHEMA_VERSION = "1.0.0"

DEFAULT_STYLE_PRESETS: Dict[str, Dict[str, Any]] = {
    "sentence_default": {
        "style_id": "sentence_default",
        "name": "Sentence Caption Default",
        "font_family": "Inter",
        "font_size_px": 32,
        "font_weight": 600,
        "color": "#F8FAFC",
        "background_color": "rgba(15, 23, 42, 0.78)",
        "outline_color": "#020617",
        "outline_width_px": 2,
        "position": {"anchor": "bottom_center", "x_pct": 50.0, "y_pct": 88.0},
        "padding_px": {"x": 16, "y": 8},
        "border_radius_px": 8,
        "animation": "fade",
    },
    "word_default": {
        "style_id": "word_default",
        "name": "Word Pop Caption",
        "font_family": "Inter",
        "font_size_px": 40,
        "font_weight": 700,
        "color": "#FFFFFF",
        "background_color": "rgba(15, 23, 42, 0.65)",
        "outline_color": "#020617",
        "outline_width_px": 3,
        "position": {"anchor": "center", "x_pct": 50.0, "y_pct": 78.0},
        "padding_px": {"x": 14, "y": 6},
        "border_radius_px": 10,
        "animation": "pop",
    },
    "karaoke_base": {
        "style_id": "karaoke_base",
        "name": "Karaoke Base Caption",
        "font_family": "Inter",
        "font_size_px": 36,
        "font_weight": 700,
        "color": "#CBD5E1",
        "background_color": "rgba(2, 6, 23, 0.80)",
        "outline_color": "#020617",
        "outline_width_px": 2,
        "position": {"anchor": "bottom_center", "x_pct": 50.0, "y_pct": 84.0},
        "padding_px": {"x": 18, "y": 10},
        "border_radius_px": 10,
        "animation": "karaoke_sweep",
    },
    "karaoke_highlight": {
        "style_id": "karaoke_highlight",
        "name": "Karaoke Active Word Highlight",
        "font_family": "Inter",
        "font_size_px": 36,
        "font_weight": 800,
        "color": "#38BDF8",
        "background_color": "rgba(56, 189, 248, 0.18)",
        "outline_color": "#0F172A",
        "outline_width_px": 2,
        "scale": 1.06,
    },
}


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds as SRT timestamp ``HH:MM:SS,mmm``."""
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_vtt_timestamp(seconds: float) -> str:
    """Format seconds as WebVTT timestamp ``HH:MM:SS.mmm``."""
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def _active_segments(segments: Sequence[TranscriptSegmentRecord]) -> List[TranscriptSegmentRecord]:
    return [seg for seg in segments if seg.deleted_at is None]


def _active_words(seg: TranscriptSegmentRecord) -> List[Any]:
    return [w for w in seg.words if w.deleted_at is None]


def _serialize_segments(segments: Sequence[TranscriptSegmentRecord]) -> List[Dict[str, Any]]:
    serialized: List[Dict[str, Any]] = []
    for seg in _active_segments(segments):
        word_dicts = [
            {
                "id": str(w.id),
                "word_index": w.word_index,
                "word": w.word,
                "start": w.start_sec,
                "end": w.end_sec,
                "duration": round(max(0.0, w.end_sec - w.start_sec), 3),
                "probability": w.probability,
                "is_edited": w.is_edited,
            }
            for w in _active_words(seg)
        ]
        serialized.append(
            {
                "id": str(seg.id),
                "segment_index": seg.segment_index,
                "start": seg.start_sec,
                "end": seg.end_sec,
                "duration": round(max(0.0, seg.end_sec - seg.start_sec), 3),
                "text": seg.text,
                "original_text": seg.original_text,
                "is_edited": seg.is_edited,
                "speaker_id": str(seg.speaker_id) if seg.speaker_id else None,
                "avg_logprob": seg.avg_logprob,
                "no_speech_prob": seg.no_speech_prob,
                "compression_ratio": seg.compression_ratio,
                "words": word_dicts,
            }
        )
    return serialized


def _compute_time_base_rational(fps: Optional[float]) -> str:
    if fps is None or fps <= 0:
        return "1/1000"
    rounded = round(fps)
    if abs(fps - rounded) < 1e-4:
        return f"1/{int(rounded)}"
    if abs(fps - 29.97) < 0.01:
        return "1001/30000"
    if abs(fps - 23.976) < 0.01:
        return "1001/24000"
    if abs(fps - 59.94) < 0.01:
        return "1001/60000"
    return f"1000/{int(round(fps * 1000))}"


def _register_style(
    styles_registry: Dict[str, Dict[str, Any]],
    *,
    overlay_type: str,
    style_json: Optional[Dict[str, Any]],
) -> tuple[str, Optional[str]]:
    """Separate visual styling into ``styles_registry`` and return (style_id, highlight_style_id)."""
    default_id_map = {
        "sentence": "sentence_default",
        "word": "word_default",
        "karaoke": "karaoke_base",
        "custom": "sentence_default",
    }
    base_default_id = default_id_map.get(overlay_type, "sentence_default")
    if base_default_id not in styles_registry:
        styles_registry[base_default_id] = copy.deepcopy(DEFAULT_STYLE_PRESETS[base_default_id])

    highlight_style_id: Optional[str] = None
    if overlay_type == "karaoke":
        highlight_style_id = "karaoke_highlight"
        if highlight_style_id not in styles_registry:
            styles_registry[highlight_style_id] = copy.deepcopy(
                DEFAULT_STYLE_PRESETS["karaoke_highlight"]
            )

    if not style_json:
        return base_default_id, highlight_style_id

    explicit_id = style_json.get("style_id")
    if isinstance(explicit_id, str) and explicit_id in DEFAULT_STYLE_PRESETS and len(style_json) == 1:
        if explicit_id not in styles_registry:
            styles_registry[explicit_id] = copy.deepcopy(DEFAULT_STYLE_PRESETS[explicit_id])
        return explicit_id, highlight_style_id

    custom_payload = copy.deepcopy(style_json)
    highlight_override = custom_payload.pop("highlight_style", None)
    if isinstance(highlight_override, dict) and highlight_override:
        hl_canonical = json.dumps(highlight_override, sort_keys=True, ensure_ascii=False)
        hl_id = f"custom_hl_{hashlib.sha256(hl_canonical.encode('utf-8')).hexdigest()[:10]}"
        merged_hl = copy.deepcopy(DEFAULT_STYLE_PRESETS["karaoke_highlight"])
        merged_hl.update(highlight_override)
        merged_hl["style_id"] = hl_id
        styles_registry[hl_id] = merged_hl
        highlight_style_id = hl_id

    if not custom_payload:
        return base_default_id, highlight_style_id

    canonical = json.dumps(custom_payload, sort_keys=True, ensure_ascii=False)
    style_id = (
        str(explicit_id)
        if isinstance(explicit_id, str) and explicit_id.strip()
        else f"custom_{hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:10]}"
    )
    if style_id not in styles_registry:
        merged = copy.deepcopy(DEFAULT_STYLE_PRESETS[base_default_id])
        merged.update(custom_payload)
        merged["style_id"] = style_id
        styles_registry[style_id] = merged
    return style_id, highlight_style_id


def generate_caption_overlays(
    segment_dicts: Sequence[Dict[str, Any]],
    *,
    mode: str,
    track_index: int = 0,
    styles_registry: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Generate sentence, word, or karaoke overlay cues from validated segments.

    Word and karaoke word-highlight cues are only emitted for segments with real
    aligned word timestamps; word timings are never fabricated.
    """
    registry = styles_registry if styles_registry is not None else {}
    generated: List[Dict[str, Any]] = []

    if mode == "sentence":
        style_id, _ = _register_style(registry, overlay_type="sentence", style_json=None)
        for seg in segment_dicts:
            generated.append(
                {
                    "id": f"auto-sentence-{seg['segment_index']}",
                    "overlay_type": "sentence",
                    "source_segment_id": seg["id"],
                    "text": seg["text"],
                    "start": seg["start"],
                    "end": seg["end"],
                    "track_index": track_index,
                    "is_enabled": True,
                    "style_id": style_id,
                    "generated": True,
                }
            )
        return generated

    if mode == "word":
        style_id, _ = _register_style(registry, overlay_type="word", style_json=None)
        for seg in segment_dicts:
            for w in seg.get("words") or []:
                generated.append(
                    {
                        "id": f"auto-word-{seg['segment_index']}-{w['word_index']}",
                        "overlay_type": "word",
                        "source_segment_id": seg["id"],
                        "text": w["word"],
                        "start": w["start"],
                        "end": w["end"],
                        "track_index": track_index,
                        "is_enabled": True,
                        "style_id": style_id,
                        "generated": True,
                    }
                )
        return generated

    if mode == "karaoke":
        style_id, highlight_style_id = _register_style(
            registry, overlay_type="karaoke", style_json=None
        )
        for seg in segment_dicts:
            words = seg.get("words") or []
            word_highlights = [
                {
                    "word_index": w["word_index"],
                    "word": w["word"],
                    "start": w["start"],
                    "end": w["end"],
                }
                for w in words
            ]
            generated.append(
                {
                    "id": f"auto-karaoke-{seg['segment_index']}",
                    "overlay_type": "karaoke",
                    "source_segment_id": seg["id"],
                    "text": seg["text"],
                    "start": seg["start"],
                    "end": seg["end"],
                    "track_index": track_index,
                    "is_enabled": True,
                    "style_id": style_id,
                    "highlight_style_id": highlight_style_id,
                    "highlight_granularity": "word" if word_highlights else "segment",
                    "word_highlights": word_highlights,
                    "generated": True,
                }
            )
        return generated

    raise ValueError(f"Unsupported overlay generation mode: '{mode}'")


def _collect_word_highlights_for_range(
    segment_dicts: Sequence[Dict[str, Any]],
    *,
    start: float,
    end: float,
) -> List[Dict[str, Any]]:
    highlights: List[Dict[str, Any]] = []
    for seg in segment_dicts:
        if seg["end"] <= start or seg["start"] >= end:
            continue
        for w in seg.get("words") or []:
            if w["end"] <= start or w["start"] >= end:
                continue
            highlights.append(
                {
                    "word_index": w["word_index"],
                    "word": w["word"],
                    "start": w["start"],
                    "end": w["end"],
                }
            )
    return highlights


def render_export_bytes(
    *,
    fmt: str,
    result: TranscriptionResultRecord,
    media_file: MediaFile,
    segments: Sequence[TranscriptSegmentRecord],
    overlays: Sequence[TextOverlay],
    options: Optional[Dict[str, Any]] = None,
) -> tuple[bytes, str]:
    """Serialize a transcription result into the requested format and return ``(bytes, ext)``."""
    opts = options or {}
    active_segs = _active_segments(segments)

    if fmt == "txt":
        include_ts = bool(opts.get("include_timestamps", False))
        if include_ts and active_segs:
            text = "\n".join(
                f"[{format_vtt_timestamp(seg.start_sec)} --> {format_vtt_timestamp(seg.end_sec)}] {seg.text.strip()}"
                for seg in active_segs
            )
        else:
            text = "\n".join(seg.text.strip() for seg in active_segs if seg.text.strip()).strip()
            if not text:
                text = (result.full_text or "").strip()
        body = (text + "\n") if text else ""
        return body.encode("utf-8"), ".txt"

    if fmt == "srt":
        lines: List[str] = []
        for idx, seg in enumerate(active_segs, start=1):
            lines.append(str(idx))
            lines.append(
                f"{format_srt_timestamp(seg.start_sec)} --> {format_srt_timestamp(seg.end_sec)}"
            )
            lines.append(seg.text.strip())
            lines.append("")
        return "\n".join(lines).encode("utf-8"), ".srt"

    if fmt == "vtt":
        karaoke = bool(opts.get("karaoke", False))
        lines = ["WEBVTT", ""]
        for idx, seg in enumerate(active_segs, start=1):
            lines.append(str(idx))
            lines.append(
                f"{format_vtt_timestamp(seg.start_sec)} --> {format_vtt_timestamp(seg.end_sec)}"
            )
            words = _active_words(seg)
            if karaoke and words:
                cue_parts = []
                for w_idx, w in enumerate(words):
                    if w_idx == 0 and abs(w.start_sec - seg.start_sec) < 1e-3:
                        cue_parts.append(w.word)
                    else:
                        prefix = " " if w_idx > 0 else ""
                        cue_parts.append(
                            f"{prefix}<{format_vtt_timestamp(w.start_sec)}><c>{w.word}</c>"
                        )
                lines.append("".join(cue_parts))
            else:
                lines.append(seg.text.strip())
            lines.append("")
        return "\n".join(lines).encode("utf-8"), ".vtt"

    if fmt == "csv":
        granularity = str(opts.get("granularity", "segment")).lower()
        buf = io.StringIO()
        writer = csv.writer(buf)
        if granularity == "word":
            writer.writerow(
                [
                    "segment_index",
                    "word_index",
                    "start_sec",
                    "end_sec",
                    "duration_sec",
                    "word",
                    "probability",
                    "is_edited",
                ]
            )
            for seg in active_segs:
                for w in _active_words(seg):
                    writer.writerow(
                        [
                            seg.segment_index,
                            w.word_index,
                            w.start_sec,
                            w.end_sec,
                            round(max(0.0, w.end_sec - w.start_sec), 3),
                            w.word,
                            w.probability if w.probability is not None else "",
                            w.is_edited,
                        ]
                    )
        else:
            writer.writerow(
                [
                    "segment_index",
                    "start_sec",
                    "end_sec",
                    "duration_sec",
                    "text",
                    "original_text",
                    "is_edited",
                    "timing_granularity",
                ]
            )
            for seg in active_segs:
                seg_granularity = "word" if _active_words(seg) else "segment"
                writer.writerow(
                    [
                        seg.segment_index,
                        seg.start_sec,
                        seg.end_sec,
                        round(max(0.0, seg.end_sec - seg.start_sec), 3),
                        seg.text,
                        seg.original_text,
                        seg.is_edited,
                        seg_granularity,
                    ]
                )
        return buf.getvalue().encode("utf-8"), ".csv"

    segment_dicts = _serialize_segments(active_segs)
    word_alignment_available = any(len(s["words"]) > 0 for s in segment_dicts)
    exported_at = datetime.now(timezone.utc).isoformat()

    if fmt == "json":
        payload = {
            "schema_version": EXPORT_SCHEMA_VERSION,
            "export_type": "transcript_json",
            "exported_at": exported_at,
            "result_id": str(result.id),
            "job_id": str(result.job_id),
            "media_file_id": str(media_file.id),
            "source_media": {
                "media_file_id": str(media_file.id),
                "filename": media_file.sanitized_filename,
                "sha256_hash": media_file.sha256_hash,
                "duration_sec": media_file.duration_sec,
                "fps": media_file.fps,
                "audio_stream_offset_sec": media_file.audio_stream_offset_sec,
            },
            "detected_language": result.detected_language,
            "timing_granularity": result.timing_granularity,
            "word_timestamps_enabled": result.word_timestamps_enabled,
            "word_alignment_available": word_alignment_available,
            "text": result.full_text,
            "segments": segment_dicts,
            "metrics": result.metrics_json,
        }
        return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"), ".json"

    if fmt == "timeline_json":
        styles_registry: Dict[str, Dict[str, Any]] = {}
        overlay_dicts: List[Dict[str, Any]] = []

        for o in overlays:
            if o.deleted_at is not None:
                continue
            style_id, highlight_style_id = _register_style(
                styles_registry,
                overlay_type=o.overlay_type,
                style_json=o.style_json,
            )
            item: Dict[str, Any] = {
                "id": str(o.id),
                "overlay_type": o.overlay_type,
                "text": o.text,
                "start": o.start_sec,
                "end": o.end_sec,
                "track_index": o.track_index,
                "is_enabled": o.is_enabled,
                "style_id": style_id,
                "generated": False,
            }
            if o.overlay_type == "karaoke":
                highlights = _collect_word_highlights_for_range(
                    segment_dicts,
                    start=o.start_sec,
                    end=o.end_sec,
                )
                item["highlight_style_id"] = highlight_style_id
                item["highlight_granularity"] = "word" if highlights else "segment"
                item["word_highlights"] = highlights
            overlay_dicts.append(item)

        requested_modes = opts.get("include_overlay_modes") or []
        if isinstance(requested_modes, str):
            requested_modes = [requested_modes]
        next_track = (
            max((o["track_index"] for o in overlay_dicts), default=-1) + 1
        )
        for mode in requested_modes:
            overlay_dicts.extend(
                generate_caption_overlays(
                    segment_dicts,
                    mode=str(mode),
                    track_index=next_track,
                    styles_registry=styles_registry,
                )
            )
            next_track += 1

        frame_duration_sec = (
            round(1.0 / media_file.fps, 6)
            if media_file.fps and media_file.fps > 0
            else None
        )
        payload = {
            "schema_version": EXPORT_SCHEMA_VERSION,
            "export_type": "editing_timeline",
            "exported_at": exported_at,
            "source_media": {
                "media_file_id": str(media_file.id),
                "filename": media_file.sanitized_filename,
                "sha256_hash": media_file.sha256_hash,
                "extracted_audio_path": media_file.extracted_audio_path,
                "duration_sec": media_file.duration_sec,
                "fps": media_file.fps,
                "frame_duration_sec": frame_duration_sec,
                "time_base": "seconds",
                "time_base_rational": _compute_time_base_rational(media_file.fps),
                "audio_stream_offset_sec": media_file.audio_stream_offset_sec,
            },
            "transcript": {
                "result_id": str(result.id),
                "job_id": str(result.job_id),
                "detected_language": result.detected_language,
                "timing_granularity": result.timing_granularity,
                "word_timestamps_enabled": result.word_timestamps_enabled,
                "word_alignment_available": word_alignment_available,
                "segments": segment_dicts,
            },
            "styles": styles_registry,
            "overlays": overlay_dicts,
            "options": opts,
        }
        return (
            json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"),
            ".timeline.json",
        )

    raise ValueError(f"Unsupported export format: {fmt}")


def write_export_artifact(
    *,
    result_id: uuid.UUID,
    export_id: uuid.UUID,
    content: bytes,
    extension: str,
    settings: Optional[Settings] = None,
) -> tuple[str, int, str]:
    """Atomically write export bytes to storage/exports and return ``(rel_path, size, sha256)``."""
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
