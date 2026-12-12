"""Timestamp alignment, invariant validation, and durable transcript persistence.

Enforces strict monotonic ordering, ``start < end``, duration bounds, and honest
``timing_granularity`` flagging without ever fabricating word-level timestamps.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.editing import TimelineRevision
from backend.app.models.media import MediaFile
from backend.app.models.system import ModelRegistry
from backend.app.models.transcription import (
    TranscriptionJob,
    TranscriptionResultRecord,
    TranscriptSegmentRecord,
    TranscriptWordRecord,
)
from backend.app.services.transcription_engine import (
    TranscriptSegment,
    TranscriptionResult,
    WordTimestamp,
)


class TimestampInvariantError(ValueError):
    """Raised when transcript segment or word timestamps violate ordering/bound invariants."""


@dataclass
class AlignedTranscript:
    """Validated, timeline-aligned segments and honest granularity metadata."""

    segments: List[TranscriptSegment]
    timing_granularity: str  # "word" | "partial" | "segment"
    word_alignment_available: bool
    word_alignment_coverage: float
    missing_word_segment_indices: List[int] = field(default_factory=list)
    timeline_offset_applied_sec: float = 0.0
    notes: List[str] = field(default_factory=list)


def _round_ts(value: float) -> float:
    return round(float(value), 3)


def verify_timestamp_invariants(
    segments: Sequence[TranscriptSegment],
    *,
    media_duration_sec: Optional[float] = None,
) -> None:
    """Assert strict segment and word timestamp invariants, raising on violation."""
    prev_seg_end = 0.0
    max_bound = _round_ts(media_duration_sec) if media_duration_sec and media_duration_sec > 0 else None

    for idx, seg in enumerate(segments):
        if seg.index != idx:
            raise TimestampInvariantError(
                f"Segment index mismatch at position {idx}: got {seg.index}."
            )
        if seg.start < 0.0:
            raise TimestampInvariantError(f"Segment {idx} has negative start {seg.start}.")
        if seg.end <= seg.start:
            raise TimestampInvariantError(
                f"Segment {idx} violates start < end ({seg.start} >= {seg.end})."
            )
        if seg.start < prev_seg_end:
            raise TimestampInvariantError(
                f"Segment {idx} is non-monotonic ({seg.start} < previous end {prev_seg_end})."
            )
        if max_bound is not None and seg.end > max_bound + 1e-6:
            raise TimestampInvariantError(
                f"Segment {idx} exceeds media duration ({seg.end} > {max_bound})."
            )

        prev_word_end = seg.start
        for w_idx, word in enumerate(seg.words):
            if word.start < 0.0:
                raise TimestampInvariantError(
                    f"Segment {idx} word {w_idx} has negative start {word.start}."
                )
            if word.end <= word.start:
                raise TimestampInvariantError(
                    f"Segment {idx} word {w_idx} violates start < end ({word.start} >= {word.end})."
                )
            if word.start < seg.start - 1e-6 or word.end > seg.end + 1e-6:
                raise TimestampInvariantError(
                    f"Segment {idx} word {w_idx} ({word.start}..{word.end}) "
                    f"falls outside segment bounds ({seg.start}..{seg.end})."
                )
            if word.start < prev_word_end:
                raise TimestampInvariantError(
                    f"Segment {idx} word {w_idx} is non-monotonic ({word.start} < {prev_word_end})."
                )
            if max_bound is not None and word.end > max_bound + 1e-6:
                raise TimestampInvariantError(
                    f"Segment {idx} word {w_idx} exceeds media duration ({word.end} > {max_bound})."
                )
            prev_word_end = word.end

        prev_seg_end = seg.end


def align_and_validate_segments(
    segments: Sequence[TranscriptSegment],
    *,
    media_duration_sec: Optional[float] = None,
    audio_stream_offset_sec: float = 0.0,
    word_timestamps_enabled: bool = True,
    apply_timeline_offset: bool = True,
) -> AlignedTranscript:
    """Align transcript segments onto the original media timeline and enforce invariants.

    Never fabricates word timestamps by subdividing segment durations. If word
    alignments are disabled or absent for any/all segments, flags ``timing_granularity``
    honestly as ``"segment"`` or ``"partial"``.
    """
    notes: List[str] = []
    max_bound: Optional[float] = (
        _round_ts(media_duration_sec)
        if media_duration_sec is not None and media_duration_sec > 0.0
        else None
    )

    offset_sec = 0.0
    if apply_timeline_offset and audio_stream_offset_sec > 0.0:
        if max_bound is None or audio_stream_offset_sec < max_bound:
            offset_sec = round(float(audio_stream_offset_sec), 6)
            notes.append(f"Applied audio stream timeline offset +{offset_sec:.3f}s.")
        else:
            notes.append(
                f"Skipped timeline offset {audio_stream_offset_sec:.3f}s because it exceeds media duration {max_bound:.3f}s."
            )

    aligned: List[TranscriptSegment] = []
    prev_seg_end = 0.0

    for raw_seg in segments:
        text = str(raw_seg.text or "").strip()
        if not text:
            continue

        seg_start = _round_ts(max(0.0, float(raw_seg.start) + offset_sec))
        seg_end = _round_ts(max(0.0, float(raw_seg.end) + offset_sec))
        if max_bound is not None:
            seg_start = min(seg_start, max_bound)
            seg_end = min(seg_end, max_bound)

        if seg_start < prev_seg_end:
            seg_start = prev_seg_end
        if seg_end <= seg_start:
            continue

        aligned_words: List[WordTimestamp] = []
        if word_timestamps_enabled and raw_seg.words:
            prev_word_end = seg_start
            for raw_word in raw_seg.words:
                w_text = str(raw_word.word or "").strip()
                if not w_text:
                    continue
                w_start = _round_ts(max(seg_start, float(raw_word.start) + offset_sec))
                w_end = _round_ts(min(seg_end, float(raw_word.end) + offset_sec))
                if max_bound is not None:
                    w_start = min(w_start, max_bound)
                    w_end = min(w_end, max_bound)

                if w_start < prev_word_end:
                    w_start = prev_word_end
                if w_end <= w_start:
                    continue

                aligned_words.append(
                    WordTimestamp(
                        word=w_text,
                        start=w_start,
                        end=w_end,
                        probability=raw_word.probability,
                    )
                )
                prev_word_end = w_end

        aligned.append(
            TranscriptSegment(
                index=len(aligned),
                start=seg_start,
                end=seg_end,
                text=text,
                words=aligned_words,
                avg_logprob=raw_seg.avg_logprob,
                no_speech_prob=raw_seg.no_speech_prob,
                compression_ratio=raw_seg.compression_ratio,
            )
        )
        prev_seg_end = seg_end

    total_segments = len(aligned)
    missing_indices = [seg.index for seg in aligned if not seg.words]
    segments_with_words = total_segments - len(missing_indices)

    if not word_timestamps_enabled:
        timing_granularity = "segment"
        word_alignment_available = False
        coverage = 0.0
        notes.append("Word-level timestamps were disabled for this job; segment granularity only.")
    elif total_segments == 0:
        timing_granularity = "segment"
        word_alignment_available = False
        coverage = 0.0
        notes.append("No speech segments detected.")
    elif segments_with_words == 0:
        timing_granularity = "segment"
        word_alignment_available = False
        coverage = 0.0
        notes.append(
            "Word-level alignment unavailable from engine output; preserved honest segment-level timestamps only."
        )
    elif missing_indices:
        timing_granularity = "partial"
        word_alignment_available = True
        coverage = round(segments_with_words / total_segments, 4)
        notes.append(
            f"Word-level alignment missing on {len(missing_indices)}/{total_segments} segments; no word timings fabricated."
        )
    else:
        timing_granularity = "word"
        word_alignment_available = True
        coverage = 1.0

    verify_timestamp_invariants(aligned, media_duration_sec=max_bound)

    return AlignedTranscript(
        segments=aligned,
        timing_granularity=timing_granularity,
        word_alignment_available=word_alignment_available,
        word_alignment_coverage=coverage,
        missing_word_segment_indices=missing_indices,
        timeline_offset_applied_sec=offset_sec,
        notes=notes,
    )


def persist_transcription_result(
    db: Session,
    *,
    job: TranscriptionJob,
    media_file: MediaFile,
    result: TranscriptionResult,
    apply_timeline_offset: bool = True,
) -> TranscriptionResultRecord:
    """Validate timestamps, persist Result/Segments/Words/Revision, and mark job completed."""
    effective_duration = media_file.duration_sec
    if (effective_duration is None or effective_duration <= 0) and result.metrics.audio_duration_sec > 0:
        effective_duration = result.metrics.audio_duration_sec
        media_file.duration_sec = effective_duration

    aligned = align_and_validate_segments(
        result.segments,
        media_duration_sec=effective_duration,
        audio_stream_offset_sec=media_file.audio_stream_offset_sec or 0.0,
        word_timestamps_enabled=result.word_timestamps_enabled,
        apply_timeline_offset=apply_timeline_offset,
    )

    full_text = " ".join(seg.text for seg in aligned.segments).strip() or result.text
    raw_metadata: Dict[str, Any] = {
        "language_mode": result.language_mode,
        "word_alignment_available": aligned.word_alignment_available,
        "word_alignment_coverage": aligned.word_alignment_coverage,
        "missing_word_segment_indices": aligned.missing_word_segment_indices,
        "timeline_offset_applied_sec": aligned.timeline_offset_applied_sec,
        "alignment_notes": aligned.notes,
    }

    res_row = TranscriptionResultRecord(
        job_id=job.id,
        media_file_id=media_file.id,
        detected_language=result.detected_language,
        full_text=full_text,
        word_timestamps_enabled=result.word_timestamps_enabled,
        timing_granularity=aligned.timing_granularity,
        vad_segments_json=[v.to_dict() for v in result.vad_segments],
        metrics_json=result.metrics.to_dict(),
        raw_metadata_json=raw_metadata,
    )
    db.add(res_row)
    db.flush()

    snapshot_segments: List[Dict[str, Any]] = []
    for seg in aligned.segments:
        seg_row = TranscriptSegmentRecord(
            result_id=res_row.id,
            segment_index=seg.index,
            start_sec=seg.start,
            end_sec=seg.end,
            text=seg.text,
            original_text=seg.text,
            avg_logprob=seg.avg_logprob,
            no_speech_prob=seg.no_speech_prob,
            compression_ratio=seg.compression_ratio,
            is_edited=False,
        )
        db.add(seg_row)
        db.flush()

        for w_idx, word in enumerate(seg.words):
            db.add(
                TranscriptWordRecord(
                    segment_id=seg_row.id,
                    word_index=w_idx,
                    word=word.word,
                    start_sec=word.start,
                    end_sec=word.end,
                    probability=word.probability,
                    is_edited=False,
                )
            )
        snapshot_segments.append(seg.to_dict())

    db.add(
        TimelineRevision(
            result_id=res_row.id,
            project_id=job.project_id,
            created_by_id=job.created_by_id,
            revision_number=1,
            summary="Initial transcription output",
            snapshot_json={
                "timing_granularity": aligned.timing_granularity,
                "timeline_offset_applied_sec": aligned.timeline_offset_applied_sec,
                "segments": snapshot_segments,
            },
        )
    )

    model_row = (
        db.execute(
            select(ModelRegistry).where(ModelRegistry.model_id == result.metrics.model_id)
        )
        .scalar_one_or_none()
    )
    if model_row is not None:
        model_row.last_loaded_at = datetime.now(timezone.utc)
        model_row.avg_rtf = result.metrics.rtf

    completed_at = datetime.now(timezone.utc)
    job.status = "completed"
    job.stage = "completed"
    job.progress_pct = 100.0
    job.completed_at = completed_at
    job.last_heartbeat_at = completed_at
    job.processing_duration_sec = result.metrics.processing_duration_sec
    job.rtf = result.metrics.rtf
    job.peak_rss_mb = result.metrics.peak_rss_mb
    job.mlx_peak_memory_mb = result.metrics.mlx_peak_memory_mb

    db.flush()
    return res_row
