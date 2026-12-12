"""Transcript segments, non-destructive editing, overlays, and revisions (/api/v1/segments)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.app.api.deps import AuthContext, compute_pages, get_current_auth, record_audit_log
from backend.app.core.database import get_db
from backend.app.models.editing import TextOverlay, TimelineRevision
from backend.app.models.media import Project
from backend.app.models.transcription import (
    TranscriptionResultRecord,
    TranscriptSegmentRecord,
)
from backend.app.schemas.common import MessageResponse, PaginatedResponse
from backend.app.schemas.segments import (
    SegmentUpdateRequest,
    TextOverlayCreateRequest,
    TextOverlayResponse,
    TextOverlayUpdateRequest,
    TimelineRevisionResponse,
)
from backend.app.schemas.transcriptions import TranscriptSegmentResponse

router = APIRouter(prefix="/segments", tags=["segments"])


async def _verify_result_ownership(
    db: AsyncSession,
    *,
    result_id: uuid.UUID,
    user_id: uuid.UUID,
) -> TranscriptionResultRecord:
    stmt = (
        select(TranscriptionResultRecord)
        .join(TranscriptionResultRecord.job)
        .where(
            TranscriptionResultRecord.id == result_id,
            TranscriptionResultRecord.deleted_at.is_(None),
            TranscriptionResultRecord.job.has(created_by_id=user_id),
        )
    )
    res = (await db.execute(stmt)).scalar_one_or_none()
    if res is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription result not found.",
        )
    return res


async def _create_timeline_revision(
    db: AsyncSession,
    *,
    result: TranscriptionResultRecord,
    user_id: uuid.UUID,
    summary: str,
) -> TimelineRevision:
    latest_rev = (
        await db.execute(
            select(TimelineRevision)
            .where(TimelineRevision.result_id == result.id)
            .order_by(TimelineRevision.revision_number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    next_num = (latest_rev.revision_number + 1) if latest_rev else 1

    segs = (
        await db.execute(
            select(TranscriptSegmentRecord)
            .where(
                TranscriptSegmentRecord.result_id == result.id,
                TranscriptSegmentRecord.deleted_at.is_(None),
            )
            .order_by(TranscriptSegmentRecord.segment_index.asc())
        )
    ).scalars().all()

    overlays = (
        await db.execute(
            select(TextOverlay)
            .where(
                TextOverlay.result_id == result.id,
                TextOverlay.deleted_at.is_(None),
            )
            .order_by(TextOverlay.start_sec.asc())
        )
    ).scalars().all()

    job_proj_id = (
        await db.execute(
            select(Project.id)
            .join(Project.transcription_jobs)
            .where(Project.transcription_jobs.any(id=result.job_id))
            .limit(1)
        )
    ).scalar_one()

    rev = TimelineRevision(
        result_id=result.id,
        project_id=job_proj_id,
        created_by_id=user_id,
        parent_revision_id=latest_rev.id if latest_rev else None,
        revision_number=next_num,
        summary=summary,
        snapshot_json={
            "segments": [
                {
                    "id": str(s.id),
                    "segment_index": s.segment_index,
                    "start_sec": s.start_sec,
                    "end_sec": s.end_sec,
                    "text": s.text,
                    "is_edited": s.is_edited,
                }
                for s in segs
            ],
            "overlays": [
                {
                    "id": str(o.id),
                    "overlay_type": o.overlay_type,
                    "text": o.text,
                    "start_sec": o.start_sec,
                    "end_sec": o.end_sec,
                    "track_index": o.track_index,
                    "is_enabled": o.is_enabled,
                }
                for o in overlays
            ],
        },
    )
    db.add(rev)
    await db.flush()
    return rev


@router.get("/by-result/{result_id}", response_model=PaginatedResponse[TranscriptSegmentResponse])
async def list_segments_for_result(
    result_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[TranscriptSegmentResponse]:
    """List ordered transcript segments and nested words for a transcription result."""
    await _verify_result_ownership(db, result_id=result_id, user_id=auth.user.id)

    filters = [
        TranscriptSegmentRecord.result_id == result_id,
        TranscriptSegmentRecord.deleted_at.is_(None),
    ]
    total = int(
        (
            await db.execute(
                select(func.count()).select_from(TranscriptSegmentRecord).where(*filters)
            )
        ).scalar_one()
    )
    rows = (
        await db.execute(
            select(TranscriptSegmentRecord)
            .options(selectinload(TranscriptSegmentRecord.words))
            .where(*filters)
            .order_by(TranscriptSegmentRecord.segment_index.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return PaginatedResponse[TranscriptSegmentResponse](
        items=[TranscriptSegmentResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=compute_pages(total, page_size),
    )


@router.patch("/{segment_id}", response_model=TranscriptSegmentResponse)
async def update_segment(
    segment_id: uuid.UUID,
    payload: SegmentUpdateRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> TranscriptSegmentResponse:
    """Non-destructively update a transcript segment and record a TimelineRevision."""
    seg = (
        await db.execute(
            select(TranscriptSegmentRecord)
            .options(selectinload(TranscriptSegmentRecord.words))
            .where(
                TranscriptSegmentRecord.id == segment_id,
                TranscriptSegmentRecord.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if seg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Segment not found.")

    result = await _verify_result_ownership(db, result_id=seg.result_id, user_id=auth.user.id)

    new_start = payload.start_sec if payload.start_sec is not None else seg.start_sec
    new_end = payload.end_sec if payload.end_sec is not None else seg.end_sec
    if new_end <= new_start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Segment end_sec must be strictly greater than start_sec.",
        )

    if payload.text is not None:
        seg.text = payload.text.strip()
        seg.is_edited = seg.text != seg.original_text
    if payload.start_sec is not None:
        seg.start_sec = new_start
        seg.is_edited = True
    if payload.end_sec is not None:
        seg.end_sec = new_end
        seg.is_edited = True
    if payload.speaker_id is not None:
        seg.speaker_id = payload.speaker_id

    await db.flush()
    await _create_timeline_revision(
        db,
        result=result,
        user_id=auth.user.id,
        summary=payload.summary,
    )
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="segment.update",
        resource_type="transcript_segment",
        resource_id=str(seg.id),
        status_code=200,
    )
    await db.commit()
    await db.refresh(seg)
    return TranscriptSegmentResponse.model_validate(seg)


@router.post("/overlays", response_model=TextOverlayResponse, status_code=status.HTTP_201_CREATED)
async def create_overlay(
    payload: TextOverlayCreateRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> TextOverlayResponse:
    """Create a text overlay track item for timeline editing."""
    result = await _verify_result_ownership(db, result_id=payload.result_id, user_id=auth.user.id)
    job_proj_id = (
        await db.execute(
            select(Project.id)
            .join(Project.transcription_jobs)
            .where(Project.transcription_jobs.any(id=result.job_id))
            .limit(1)
        )
    ).scalar_one()

    overlay = TextOverlay(
        result_id=result.id,
        project_id=job_proj_id,
        overlay_type=payload.overlay_type,
        text=payload.text,
        start_sec=payload.start_sec,
        end_sec=payload.end_sec,
        track_index=payload.track_index,
        is_enabled=payload.is_enabled,
        style_json=payload.style_json,
    )
    db.add(overlay)
    await db.flush()
    await _create_timeline_revision(
        db,
        result=result,
        user_id=auth.user.id,
        summary=f"Added {payload.overlay_type} overlay",
    )
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="overlay.create",
        resource_type="text_overlay",
        resource_id=str(overlay.id),
        status_code=201,
    )
    await db.commit()
    await db.refresh(overlay)
    return TextOverlayResponse.model_validate(overlay)


@router.get("/overlays/by-result/{result_id}", response_model=List[TextOverlayResponse])
async def list_overlays(
    result_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> List[TextOverlayResponse]:
    """List active text overlays for a transcription result."""
    await _verify_result_ownership(db, result_id=result_id, user_id=auth.user.id)
    rows = (
        await db.execute(
            select(TextOverlay)
            .where(TextOverlay.result_id == result_id, TextOverlay.deleted_at.is_(None))
            .order_by(TextOverlay.track_index.asc(), TextOverlay.start_sec.asc())
        )
    ).scalars().all()
    return [TextOverlayResponse.model_validate(r) for r in rows]


@router.patch("/overlays/{overlay_id}", response_model=TextOverlayResponse)
async def update_overlay(
    overlay_id: uuid.UUID,
    payload: TextOverlayUpdateRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> TextOverlayResponse:
    """Update a text overlay."""
    overlay = (
        await db.execute(
            select(TextOverlay).where(
                TextOverlay.id == overlay_id,
                TextOverlay.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if overlay is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Overlay not found.")

    result = await _verify_result_ownership(db, result_id=overlay.result_id, user_id=auth.user.id)
    new_start = payload.start_sec if payload.start_sec is not None else overlay.start_sec
    new_end = payload.end_sec if payload.end_sec is not None else overlay.end_sec
    if new_end <= new_start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Overlay end_sec must be strictly greater than start_sec.",
        )
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(overlay, k, v)
    await db.flush()
    await _create_timeline_revision(
        db,
        result=result,
        user_id=auth.user.id,
        summary="Updated text overlay",
    )
    await db.commit()
    await db.refresh(overlay)
    return TextOverlayResponse.model_validate(overlay)


@router.delete("/overlays/{overlay_id}", response_model=MessageResponse)
async def delete_overlay(
    overlay_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Soft-delete a text overlay."""
    overlay = (
        await db.execute(
            select(TextOverlay).where(
                TextOverlay.id == overlay_id,
                TextOverlay.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if overlay is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Overlay not found.")

    result = await _verify_result_ownership(db, result_id=overlay.result_id, user_id=auth.user.id)
    overlay.deleted_at = datetime.now(timezone.utc)
    await _create_timeline_revision(
        db,
        result=result,
        user_id=auth.user.id,
        summary="Removed text overlay",
    )
    await db.commit()
    return MessageResponse(message="Overlay deleted.", id=str(overlay.id))


@router.get("/revisions/by-result/{result_id}", response_model=List[TimelineRevisionResponse])
async def list_revisions(
    result_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> List[TimelineRevisionResponse]:
    """List non-destructive timeline revisions for a result."""
    await _verify_result_ownership(db, result_id=result_id, user_id=auth.user.id)
    rows = (
        await db.execute(
            select(TimelineRevision)
            .where(TimelineRevision.result_id == result_id, TimelineRevision.deleted_at.is_(None))
            .order_by(TimelineRevision.revision_number.desc())
        )
    ).scalars().all()
    return [TimelineRevisionResponse.model_validate(r) for r in rows]
