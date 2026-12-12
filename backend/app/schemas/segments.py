"""Segment editing, text overlays, and timeline revision schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field, model_validator

from backend.app.schemas.common import ORMModel


class SegmentUpdateRequest(BaseModel):
    text: Optional[str] = Field(default=None, min_length=1, max_length=10000)
    start_sec: Optional[float] = Field(default=None, ge=0.0)
    end_sec: Optional[float] = Field(default=None, gt=0.0)
    speaker_id: Optional[uuid.UUID] = None
    summary: str = Field(default="Updated segment", max_length=255)

    @model_validator(mode="after")
    def validate_bounds(self) -> "SegmentUpdateRequest":
        if self.start_sec is not None and self.end_sec is not None:
            if self.end_sec <= self.start_sec:
                raise ValueError("end_sec must be strictly greater than start_sec.")
        return self


class TextOverlayCreateRequest(BaseModel):
    result_id: uuid.UUID
    overlay_type: str = Field(default="sentence", pattern=r"^(sentence|word|karaoke|custom)$")
    text: str = Field(min_length=1, max_length=2000)
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(gt=0.0)
    track_index: int = Field(default=0, ge=0, le=32)
    is_enabled: bool = True
    style_json: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_bounds(self) -> "TextOverlayCreateRequest":
        if self.end_sec <= self.start_sec:
            raise ValueError("end_sec must be strictly greater than start_sec.")
        return self


class TextOverlayUpdateRequest(BaseModel):
    text: Optional[str] = Field(default=None, min_length=1, max_length=2000)
    start_sec: Optional[float] = Field(default=None, ge=0.0)
    end_sec: Optional[float] = Field(default=None, gt=0.0)
    track_index: Optional[int] = Field(default=None, ge=0, le=32)
    is_enabled: Optional[bool] = None
    style_json: Optional[Dict[str, Any]] = None


class TextOverlayResponse(ORMModel):
    id: uuid.UUID
    result_id: uuid.UUID
    project_id: uuid.UUID
    overlay_type: str
    text: str
    start_sec: float
    end_sec: float
    track_index: int
    is_enabled: bool
    style_json: Dict[str, Any]
    created_at: datetime
    updated_at: datetime


class TimelineRevisionResponse(ORMModel):
    id: uuid.UUID
    result_id: uuid.UUID
    project_id: uuid.UUID
    created_by_id: Optional[uuid.UUID]
    parent_revision_id: Optional[uuid.UUID]
    revision_number: int
    summary: str
    snapshot_json: Dict[str, Any]
    created_at: datetime
