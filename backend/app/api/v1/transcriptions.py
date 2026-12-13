"""Transcription job submission, listing, cancellation, and SSE progress endpoints (/api/v1/transcriptions)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator, Optional

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.app.api.deps import AuthContext, compute_pages, get_current_auth, record_audit_log
from backend.app.core.config import Settings, get_settings
from backend.app.core.database import get_db
from backend.app.models.media import MediaFile
from backend.app.models.transcription import TranscriptionJob
from backend.app.schemas.common import PaginatedResponse
from backend.app.schemas.transcriptions import (
    TranscriptionJobCreateRequest,
    TranscriptionJobDetailResponse,
    TranscriptionJobResponse,
)
from backend.app.services.events import job_channel_name, publish_job_event_async
from backend.app.services.transcription_engine import (
    resolve_language_options,
    resolve_model_id,
)
from backend.app.workers.tasks import transcribe_media_task

router = APIRouter(prefix="/transcriptions", tags=["transcriptions"])


@router.post("", response_model=TranscriptionJobResponse, status_code=status.HTTP_201_CREATED)
async def create_transcription_job(
    payload: TranscriptionJobCreateRequest,
    request: Request,
    idempotency_key_header: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TranscriptionJobResponse:
    """Create a durable PostgreSQL transcription job and enqueue it on the native MLX worker."""
    idem_key = (idempotency_key_header or payload.idempotency_key or "").strip() or None
    if idem_key is not None:
        existing = (
            await db.execute(
                select(TranscriptionJob).where(
                    TranscriptionJob.created_by_id == auth.user.id,
                    TranscriptionJob.idempotency_key == idem_key,
                    TranscriptionJob.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return TranscriptionJobResponse.model_validate(existing)

    media_file = (
        await db.execute(
            select(MediaFile).where(
                MediaFile.id == payload.media_file_id,
                MediaFile.uploaded_by_id == auth.user.id,
                MediaFile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if media_file is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Media file not found.",
        )

    target_project_id = payload.project_id or media_file.project_id
    if target_project_id != media_file.project_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Media file does not belong to the specified project.",
        )

    try:
        resolved_model = resolve_model_id(payload.model_id, settings)
        _, canonical_lang_mode, resolved_prompt = resolve_language_options(
            payload.language_mode,
            payload.initial_prompt,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    now = datetime.now(timezone.utc)
    job = TranscriptionJob(
        project_id=target_project_id,
        media_file_id=media_file.id,
        created_by_id=auth.user.id,
        model_id=resolved_model,
        language_mode=canonical_lang_mode,
        initial_prompt=resolved_prompt,
        word_timestamps_enabled=(
            settings.enable_word_timestamps
            if payload.word_timestamps_enabled is None
            else payload.word_timestamps_enabled
        ),
        vad_enabled=(
            settings.enable_vad
            if payload.vad_enabled is None
            else payload.vad_enabled
        ),
        condition_on_previous_text=(
            settings.condition_on_previous_text
            if payload.condition_on_previous_text is None
            else payload.condition_on_previous_text
        ),
        status="queued",
        stage="queued",
        progress_pct=0.0,
        idempotency_key=idem_key,
        queued_at=now,
    )
    db.add(job)
    await db.flush()

    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="transcription.create",
        resource_type="transcription_job",
        resource_id=str(job.id),
        status_code=201,
        details={"model_id": resolved_model, "language_mode": canonical_lang_mode},
    )
    await db.commit()
    await db.refresh(job)

    async_res = transcribe_media_task.delay(str(job.id))
    job.celery_task_id = async_res.id
    await db.commit()
    await db.refresh(job)

    await publish_job_event_async(
        job_id=job.id,
        status=job.status,
        stage=job.stage,
        progress_pct=job.progress_pct,
        message="Job queued for MLX transcription.",
    )
    return TranscriptionJobResponse.model_validate(job)


@router.get("", response_model=PaginatedResponse[TranscriptionJobResponse])
async def list_transcription_jobs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    project_id: Optional[uuid.UUID] = Query(default=None),
    media_file_id: Optional[uuid.UUID] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[TranscriptionJobResponse]:
    """List transcription jobs owned by the current user."""
    filters = [
        TranscriptionJob.created_by_id == auth.user.id,
        TranscriptionJob.deleted_at.is_(None),
    ]
    if project_id:
        filters.append(TranscriptionJob.project_id == project_id)
    if media_file_id:
        filters.append(TranscriptionJob.media_file_id == media_file_id)
    if status_filter:
        filters.append(TranscriptionJob.status == status_filter)

    total = int(
        (
            await db.execute(
                select(func.count()).select_from(TranscriptionJob).where(*filters)
            )
        ).scalar_one()
    )
    rows = (
        await db.execute(
            select(TranscriptionJob)
            .where(*filters)
            .order_by(TranscriptionJob.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return PaginatedResponse[TranscriptionJobResponse](
        items=[TranscriptionJobResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=compute_pages(total, page_size),
    )


@router.get("/{job_id}", response_model=TranscriptionJobDetailResponse)
async def get_transcription_job(
    job_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> TranscriptionJobDetailResponse:
    """Get transcription job details including result summary if completed."""
    job = (
        await db.execute(
            select(TranscriptionJob)
            .options(selectinload(TranscriptionJob.result))
            .where(
                TranscriptionJob.id == job_id,
                TranscriptionJob.created_by_id == auth.user.id,
                TranscriptionJob.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription job not found.",
        )
    return TranscriptionJobDetailResponse.model_validate(job)


@router.post("/{job_id}/cancel", response_model=TranscriptionJobResponse)
async def cancel_transcription_job(
    job_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> TranscriptionJobResponse:
    """Cancel a queued or active transcription job cleanly."""
    job = (
        await db.execute(
            select(TranscriptionJob).where(
                TranscriptionJob.id == job_id,
                TranscriptionJob.created_by_id == auth.user.id,
                TranscriptionJob.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription job not found.",
        )

    if job.status in {"completed", "failed", "cancelled"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel job already in terminal state '{job.status}'.",
        )

    job.status = "cancelled"
    job.stage = "cancelled"
    job.completed_at = datetime.now(timezone.utc)
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="transcription.cancel",
        resource_type="transcription_job",
        resource_id=str(job.id),
        status_code=200,
    )
    await db.commit()
    await db.refresh(job)

    await publish_job_event_async(
        job_id=job.id,
        status="cancelled",
        stage="cancelled",
        progress_pct=job.progress_pct,
        message="Job cancelled by user.",
    )
    return TranscriptionJobResponse.model_validate(job)


@router.post("/{job_id}/retry", response_model=TranscriptionJobResponse)
async def retry_transcription_job(
    job_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> TranscriptionJobResponse:
    """Re-queue a failed or cancelled transcription job onto the MLX worker."""
    job = (
        await db.execute(
            select(TranscriptionJob).where(
                TranscriptionJob.id == job_id,
                TranscriptionJob.created_by_id == auth.user.id,
                TranscriptionJob.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription job not found.",
        )

    if job.status not in {"failed", "cancelled"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only failed or cancelled jobs can be retried (current status: '{job.status}').",
        )

    now = datetime.now(timezone.utc)
    job.status = "queued"
    job.stage = "queued"
    job.progress_pct = 0.0
    job.error_message = None
    job.started_at = None
    job.completed_at = None
    job.last_heartbeat_at = None
    job.queue_wait_sec = None
    job.queued_at = now

    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="transcription.retry",
        resource_type="transcription_job",
        resource_id=str(job.id),
        status_code=200,
    )
    await db.commit()
    await db.refresh(job)

    async_res = transcribe_media_task.delay(str(job.id))
    job.celery_task_id = async_res.id
    await db.commit()
    await db.refresh(job)

    await publish_job_event_async(
        job_id=job.id,
        status=job.status,
        stage=job.stage,
        progress_pct=job.progress_pct,
        message="Job re-queued for MLX transcription.",
    )
    return TranscriptionJobResponse.model_validate(job)


@router.get("/{job_id}/events")
async def stream_transcription_events(
    job_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Stream Server-Sent Events (SSE) for job lifecycle progress via Redis Pub/Sub."""
    job = (
        await db.execute(
            select(TranscriptionJob).where(
                TranscriptionJob.id == job_id,
                TranscriptionJob.created_by_id == auth.user.id,
                TranscriptionJob.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription job not found.",
        )

    initial_snapshot = {
        "job_id": str(job.id),
        "status": job.status,
        "stage": job.stage,
        "progress_pct": job.progress_pct,
        "error_message": job.error_message,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    terminal_states = {"completed", "failed", "cancelled"}

    async def event_generator() -> AsyncGenerator[str, None]:
        yield f"event: status\ndata: {json.dumps(initial_snapshot)}\n\n"
        if initial_snapshot["status"] in terminal_states:
            return

        redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
        pubsub = redis_client.pubsub()
        channel = job_channel_name(job_id)
        try:
            await pubsub.subscribe(channel)
            while True:
                msg = await pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=15.0
                )
                if msg is None:
                    yield ": keepalive\n\n"
                    await asyncio.sleep(0.1)
                    continue
                data_str = msg.get("data")
                if not data_str:
                    continue
                yield f"event: status\ndata: {data_str}\n\n"
                try:
                    parsed = json.loads(data_str)
                    if parsed.get("status") in terminal_states:
                        break
                except json.JSONDecodeError:
                    pass
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()
            await redis_client.aclose()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
