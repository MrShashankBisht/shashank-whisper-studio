"""Non-destructive timeline editing models: overlays, revisions, and exports."""

from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.database import Base
from backend.app.models.mixins import (
    JSONType,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class TextOverlay(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Caption or stylized text overlay track entry for timeline editing."""

    __tablename__ = "text_overlays"
    __table_args__ = (
        CheckConstraint("start_sec >= 0 AND end_sec > start_sec", name="valid_overlay_bounds"),
        Index("ix_overlays_result_time", "result_id", "start_sec", "end_sec"),
    )

    result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transcription_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    overlay_type: Mapped[str] = mapped_column(String(32), nullable=False, default="sentence")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    start_sec: Mapped[float] = mapped_column(Float, nullable=False)
    end_sec: Mapped[float] = mapped_column(Float, nullable=False)
    track_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    style_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


class TimelineRevision(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Immutable non-destructive timeline revision snapshot."""

    __tablename__ = "timeline_revisions"
    __table_args__ = (
        UniqueConstraint("result_id", "revision_number", name="uq_revisions_result_number"),
        Index("ix_revisions_project_created", "project_id", "created_at"),
    )

    result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transcription_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    parent_revision_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("timeline_revisions.id", ondelete="SET NULL"),
        nullable=True,
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    snapshot_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


class ExportRecord(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Persisted export artifact metadata and SHA-256 checksum."""

    __tablename__ = "export_records"
    __table_args__ = (
        Index("ix_exports_result_format", "result_id", "format"),
    )

    result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transcription_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    format: Mapped[str] = mapped_column(String(32), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False, unique=True)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    options_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
