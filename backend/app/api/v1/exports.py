"""Transcript and editing timeline export endpoints (/api/v1/exports)."""

from __future__ import annotations

import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.app.api.deps import AuthContext, get_current_auth, record_audit_log
from backend.app.core.config import Settings, get_settings
from backend.app.core.database import get_db
from backend.app.models.editing import ExportRecord, TextOverlay
from backend.app.models.media import MediaFile
from backend.app.models.transcription import (
    TranscriptionJob,
    TranscriptionResultRecord,
    TranscriptSegmentRecord,
)
from backend.app.schemas.exports import ExportCreateRequest, ExportRecordResponse
from backend.app.services.exporters import (
    EXPORT_SCHEMA_VERSION,
    render_export_bytes,
    write_export_artifact,
)
from backend.app.services.file_registry import resolve_safe_storage_path

router = APIRouter(prefix="/exports", tags=["exports"])


@router.post("", response_model=ExportRecordResponse, status_code=status.HTTP_201_CREATED)
async def create_export(
    payload: ExportCreateRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExportRecordResponse:
    """Generate and persist a versioned export artifact (JSON, SRT, VTT, TXT, CSV, Timeline JSON)."""
    row = (
        await db.execute(
            select(TranscriptionResultRecord, TranscriptionJob, MediaFile)
            .join(TranscriptionJob, TranscriptionResultRecord.job_id == TranscriptionJob.id)
            .join(MediaFile, TranscriptionResultRecord.media_file_id == MediaFile.id)
            .where(
                TranscriptionResultRecord.id == payload.result_id,
                TranscriptionJob.created_by_id == auth.user.id,
                TranscriptionResultRecord.deleted_at.is_(None),
            )
        )
    ).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription result not found.",
        )
    result, job, media_file = row

    segments = (
        await db.execute(
            select(TranscriptSegmentRecord)
            .options(selectinload(TranscriptSegmentRecord.words))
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
            .where(TextOverlay.result_id == result.id, TextOverlay.deleted_at.is_(None))
            .order_by(TextOverlay.track_index.asc(), TextOverlay.start_sec.asc())
        )
    ).scalars().all()

    content, ext = render_export_bytes(
        fmt=payload.format,
        result=result,
        media_file=media_file,
        segments=list(segments),
        overlays=list(overlays),
        options=payload.options_json,
    )
    export_id = uuid.uuid4()
    rel_path, size_bytes, sha256_hex = write_export_artifact(
        result_id=result.id,
        export_id=export_id,
        content=content,
        extension=ext,
        settings=settings,
    )

    export_row = ExportRecord(
        id=export_id,
        result_id=result.id,
        project_id=job.project_id,
        created_by_id=auth.user.id,
        format=payload.format,
        schema_version=EXPORT_SCHEMA_VERSION,
        storage_path=rel_path,
        file_size_bytes=size_bytes,
        sha256_hash=sha256_hex,
        options_json=payload.options_json,
    )
    db.add(export_row)
    await db.flush()
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="export.create",
        resource_type="export_record",
        resource_id=str(export_row.id),
        status_code=201,
        details={"format": payload.format, "sha256": sha256_hex},
    )
    await db.commit()
    await db.refresh(export_row)
    return ExportRecordResponse.model_validate(export_row)


@router.get("/by-result/{result_id}", response_model=List[ExportRecordResponse])
async def list_exports_for_result(
    result_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> List[ExportRecordResponse]:
    """List export artifacts generated for a transcription result."""
    rows = (
        await db.execute(
            select(ExportRecord)
            .join(TranscriptionResultRecord, ExportRecord.result_id == TranscriptionResultRecord.id)
            .join(TranscriptionJob, TranscriptionResultRecord.job_id == TranscriptionJob.id)
            .where(
                ExportRecord.result_id == result_id,
                TranscriptionJob.created_by_id == auth.user.id,
                ExportRecord.deleted_at.is_(None),
            )
            .order_by(ExportRecord.created_at.desc())
        )
    ).scalars().all()
    return [ExportRecordResponse.model_validate(r) for r in rows]


@router.get("/{export_id}/download")
async def download_export(
    export_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Download a previously generated export artifact."""
    export_row = (
        await db.execute(
            select(ExportRecord)
            .join(TranscriptionResultRecord, ExportRecord.result_id == TranscriptionResultRecord.id)
            .join(TranscriptionJob, TranscriptionResultRecord.job_id == TranscriptionJob.id)
            .where(
                ExportRecord.id == export_id,
                TranscriptionJob.created_by_id == auth.user.id,
                ExportRecord.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if export_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Export record not found.",
        )

    resolved = resolve_safe_storage_path(export_row.storage_path, settings.storage_root)
    if not resolved.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Export file missing on disk.",
        )

    media_types = {
        "json": "application/json",
        "timeline_json": "application/json",
        "srt": "application/x-subrip",
        "vtt": "text/vtt",
        "txt": "text/plain",
        "csv": "text/csv",
    }
    return FileResponse(
        path=str(resolved),
        media_type=media_types.get(export_row.format, "application/octet-stream"),
        filename=resolved.name,
    )
