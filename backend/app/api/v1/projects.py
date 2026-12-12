"""Project CRUD endpoints (/api/v1/projects)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import AuthContext, compute_pages, get_current_auth, record_audit_log
from backend.app.core.database import get_db
from backend.app.models.media import Project
from backend.app.schemas.common import MessageResponse, PaginatedResponse
from backend.app.schemas.projects import (
    ProjectCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreateRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> ProjectResponse:
    """Create a new project workspace."""
    project = Project(
        owner_id=auth.user.id,
        name=payload.name.strip(),
        description=payload.description,
        default_language=payload.default_language,
        default_model=payload.default_model,
        settings_json=payload.settings_json,
    )
    db.add(project)
    await db.flush()
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="project.create",
        resource_type="project",
        resource_id=str(project.id),
        status_code=201,
    )
    await db.commit()
    await db.refresh(project)
    return ProjectResponse.model_validate(project)


@router.get("", response_model=PaginatedResponse[ProjectResponse])
async def list_projects(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: Optional[str] = Query(default=None, max_length=200),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[ProjectResponse]:
    """List projects owned by the authenticated user."""
    base_filter = [Project.owner_id == auth.user.id, Project.deleted_at.is_(None)]
    if search:
        base_filter.append(Project.name.ilike(f"%{search.strip()}%"))

    total = int(
        (await db.execute(select(func.count()).select_from(Project).where(*base_filter))).scalar_one()
    )
    rows = (
        await db.execute(
            select(Project)
            .where(*base_filter)
            .order_by(Project.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return PaginatedResponse[ProjectResponse](
        items=[ProjectResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=compute_pages(total, page_size),
    )


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> ProjectResponse:
    """Get a single project by UUID."""
    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.owner_id == auth.user.id,
                Project.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return ProjectResponse.model_validate(project)


@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdateRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> ProjectResponse:
    """Update project configuration."""
    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.owner_id == auth.user.id,
                Project.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    update_data = payload.model_dump(exclude_unset=True)
    for field_name, value in update_data.items():
        setattr(project, field_name, value)

    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="project.update",
        resource_type="project",
        resource_id=str(project.id),
        status_code=200,
    )
    await db.commit()
    await db.refresh(project)
    return ProjectResponse.model_validate(project)


@router.delete("/{project_id}", response_model=MessageResponse)
async def delete_project(
    project_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Soft-delete a project."""
    project = (
        await db.execute(
            select(Project).where(
                Project.id == project_id,
                Project.owner_id == auth.user.id,
                Project.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    project.deleted_at = datetime.now(timezone.utc)
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="project.delete",
        resource_type="project",
        resource_id=str(project.id),
        status_code=200,
    )
    await db.commit()
    return MessageResponse(message="Project deleted.", id=str(project.id))
