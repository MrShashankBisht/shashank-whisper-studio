"""FastAPI dependencies for simple user resolution, pagination, and audit logging."""

from __future__ import annotations

import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, Header, Query, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import Settings, get_settings
from backend.app.core.database import get_db
from backend.app.core.security import DEFAULT_USER_UUID, resolve_user_uuid
from backend.app.models.auth import User
from backend.app.models.media import Project
from backend.app.models.system import AuditLog

_NO_AUTH_PASSWORD_SENTINEL = "!no-auth-simple-user"


@dataclass
class AuthContext:
    """Resolved caller user context (no authentication required)."""

    user: User
    api_key: Optional[object] = None
    auth_method: str = "simple_user"


async def _resolve_or_provision_user(
    db: AsyncSession,
    *,
    settings: Settings,
    raw_user_id: Optional[str],
    raw_email: Optional[str],
    raw_username: Optional[str],
) -> User:
    """Resolve an existing user or JIT-provision one from simple user info."""
    user_id = resolve_user_uuid(
        raw_user_id=raw_user_id,
        email=raw_email,
        username=raw_username,
    )

    user_obj = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if user_obj is not None:
        return user_obj

    is_default = user_id == DEFAULT_USER_UUID and not (raw_email or raw_username or raw_user_id)
    email = (
        raw_email.strip().lower()[:320]
        if raw_email and raw_email.strip()
        else ("local@whisper.studio" if is_default else f"user-{user_id.hex[:12]}@whisper.local")
    )

    # Ensure unique email if another user row already uses this email.
    email_owner = (
        await db.execute(select(User.id).where(User.email == email))
    ).scalar_one_or_none()
    if email_owner is not None:
        candidate = f"{user_id.hex[:8]}+{email}"
        email = candidate if len(candidate) <= 320 else f"user-{user_id.hex[:12]}@whisper.local"

    base_name = (
        raw_username.strip()
        if raw_username and raw_username.strip()
        else ("default" if is_default else email.split("@", 1)[0])
    )
    sanitized = re.sub(r"[^A-Za-z0-9_.-]+", "_", base_name).strip("._-") or "user"
    username = "default" if is_default else f"{sanitized[:48]}_{user_id.hex[:12]}"

    # Ensure unique username if default was somehow taken.
    username_owner = (
        await db.execute(select(User.id).where(User.username == username))
    ).scalar_one_or_none()
    if username_owner is not None:
        username = f"{sanitized[:48]}_{user_id.hex[:12]}"

    full_name = (
        raw_username.strip()[:128]
        if raw_username and raw_username.strip()
        else ("Local User" if is_default else None)
    )

    user_obj = User(
        id=user_id,
        email=email,
        username=username,
        password_hash=_NO_AUTH_PASSWORD_SENTINEL,
        full_name=full_name,
        role="user",
        is_active=True,
        last_login_at=datetime.now(timezone.utc),
    )
    try:
        db.add(user_obj)
        await db.flush()
        db.add(
            Project(
                owner_id=user_obj.id,
                name="Default Project",
                description="Default workspace.",
                default_language=settings.default_language,
                default_model=settings.mlx_default_model,
            )
        )
        await db.commit()
        await db.refresh(user_obj)
    except IntegrityError:
        await db.rollback()
        user_obj = (
            await db.execute(select(User).where(User.id == user_id))
        ).scalar_one()
    return user_obj


async def get_current_auth(
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    x_user_id: Optional[str] = Header(default=None, alias="X-User-Id"),
    x_user_email: Optional[str] = Header(default=None, alias="X-User-Email"),
    x_user_name: Optional[str] = Header(default=None, alias="X-User-Name"),
    x_username: Optional[str] = Header(default=None, alias="X-Username"),
    user_id: Optional[str] = Query(default=None),
    user_email: Optional[str] = Query(default=None),
    user_name: Optional[str] = Query(default=None),
) -> AuthContext:
    """Resolve caller from optional simple user headers/query params (no auth required)."""
    resolved_id = x_user_id or user_id
    resolved_email = x_user_email or user_email
    resolved_name = x_user_name or x_username or user_name

    user_obj = await _resolve_or_provision_user(
        db,
        settings=settings,
        raw_user_id=resolved_id,
        raw_email=resolved_email,
        raw_username=resolved_name,
    )
    request.state.user_id = str(user_obj.id)
    return AuthContext(user=user_obj, api_key=None, auth_method="simple_user")


async def get_current_user(auth: AuthContext = Depends(get_current_auth)) -> User:
    """Return the resolved User ORM object."""
    return auth.user


def compute_pages(total: int, page_size: int) -> int:
    """Compute total page count for pagination envelopes."""
    return math.ceil(total / page_size) if total > 0 else 0


async def record_audit_log(
    db: AsyncSession,
    *,
    request: Request,
    auth: Optional[AuthContext],
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    status_code: int = 200,
    details: Optional[dict] = None,
) -> None:
    """Insert an AuditLog record for a mutating API action."""
    entry = AuditLog(
        user_id=auth.user.id if auth else None,
        api_key_id=None,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        request_id=getattr(request.state, "request_id", None),
        status_code=status_code,
        details_json=details or {},
    )
    db.add(entry)
    await db.flush()
