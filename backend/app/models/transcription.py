"""Transcription job, result, speaker, segment, and word models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.core.database import Base
from backend.app.models.mixins import (
    JSONType,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class TranscriptionJob(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Durable transcription lifecycle state in PostgreSQL."""

    __tablename__ = "transcription_jobs"
    __table_args__ = (
        Index("ix_jobs_status_queued", "status", "queued_at"),
        Index("ix_jobs_project_created", "project_id", "created_at"),
        UniqueConstraint("created_by_id", "idempotency_key", name="uq_jobs_user_idempotency"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    media_file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    language_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="auto")
    initial_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    word_timestamps_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    vad_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    condition_on_previous_text: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(64), nullable=False, default="queued")
    progress_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    celery_task_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    worker_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    queued_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_heartbeat_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    queue_wait_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    processing_duration_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rtf: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    peak_rss_mb: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mlx_peak_memory_mb: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="transcription_jobs")
    media_file: Mapped["MediaFile"] = relationship(back_populates="transcription_jobs")
    result: Mapped[Optional["TranscriptionResultRecord"]] = relationship(
        back_populates="job",
        uselist=False,
        cascade="all, delete-orphan",
    )


class TranscriptionResultRecord(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Committed transcription output linked 1:1 to a completed job."""

    __tablename__ = "transcription_results"

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transcription_jobs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    media_file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    detected_language: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    full_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    word_timestamps_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    timing_granularity: Mapped[str] = mapped_column(String(16), nullable=False, default="word")
    vad_segments_json: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    metrics_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    raw_metadata_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    job: Mapped["TranscriptionJob"] = relationship(back_populates="result")
    speakers: Mapped[List["Speaker"]] = relationship(
        back_populates="result",
        cascade="all, delete-orphan",
    )
    segments: Mapped[List["TranscriptSegmentRecord"]] = relationship(
        back_populates="result",
        cascade="all, delete-orphan",
        order_by="TranscriptSegmentRecord.segment_index",
    )


class Speaker(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Optional speaker label attached to transcript segments."""

    __tablename__ = "speakers"
    __table_args__ = (
        UniqueConstraint("result_id", "label", name="uq_speakers_result_label"),
    )

    result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transcription_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    color_hex: Mapped[str] = mapped_column(String(16), nullable=False, default="#38bdf8")
    metadata_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    result: Mapped["TranscriptionResultRecord"] = relationship(back_populates="speakers")
    segments: Mapped[List["TranscriptSegmentRecord"]] = relationship(back_populates="speaker")


class TranscriptSegmentRecord(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Ordered transcript segment with strict start < end timestamp invariant."""

    __tablename__ = "transcript_segments"
    __table_args__ = (
        CheckConstraint("start_sec >= 0 AND end_sec > start_sec", name="valid_segment_bounds"),
        UniqueConstraint("result_id", "segment_index", name="uq_segments_result_index"),
        Index("ix_segments_result_time", "result_id", "start_sec", "end_sec"),
    )

    result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transcription_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    speaker_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("speakers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_sec: Mapped[float] = mapped_column(Float, nullable=False)
    end_sec: Mapped[float] = mapped_column(Float, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    avg_logprob: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    no_speech_prob: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    compression_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    result: Mapped["TranscriptionResultRecord"] = relationship(back_populates="segments")
    speaker: Mapped[Optional["Speaker"]] = relationship(back_populates="segments")
    words: Mapped[List["TranscriptWordRecord"]] = relationship(
        back_populates="segment",
        cascade="all, delete-orphan",
        order_by="TranscriptWordRecord.word_index",
    )


class TranscriptWordRecord(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Aligned word timestamp entry with strict start < end invariant."""

    __tablename__ = "transcript_words"
    __table_args__ = (
        CheckConstraint("start_sec >= 0 AND end_sec > start_sec", name="valid_word_bounds"),
        UniqueConstraint("segment_id", "word_index", name="uq_words_segment_index"),
        Index("ix_words_segment_time", "segment_id", "start_sec"),
    )

    segment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transcript_segments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    word_index: Mapped[int] = mapped_column(Integer, nullable=False)
    word: Mapped[str] = mapped_column(String(255), nullable=False)
    start_sec: Mapped[float] = mapped_column(Float, nullable=False)
    end_sec: Mapped[float] = mapped_column(Float, nullable=False)
    probability: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    segment: Mapped["TranscriptSegmentRecord"] = relationship(back_populates="words")
