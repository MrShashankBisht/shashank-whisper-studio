"""Authentication and API key management endpoints (/api/v1/auth)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import List

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import AuthContext, get_current_auth, record_audit_log
from backend.app.core.config import Settings, get_settings
from backend.app.core.database import get_db
from backend.app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_jwt_token,
    generate_api_key,
    hash_password,
    verify_password,
)
from backend.app.models.auth import ApiKey, User
from backend.app.models.media import Project
from backend.app.schemas.auth import (
    ApiKeyCreateRequest,
    ApiKeyCreatedResponse,
    ApiKeyResponse,
    RefreshTokenRequest,
    TokenPairResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from backend.app.schemas.common import MessageResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenPairResponse, status_code=status.HTTP_201_CREATED)
async def register_user(
    payload: UserRegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPairResponse:
    """Register a new user account, create a default project, and return JWT tokens."""
    existing = (
        await db.execute(
            select(User).where(
                or_(User.email == payload.email.lower(), User.username == payload.username)
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that email or username already exists.",
        )

    user = User(
        email=payload.email.lower(),
        username=payload.username,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        role="user",
        is_active=True,
        last_login_at=datetime.now(timezone.utc),
    )
    db.add(user)
    await db.flush()

    default_project = Project(
        owner_id=user.id,
        name="Default Project",
        description="Initial workspace created on registration.",
        default_language=settings.default_language,
        default_model=settings.mlx_default_model,
    )
    db.add(default_project)

    await record_audit_log(
        db,
        request=request,
        auth=None,
        action="user.register",
        resource_type="user",
        resource_id=str(user.id),
        status_code=201,
        details={"username": user.username},
    )
    await db.commit()
    await db.refresh(user)

    return TokenPairResponse(
        access_token=create_access_token(user.id, user.role, settings=settings),
        refresh_token=create_refresh_token(user.id, settings=settings),
        expires_in_sec=settings.jwt_access_token_expire_minutes * 60,
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=TokenPairResponse)
async def login_user(
    payload: UserLoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPairResponse:
    """Authenticate with username or email and return access + refresh JWTs."""
    identifier = payload.username_or_email.strip()
    user = (
        await db.execute(
            select(User).where(
                or_(User.username == identifier, User.email == identifier.lower()),
                User.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username/email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    await record_audit_log(
        db,
        request=request,
        auth=None,
        action="user.login",
        resource_type="user",
        resource_id=str(user.id),
        status_code=200,
    )
    await db.commit()
    await db.refresh(user)

    return TokenPairResponse(
        access_token=create_access_token(user.id, user.role, settings=settings),
        refresh_token=create_refresh_token(user.id, settings=settings),
        expires_in_sec=settings.jwt_access_token_expire_minutes * 60,
        user=UserResponse.model_validate(user),
    )


@router.post("/refresh", response_model=TokenPairResponse)
async def refresh_token(
    payload: RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPairResponse:
    """Exchange a valid refresh token for a fresh access and refresh token pair."""
    try:
        claims = decode_jwt_token(
            payload.refresh_token, expected_type="refresh", settings=settings
        )
        user_id = uuid.UUID(str(claims["sub"]))
    except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        ) from exc

    user = (
        await db.execute(
            select(User).where(User.id == user_id, User.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
        )

    return TokenPairResponse(
        access_token=create_access_token(user.id, user.role, settings=settings),
        refresh_token=create_refresh_token(user.id, settings=settings),
        expires_in_sec=settings.jwt_access_token_expire_minutes * 60,
        user=UserResponse.model_validate(user),
    )


@router.get("/me", response_model=UserResponse)
async def get_me(auth: AuthContext = Depends(get_current_auth)) -> UserResponse:
    """Return the currently authenticated user profile."""
    return UserResponse.model_validate(auth.user)


@router.post("/api-keys", response_model=ApiKeyCreatedResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    payload: ApiKeyCreateRequest,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiKeyCreatedResponse:
    """Create a new HMAC-hashed API key for mobile or external integrations."""
    raw_key, key_prefix, key_hash = generate_api_key(settings=settings)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else None
    )
    key_row = ApiKey(
        user_id=auth.user.id,
        name=payload.name,
        key_prefix=key_prefix,
        key_hash=key_hash,
        scopes=payload.scopes,
        expires_at=expires_at,
    )
    db.add(key_row)
    await db.flush()
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="api_key.create",
        resource_type="api_key",
        resource_id=str(key_row.id),
        status_code=201,
        details={"name": key_row.name, "prefix": key_prefix},
    )
    await db.commit()
    await db.refresh(key_row)

    return ApiKeyCreatedResponse(
        id=key_row.id,
        name=key_row.name,
        key_prefix=key_row.key_prefix,
        scopes=key_row.scopes,
        last_used_at=key_row.last_used_at,
        expires_at=key_row.expires_at,
        revoked_at=key_row.revoked_at,
        created_at=key_row.created_at,
        raw_key=raw_key,
    )


@router.get("/api-keys", response_model=List[ApiKeyResponse])
async def list_api_keys(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> List[ApiKeyResponse]:
    """List API keys belonging to the authenticated user (never returning secrets)."""
    rows = (
        await db.execute(
            select(ApiKey)
            .where(ApiKey.user_id == auth.user.id, ApiKey.deleted_at.is_(None))
            .order_by(ApiKey.created_at.desc())
        )
    ).scalars().all()
    return [ApiKeyResponse.model_validate(row) for row in rows]


@router.delete("/api-keys/{key_id}", response_model=MessageResponse)
async def revoke_api_key(
    key_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Revoke an API key owned by the authenticated user."""
    key_row = (
        await db.execute(
            select(ApiKey).where(
                ApiKey.id == key_id,
                ApiKey.user_id == auth.user.id,
                ApiKey.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if key_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found.")

    now = datetime.now(timezone.utc)
    key_row.revoked_at = now
    key_row.deleted_at = now
    await record_audit_log(
        db,
        request=request,
        auth=auth,
        action="api_key.revoke",
        resource_type="api_key",
        resource_id=str(key_row.id),
        status_code=200,
    )
    await db.commit()
    return MessageResponse(message="API key revoked.", id=str(key_row.id))
