"""FastAPI dependencies for auth (JWT + API key), pagination, and audit logging."""

from __future__ import annotations

import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import jwt
from fastapi import Depends, Header, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import Settings, get_settings
from backend.app.core.database import get_db
from backend.app.core.security import (
    decode_jwt_token,
    decode_weshot_jwt_token,
    extract_unverified_jwt_issuer,
    hash_api_key,
)
from backend.app.models.auth import ApiKey, User
from backend.app.models.system import AuditLog

bearer_scheme = HTTPBearer(auto_error=False)
_WESHOT_SSO_PASSWORD_SENTINEL = "!weshot-sso-no-password"


@dataclass
class AuthContext:
    """Resolved authenticated caller identity."""

    user: User
    api_key: Optional[ApiKey] = None
    auth_method: str = "jwt"


async def _resolve_or_provision_weshot_user(
    db: AsyncSession,
    claims: Dict[str, Any],
) -> User:
    """Resolve an existing user by WESHOT sub UUID or JIT-provision a local record."""
    user_id = uuid.UUID(str(claims["sub"]))
    raw_email = claims.get("email")
    email = str(raw_email).strip().lower() if raw_email is not None else ""
    if not email:
        email = f"weshot-{user_id}@weshot.local"
    email = email[:320]

    raw_name = claims.get("name")
    full_name = (
        str(raw_name).strip()[:128]
        if raw_name is not None and str(raw_name).strip()
        else None
    )

    user_obj = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if user_obj is not None:
        if user_obj.deleted_at is not None or not user_obj.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated user not found or inactive.",
            )
        if full_name is not None and user_obj.full_name != full_name:
            user_obj.full_name = full_name
            await db.commit()
            await db.refresh(user_obj)
        return user_obj

    # Preserve strict sub-UUID isolation even if a standalone account used the same email.
    email_owner = (
        await db.execute(select(User.id).where(User.email == email))
    ).scalar_one_or_none()
    provisioned_email = email
    if email_owner is not None:
        candidate = f"{user_id.hex[:8]}+{email}"
        provisioned_email = (
            candidate if len(candidate) <= 320 else f"weshot-{user_id}@weshot.local"
        )

    local_part = (
        re.sub(r"[^A-Za-z0-9_.-]+", "_", provisioned_email.split("@", 1)[0]).strip("._-")
        or "user"
    )
    username = f"{local_part[:48]}_{user_id.hex[:12]}"

    user_obj = User(
        id=user_id,
        email=provisioned_email,
        username=username,
        password_hash=_WESHOT_SSO_PASSWORD_SENTINEL,
        full_name=full_name,
        role="user",
        is_active=True,
        last_login_at=datetime.now(timezone.utc),
    )
    try:
        db.add(user_obj)
        await db.commit()
        await db.refresh(user_obj)
    except IntegrityError as exc:
        await db.rollback()
        user_obj = (
            await db.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none()
        if user_obj is None or user_obj.deleted_at is not None or not user_obj.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated user could not be provisioned.",
            ) from exc
    return user_obj


async def get_current_auth(
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    bearer: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    token: Optional[str] = Query(default=None),
    api_key: Optional[str] = Query(default=None),
) -> AuthContext:
    """Authenticate caller via Bearer JWT or X-API-Key (with query fallback for SSE)."""
    raw_jwt = bearer.credentials if bearer and bearer.credentials else token
    raw_api_key = x_api_key or api_key

    if raw_api_key:
        key_hash = hash_api_key(raw_api_key, settings=settings)
        stmt = (
            select(ApiKey, User)
            .join(User, ApiKey.user_id == User.id)
            .where(
                ApiKey.key_hash == key_hash,
                ApiKey.revoked_at.is_(None),
                ApiKey.deleted_at.is_(None),
                User.deleted_at.is_(None),
            )
        )
        row = (await db.execute(stmt)).first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or revoked API key.",
            )
        key_obj, user_obj = row
        now = datetime.now(timezone.utc)
        if key_obj.expires_at is not None:
            expires_at = (
                key_obj.expires_at
                if key_obj.expires_at.tzinfo is not None
                else key_obj.expires_at.replace(tzinfo=timezone.utc)
            )
            if expires_at <= now:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="API key has expired.",
                )
        if not user_obj.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is inactive.",
            )
        key_obj.last_used_at = now
        await db.commit()
        request.state.user_id = str(user_obj.id)
        return AuthContext(user=user_obj, api_key=key_obj, auth_method="api_key")

    if raw_jwt:
        unverified_issuer = extract_unverified_jwt_issuer(raw_jwt)
        if unverified_issuer is not None:
            try:
                payload = decode_weshot_jwt_token(raw_jwt, settings=settings)
            except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or expired access token.",
                    headers={"WWW-Authenticate": "Bearer"},
                ) from exc

            user_obj = await _resolve_or_provision_weshot_user(db, payload)
            request.state.user_id = str(user_obj.id)
            return AuthContext(user=user_obj, api_key=None, auth_method="weshot_jwt")

        try:
            payload = decode_jwt_token(raw_jwt, expected_type="access", settings=settings)
            user_id = uuid.UUID(str(payload["sub"]))
        except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired access token.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        user_obj = (
            await db.execute(
                select(User).where(User.id == user_id, User.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if user_obj is None or not user_obj.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated user not found or inactive.",
            )
        request.state.user_id = str(user_obj.id)
        return AuthContext(user=user_obj, api_key=None, auth_method="jwt")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication credentials required (Bearer token or X-API-Key).",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(auth: AuthContext = Depends(get_current_auth)) -> User:
    """Return the authenticated User ORM object."""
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
    """Insert an AuditLog record for a security-relevant or mutating API action."""
    entry = AuditLog(
        user_id=auth.user.id if auth else None,
        api_key_id=auth.api_key.id if auth and auth.api_key else None,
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
