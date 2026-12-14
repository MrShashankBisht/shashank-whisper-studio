"""Authentication and cryptographic helpers: bcrypt passwords, JWTs, and HMAC API keys."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import bcrypt
import jwt

from backend.app.core.config import Settings, get_settings


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            password_hash.encode("utf-8"),
        )
    except ValueError:
        return False


def create_jwt_token(
    *,
    subject: str,
    token_type: str,
    expires_delta: timedelta,
    extra_claims: Optional[Dict[str, Any]] = None,
    settings: Optional[Settings] = None,
) -> str:
    """Create a signed JWT access or refresh token."""
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def create_access_token(
    user_id: uuid.UUID,
    role: str,
    settings: Optional[Settings] = None,
) -> str:
    """Create a short-lived JWT access token."""
    cfg = settings or get_settings()
    return create_jwt_token(
        subject=str(user_id),
        token_type="access",
        expires_delta=timedelta(minutes=cfg.jwt_access_token_expire_minutes),
        extra_claims={"role": role},
        settings=cfg,
    )


def create_refresh_token(
    user_id: uuid.UUID,
    settings: Optional[Settings] = None,
) -> str:
    """Create a longer-lived JWT refresh token."""
    cfg = settings or get_settings()
    return create_jwt_token(
        subject=str(user_id),
        token_type="refresh",
        expires_delta=timedelta(days=cfg.jwt_refresh_token_expire_days),
        settings=cfg,
    )


def decode_jwt_token(
    token: str,
    *,
    expected_type: str = "access",
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Decode and validate a JWT token, raising jwt.InvalidTokenError on failure."""
    cfg = settings or get_settings()
    payload = jwt.decode(
        token,
        cfg.jwt_secret_key,
        algorithms=[cfg.jwt_algorithm],
    )
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"Unexpected token type: {payload.get('type')}")
    return payload


def derive_weshot_hmac_key(secret: str) -> bytes:
    """Derive the HS256 signing key matching WESHOT JwtTokenProvider.kt."""
    raw = secret.encode("utf-8")
    if len(raw) >= 32:
        return raw
    return hashlib.sha256(raw).digest()


def is_weshot_jwt_configured(settings: Optional[Settings] = None) -> bool:
    """Return True when both WESHOT JWT secret and issuer are configured."""
    cfg = settings or get_settings()
    return bool(cfg.weshot_jwt_secret and cfg.weshot_jwt_issuer.strip())


def extract_unverified_jwt_issuer(token: str) -> Optional[str]:
    """Return the unverified 'iss' claim if present on a structurally valid JWT."""
    try:
        unverified = jwt.decode(
            token,
            options={
                "verify_signature": False,
                "verify_exp": False,
                "verify_nbf": False,
                "verify_iat": False,
                "verify_aud": False,
                "verify_iss": False,
            },
        )
    except jwt.InvalidTokenError:
        return None
    if not isinstance(unverified, dict):
        return None
    iss = unverified.get("iss")
    if iss is None:
        return None
    return str(iss).strip()


def decode_weshot_jwt_token(
    token: str,
    *,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Decode and verify a WESHOT-issued HS256 JWT token."""
    cfg = settings or get_settings()
    if not is_weshot_jwt_configured(cfg):
        raise jwt.InvalidTokenError("WESHOT JWT verification is not configured.")

    key_bytes = derive_weshot_hmac_key(cfg.weshot_jwt_secret)
    payload = jwt.decode(
        token,
        key_bytes,
        algorithms=["HS256"],
        issuer=cfg.weshot_jwt_issuer.strip(),
        options={"require": ["exp", "iat", "sub", "iss"]},
    )
    uuid.UUID(str(payload["sub"]))
    return payload


def generate_api_key(settings: Optional[Settings] = None) -> Tuple[str, str, str]:
    """Generate a raw API key, its display prefix, and its HMAC-SHA256 hash.

    Returns (raw_key, key_prefix, key_hash). The raw key is shown only once.
    """
    cfg = settings or get_settings()
    random_part = secrets.token_urlsafe(32)
    raw_key = f"{cfg.api_key_prefix}{random_part}"
    key_prefix = raw_key[: min(len(raw_key), len(cfg.api_key_prefix) + 8)]
    key_hash = hash_api_key(raw_key, settings=cfg)
    return raw_key, key_prefix, key_hash


def hash_api_key(raw_key: str, settings: Optional[Settings] = None) -> str:
    """Compute a constant-format HMAC-SHA256 digest for an API key."""
    cfg = settings or get_settings()
    return hmac.new(
        cfg.api_key_hash_secret.encode("utf-8"),
        raw_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
