"""User profile endpoint (/api/v1/auth/me) for auth-free simple user info."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.app.api.deps import AuthContext, get_current_auth
from backend.app.schemas.auth import UserResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=UserResponse)
async def get_me(auth: AuthContext = Depends(get_current_auth)) -> UserResponse:
    """Return the resolved user profile for the current request."""
    return UserResponse.model_validate(auth.user)
