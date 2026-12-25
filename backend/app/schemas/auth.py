"""User response schema."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from backend.app.schemas.common import ORMModel


class UserResponse(ORMModel):
    id: uuid.UUID
    email: str
    username: str
    full_name: Optional[str]
    role: str
    is_active: bool
    last_login_at: Optional[datetime]
    created_at: datetime
