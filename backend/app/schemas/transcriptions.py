"""Transcription job, result, segment, and word Pydantic schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from backend.app.schemas.common import ORMModel


class TranscriptionJobCreateRequest(BaseModel):
    media_file_id: uuid.UUID
    project_id: Optional[uuid.UUID] = None
    model_id: Optional[str] = Field(default=None, max_length=128)
    language_mode: str = Field(default="auto", max_length=32)
    initial_prompt: Optional[str] = Field(default=None, max_length=2000)
    word_timestamps_enabled: Optional[bool] = None
    vad_enabled: Optional[bool] = None
    condition_on_previous_text: Optional[bool] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class TranscriptWordResponse(ORMModel):
    id: uuid.UUID
    segment_id: uuid.UUID
    word_index: int
    word: str
    start_sec: float
    end_sec: float
    probability: Optional[float]
    is_edited: bool


class TranscriptSegmentResponse(ORMModel):
    id: uuid.UUID
    result_id: uuid.UUID
    speaker_id: Optional[uuid.UUID]
    segment_index: int
    start_sec: float
    end_sec: float
    text: str
    original_text: str
    avg_logprob: Optional[float]
    no_speech_prob: Optional[float]
    compression_ratio: Optional[float]
    is_edited: bool
    words: List[TranscriptWordResponse] = Field(default_factory=list)


class TranscriptionResultSummaryResponse(ORMModel):
    id: uuid.UUID
    job_id: uuid.UUID
    media_file_id: uuid.UUID
    detected_language: Optional[str]
    full_text: str
    word_timestamps_enabled: bool
    timing_granularity: str
    vad_segments_json: List[Dict[str, Any]]
    metrics_json: Dict[str, Any]
    created_at: datetime


class TranscriptionJobResponse(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID
    media_file_id: uuid.UUID
    created_by_id: uuid.UUID
    model_id: str
    language_mode: str
    initial_prompt: Optional[str]
    word_timestamps_enabled: bool
    vad_enabled: bool
    condition_on_previous_text: bool
    status: str
    stage: str
    progress_pct: float
    celery_task_id: Optional[str]
    idempotency_key: Optional[str]
    worker_name: Optional[str]
    attempt_count: int
    error_message: Optional[str]
    queued_at: Optional[datetime]
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    last_heartbeat_at: Optional[datetime]
    queue_wait_sec: Optional[float]
    processing_duration_sec: Optional[float]
    rtf: Optional[float]
    peak_rss_mb: Optional[float]
    mlx_peak_memory_mb: Optional[float]
    created_at: datetime
    updated_at: datetime


class TranscriptionJobDetailResponse(TranscriptionJobResponse):
    result: Optional[TranscriptionResultSummaryResponse] = None
