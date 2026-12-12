"""MediaFile and FileIntegrityRecord Pydantic schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from backend.app.schemas.common import ORMModel


class FileIntegrityRecordResponse(ORMModel):
    id: uuid.UUID
    media_file_id: uuid.UUID
    checked_by_id: Optional[uuid.UUID]
    sha256_expected: str
    sha256_actual: Optional[str]
    size_expected: int
    size_actual: Optional[int]
    verification_status: str
    details: Optional[str]
    checked_at: datetime


class MediaFileResponse(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    uploaded_by_id: uuid.UUID
    duplicate_of_id: Optional[uuid.UUID]
    original_filename: str
    sanitized_filename: str
    storage_path: str
    extracted_audio_path: Optional[str]
    mime_type: str
    file_extension: str
    media_kind: str
    size_bytes: int
    sha256_hash: str
    duration_sec: Optional[float]
    sample_rate: Optional[int]
    channels: Optional[int]
    fps: Optional[float]
    audio_stream_offset_sec: float
    status: str
    metadata_json: Dict[str, Any]
    created_at: datetime
    updated_at: datetime


class MediaUploadResponse(ORMModel):
    media_file: MediaFileResponse
    integrity_record: FileIntegrityRecordResponse
    is_duplicate: bool
    duplicate_of_id: Optional[uuid.UUID] = None
