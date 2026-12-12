"""Project, MediaFile, and FileIntegrityRecord models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.core.database import Base
from backend.app.models.mixins import (
    JSONType,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    utcnow,
)


class Project(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Logical workspace grouping media files, jobs, revisions, and exports."""

    __tablename__ = "projects"
    __table_args__ = (
        Index("ix_projects_owner_created", "owner_id", "created_at"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    default_language: Mapped[str] = mapped_column(String(32), nullable=False, default="auto")
    default_model: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="mlx-community/whisper-large-v3-turbo",
    )
    settings_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    owner: Mapped["User"] = relationship(back_populates="projects")
    media_files: Mapped[List["MediaFile"]] = relationship(back_populates="project")
    transcription_jobs: Mapped[List["TranscriptionJob"]] = relationship(back_populates="project")


class MediaFile(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Registered original media file with streaming SHA-256 and UUID identity."""

    __tablename__ = "media_files"
    __table_args__ = (
        Index("ix_media_files_project_created", "project_id", "created_at"),
        Index("ix_media_files_sha256_status", "sha256_hash", "status"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploaded_by_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    duplicate_of_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("media_files.id", ondelete="SET NULL"),
        nullable=True,
    )
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    sanitized_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False, unique=True)
    extracted_audio_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_extension: Mapped[str] = mapped_column(String(16), nullable=False)
    media_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="audio")
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    duration_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sample_rate: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    channels: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    fps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    audio_stream_offset_sec: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="registered", index=True)
    metadata_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)

    project: Mapped["Project"] = relationship(back_populates="media_files")
    integrity_records: Mapped[List["FileIntegrityRecord"]] = relationship(
        back_populates="media_file",
        cascade="all, delete-orphan",
    )
    transcription_jobs: Mapped[List["TranscriptionJob"]] = relationship(
        back_populates="media_file"
    )


class FileIntegrityRecord(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Audit trail of SHA-256 and file-size integrity verifications."""

    __tablename__ = "file_integrity_records"
    __table_args__ = (
        Index("ix_integrity_file_checked", "media_file_id", "checked_at"),
    )

    media_file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    checked_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    sha256_expected: Mapped[str] = mapped_column(String(64), nullable=False)
    sha256_actual: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    size_expected: Mapped[int] = mapped_column(BigInteger, nullable=False)
    size_actual: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
    )

    media_file: Mapped["MediaFile"] = relationship(back_populates="integrity_records")
