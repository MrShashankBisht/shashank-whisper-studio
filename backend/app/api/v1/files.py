"""Media file upload, SHA-256 registry, integrity verification, and download (/api/v1/files)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import AuthContext, compute_pages, get_current_auth, record_audit_log
from backend.app.core.config import Settings, get_settings
from backend.app.core.database import get_db
from backend.app.models.media import MediaFile, Project
from backend.app.schemas.common import MessageResponse, PaginatedResponse
from backend.app.schemas.files import (
    FileIntegrityRecordResponse,
    MediaFileResponse,
    MediaUploadResponse,
)
from backend.app.services.file_registry import (
    FileRegistry,
    FileRegistryError,
    FileTooLargeError,
    FileValidationError,
    PathTraversalError,
)
from backend.app.services.media_processor import MediaProcessingError, MediaProcessor

router = APIRouter(prefix="/files", tags=["files"])


async def _resolve_target_project(
    db: AsyncSession,
    *,
    owner_id: uuid.UUID,
    project_id: Optional[uuid.UUID],
    settings: Settings,
) -> Project:
    if project_id is not None:
        project = (
            await db.execute(
                select(Project).where(
                    Project.id == project_id,
                    Project.owner_id == owner_id,
                    Project.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if project is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target project not found.",
            )
        return project

    project = (
        await db.execute(
            select(Project)
            .where(Project.owner_id == owner_id, Project.deleted_at.is_(None))
            .order_by(Project.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if project is not None:
        return project

    project = Project(
        owner_id=owner_id,
        name="Default Project",
        description="Auto-created workspace for uploaded media.",
        default_language=settings.default_language,
        default_model=settings.mlx_default_model,
    )
    db.add(project)
    await db.flush()
    return project


@router.post("/upload", response_model=MediaUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_media_file(
    request: Request,
    file: UploadFile = File(...),
    project_id: Optional[uuid.UUID] = Form(default=None),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MediaUploadResponse:
    """Stream-upload a media file, compute SHA-256 without buffering in RAM, and register it."""
    project = await _resolve_target_project(
        db,
        owner_id=auth.user.id,
        project_id=project_id,
        settings=settings,
    )
    registry = FileRegistry(settings=settings)
    try:
        result = await registry.register_upload(
            db,
            upload_file=file,
            project_id=project.id,
            uploaded_by_id=auth.user.id,
        )
    except FileTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except (FileValidationError, PathTraversalError, FileRegistryError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="file.upload",
        resource_type="media_file",
        resource_id=str(result.media_file.id),
        status_code=201,
        details={
            "sha256": result.media_file.sha256_hash,
            "size_bytes": result.media_file.size_bytes,
            "is_duplicate": result.is_duplicate,
        },
    )
    await db.commit()
    await db.refresh(result.media_file)
    await db.refresh(result.integrity_record)

    return MediaUploadResponse(
        media_file=MediaFileResponse.model_validate(result.media_file),
        integrity_record=FileIntegrityRecordResponse.model_validate(result.integrity_record),
        is_duplicate=result.is_duplicate,
        duplicate_of_id=result.duplicate_of_id,
    )


@router.get("", response_model=PaginatedResponse[MediaFileResponse])
async def list_media_files(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    project_id: Optional[uuid.UUID] = Query(default=None),
    media_kind: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    sha256: Optional[str] = Query(default=None, max_length=64),
    search: Optional[str] = Query(default=None, max_length=200),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[MediaFileResponse]:
    """List registered media files owned by the current user with search & filters."""
    filters = [
        MediaFile.uploaded_by_id == auth.user.id,
        MediaFile.deleted_at.is_(None),
    ]
    if project_id:
        filters.append(MediaFile.project_id == project_id)
    if media_kind:
        filters.append(MediaFile.media_kind == media_kind)
    if status_filter:
        filters.append(MediaFile.status == status_filter)
    if sha256:
        filters.append(MediaFile.sha256_hash == sha256.strip().lower())
    if search:
        term = f"%{search.strip()}%"
        filters.append(
            or_(
                MediaFile.original_filename.ilike(term),
                MediaFile.sanitized_filename.ilike(term),
                MediaFile.sha256_hash.ilike(term),
            )
        )

    total = int(
        (await db.execute(select(func.count()).select_from(MediaFile).where(*filters))).scalar_one()
    )
    rows = (
        await db.execute(
            select(MediaFile)
            .where(*filters)
            .order_by(MediaFile.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return PaginatedResponse[MediaFileResponse](
        items=[MediaFileResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=compute_pages(total, page_size),
    )


@router.get("/{file_id}", response_model=MediaFileResponse)
async def get_media_file(
    file_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> MediaFileResponse:
    """Get a single registered media file."""
    row = (
        await db.execute(
            select(MediaFile).where(
                MediaFile.id == file_id,
                MediaFile.uploaded_by_id == auth.user.id,
                MediaFile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found.")
    return MediaFileResponse.model_validate(row)


@router.post("/{file_id}/verify", response_model=FileIntegrityRecordResponse)
async def verify_media_file_integrity(
    file_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileIntegrityRecordResponse:
    """Stream-rehash the file on disk and record a FileIntegrityRecord."""
    row = (
        await db.execute(
            select(MediaFile).where(
                MediaFile.id == file_id,
                MediaFile.uploaded_by_id == auth.user.id,
                MediaFile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found.")

    registry = FileRegistry(settings=settings)
    record = await registry.verify_integrity(db, media_file=row, checked_by_id=auth.user.id)
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="file.verify_integrity",
        resource_type="media_file",
        resource_id=str(row.id),
        status_code=200,
        details={"verification_status": record.verification_status},
    )
    await db.commit()
    await db.refresh(record)
    return FileIntegrityRecordResponse.model_validate(record)


@router.post("/{file_id}/extract-audio", response_model=MediaFileResponse)
async def extract_media_audio(
    file_id: uuid.UUID,
    request: Request,
    overwrite: bool = Query(default=False),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MediaFileResponse:
    """Extract normalized 16 kHz mono WAV for a registered media file without mutating the original."""
    row = (
        await db.execute(
            select(MediaFile).where(
                MediaFile.id == file_id,
                MediaFile.uploaded_by_id == auth.user.id,
                MediaFile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found.")

    registry = FileRegistry(settings=settings)
    try:
        source_path = registry.resolve_media_path(row)
    except PathTraversalError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid stored media path.",
        ) from exc
    processor = MediaProcessor(settings=settings)
    try:
        extracted = processor.extract_audio(
            source_path,
            file_uuid=row.id,
            overwrite=overwrite,
        )
    except MediaProcessingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    row.extracted_audio_path = extracted.relative_path
    row.audio_stream_offset_sec = extracted.audio_stream_offset_sec
    if row.duration_sec is None and extracted.source_probe.duration_sec:
        row.duration_sec = extracted.source_probe.duration_sec
    if row.fps is None and extracted.source_probe.fps:
        row.fps = extracted.source_probe.fps
    if row.sample_rate is None and extracted.source_probe.sample_rate:
        row.sample_rate = extracted.source_probe.sample_rate
    if row.channels is None and extracted.source_probe.channels:
        row.channels = extracted.source_probe.channels

    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="file.extract_audio",
        resource_type="media_file",
        resource_id=str(row.id),
        status_code=200,
        details={
            "extracted_audio_path": extracted.relative_path,
            "sha256": extracted.sha256_hash,
            "audio_stream_offset_sec": extracted.audio_stream_offset_sec,
        },
    )
    await db.commit()
    await db.refresh(row)
    return MediaFileResponse.model_validate(row)


@router.get("/{file_id}/download")
async def download_media_file(
    file_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Download the original registered media file."""
    row = (
        await db.execute(
            select(MediaFile).where(
                MediaFile.id == file_id,
                MediaFile.uploaded_by_id == auth.user.id,
                MediaFile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found.")

    registry = FileRegistry(settings=settings)
    try:
        resolved = registry.resolve_media_path(row)
    except PathTraversalError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid stored media path.",
        ) from exc
    if not resolved.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored media file missing on disk.",
        )
    return FileResponse(
        path=str(resolved),
        media_type=row.mime_type,
        filename=row.sanitized_filename,
    )


@router.delete("/{file_id}", response_model=MessageResponse)
async def delete_media_file(
    file_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Soft-delete a media file metadata record without mutating existing exports."""
    row = (
        await db.execute(
            select(MediaFile).where(
                MediaFile.id == file_id,
                MediaFile.uploaded_by_id == auth.user.id,
                MediaFile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found.")

    row.deleted_at = datetime.now(timezone.utc)
    row.status = "deleted"
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="file.delete",
        resource_type="media_file",
        resource_id=str(row.id),
        status_code=200,
    )
    await db.commit()
    return MessageResponse(message="Media file deleted.", id=str(row.id))
