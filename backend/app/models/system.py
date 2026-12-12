"""System observability models: model registry, worker status, events, and audit logs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.database import Base
from backend.app.models.mixins import (
    JSONType,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    utcnow,
)


class ModelRegistry(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Configured MLX Whisper models and observed cache/RTF metadata."""

    __tablename__ = "model_registry"

    model_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    engine: Mapped[str] = mapped_column(String(32), nullable=False, default="mlx-whisper")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_downloaded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    local_cache_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    supported_languages_json: Mapped[list] = mapped_column(JSONType, nullable=False, default=list)
    last_loaded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    avg_rtf: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class WorkerStatus(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Live heartbeat and memory state for native Celery MLX workers."""

    __tablename__ = "worker_status"

    worker_name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    pid: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    pool_type: Mapped[str] = mapped_column(String(32), nullable=False, default="solo")
    concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="offline", index=True)
    current_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("transcription_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    loaded_model_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    device: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    rss_mb: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    cpu_percent: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        index=True,
    )


class SystemEvent(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Structured operational events (worker startup, stale recovery, GPU fallback, errors)."""

    __tablename__ = "system_events"
    __table_args__ = (
        Index("ix_system_events_severity_created", "severity", "created_at"),
    )

    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("transcription_jobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    media_file_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("media_files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)


class AuditLog(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """Security and mutation audit trail for API actions."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_resource", "resource_type", "resource_id"),
        Index("ix_audit_logs_created", "created_at"),
    )

    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    api_key_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("api_keys.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    request_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    details_json: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
