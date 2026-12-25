"""Simple user identity helpers (auth-free mode)."""

from __future__ import annotations

import uuid
from typing import Optional

DEFAULT_USER_UUID = uuid.UUID("00000000-0000-0000-0000-000000000001")
_USER_NAMESPACE = uuid.UUID("a4b8c7d6-1e2f-4a5b-8c9d-0e1f2a3b4c5d")


def resolve_user_uuid(
    raw_user_id: Optional[str] = None,
    email: Optional[str] = None,
    username: Optional[str] = None,
) -> uuid.UUID:
    """Resolve a deterministic UUID from simple user info, or return the default local user UUID."""
    if raw_user_id and raw_user_id.strip():
        candidate = raw_user_id.strip()
        try:
            return uuid.UUID(candidate)
        except ValueError:
            return uuid.uuid5(_USER_NAMESPACE, f"id:{candidate}")
    if email and email.strip():
        return uuid.uuid5(_USER_NAMESPACE, f"email:{email.strip().lower()}")
    if username and username.strip():
        return uuid.uuid5(_USER_NAMESPACE, f"username:{username.strip().lower()}")
    return DEFAULT_USER_UUID
