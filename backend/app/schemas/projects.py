"""Project Pydantic schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field

from backend.app.schemas.common import ORMModel


class ProjectCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    default_language: str = Field(default="auto", max_length=32)
    default_model: str = Field(
        default="mlx-community/whisper-large-v3-turbo",
        max_length=128,
    )
    settings_json: Dict[str, Any] = Field(default_factory=dict)


class ProjectUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    default_language: Optional[str] = Field(default=None, max_length=32)
    default_model: Optional[str] = Field(default=None, max_length=128)
    settings_json: Optional[Dict[str, Any]] = None


class ProjectResponse(ORMModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    description: Optional[str]
    default_language: str
    default_model: str
    settings_json: Dict[str, Any]
    created_at: datetime
    updated_at: datetime
