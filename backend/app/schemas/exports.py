"""Export creation and listing schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field

from backend.app.schemas.common import ORMModel

ExportFormat = Literal["json", "srt", "vtt", "txt", "csv", "timeline_json"]


class ExportCreateRequest(BaseModel):
    result_id: uuid.UUID
    format: ExportFormat
    options_json: Dict[str, Any] = Field(default_factory=dict)


class ExportRecordResponse(ORMModel):
    id: uuid.UUID
    result_id: uuid.UUID
    project_id: uuid.UUID
    created_by_id: Optional[uuid.UUID]
    format: str
    schema_version: str
    storage_path: str
    file_size_bytes: int
    sha256_hash: str
    options_json: Dict[str, Any]
    created_at: datetime
