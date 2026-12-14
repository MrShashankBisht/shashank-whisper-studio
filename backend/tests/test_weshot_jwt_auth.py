"""Tests for WESHOT shared HS256 JWT authentication and JIT user provisioning."""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import Settings, get_settings
from backend.app.core.database import Base, get_db
from backend.app.core.security import derive_weshot_hmac_key
from backend.app.main import app
from backend.app.models.auth import User
from backend.app.models.media import MediaFile
from backend.app.models.transcription import TranscriptionJob
from backend.app.services.timestamp_alignment import persist_transcription_result
from backend.app.services.transcription_engine import (
    TranscriptSegment,
    TranscriptionMetrics,
    TranscriptionResult,
    VADSegment,
    WordTimestamp,
)


class _AsyncSessionAdapter:
    """Minimal AsyncSession-compatible adapter over a sync SQLAlchemy Session."""

    def __init__(self, sync_session: Session) -> None:
        self._sync = sync_session

    def add(self, instance) -> None:
        self._sync.add(instance)

    def add_all(self, instances) -> None:
        self._sync.add_all(instances)

    async def execute(self, statement, *args, **kwargs):
        return self._sync.execute(statement, *args, **kwargs)

    async def flush(self, objects=None) -> None:
        self._sync.flush(objects=objects)

    async def commit(self) -> None:
        self._sync.commit()

    async def rollback(self) -> None:
        self._sync.rollback()

    async def refresh(self, instance, attribute_names=None) -> None:
        self._sync.refresh(instance, attribute_names=attribute_names)

    async def get(self, entity, ident, **kwargs):
        return self._sync.get(entity, ident, **kwargs)

    async def close(self) -> None:
        self._sync.close()


def _minimal_wav_bytes(duration_sec: float = 1.5) -> bytes:
    """Return a valid 16 kHz mono PCM WAV payload."""
    sample_rate = 16000
    num_samples = int(sample_rate * duration_sec)
    data_size = num_samples * 2
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        data_size,
    )
    return header + (b"\x00\x00" * num_samples)


def _mint_weshot_jwt(
    *,
    secret: str,
    issuer: str,
    sub: str,
    email: str = "creator@weshot.app",
    name: str = "WESHOT Creator",
    iat_offset_sec: int = 0,
    exp_offset_sec: int = 3600,
    include_iat: bool = True,
    include_exp: bool = True,
) -> str:
    now = int(time.time())
    claims: dict = {
        "iss": issuer,
        "sub": sub,
        "email": email,
        "name": name,
    }
    if include_iat:
        claims["iat"] = now + iat_offset_sec
    if include_exp:
        claims["exp"] = now + exp_offset_sec
    return jwt.encode(claims, derive_weshot_hmac_key(secret), algorithm="HS256")


def _build_test_context(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    weshot_secret: str = "test-weshot-jwt-secret-key-at-least-32-bytes-long-0001",
    weshot_issuer: str = "weshot-server-dev",
):
    settings = Settings(
        storage_root=tmp_path,
        storage_originals_dir=tmp_path / "originals",
        storage_extracted_audio_dir=tmp_path / "extracted_audio",
        storage_transcripts_dir=tmp_path / "transcripts",
        storage_exports_dir=tmp_path / "exports",
        storage_temporary_dir=tmp_path / "temporary",
        storage_logs_dir=tmp_path / "logs",
        mlx_model_cache_dir=tmp_path / "temporary" / "hf_cache",
        rate_limit_requests_per_minute=1000,
        weshot_jwt_secret=weshot_secret,
        weshot_jwt_issuer=weshot_issuer,
    )
    settings.ensure_storage_dirs()

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(
        bind=engine, class_=Session, expire_on_commit=False, autoflush=False
    )

    async def override_get_db():
        sync_db = SessionLocal()
        try:
            yield _AsyncSessionAdapter(sync_db)
        finally:
            sync_db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings

    dispatched_jobs: list[str] = []

    async def _noop_async_event(**kwargs):
        return None

    monkeypatch.setattr(
        "backend.app.api.v1.transcriptions.transcribe_media_task.delay",
        lambda job_id_str: dispatched_jobs.append(job_id_str)
        or SimpleNamespace(id=f"celery-{job_id_str}"),
    )
    monkeypatch.setattr(
        "backend.app.api.v1.transcriptions.publish_job_event_async",
        _noop_async_event,
    )
    return settings, engine, SessionLocal, dispatched_jobs


def test_derive_weshot_hmac_key_matches_kotlin_spec() -> None:
    short_secret = "short-dev-secret"
    assert derive_weshot_hmac_key(short_secret) == hashlib.sha256(short_secret.encode("utf-8")).digest()

    long_secret = "a" * 32
    assert derive_weshot_hmac_key(long_secret) == long_secret.encode("utf-8")


def test_weshot_jwt_end_to_end_and_jit_provisioning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, engine, SessionLocal, dispatched_jobs = _build_test_context(tmp_path, monkeypatch)
    user_a_id = uuid.uuid4()
    user_b_id = uuid.uuid4()
    token_a = _mint_weshot_jwt(
        secret=settings.weshot_jwt_secret,
        issuer=settings.weshot_jwt_issuer,
        sub=str(user_a_id),
        email="CreatorA@Example.com",
        name="Creator Alpha",
    )
    token_b = _mint_weshot_jwt(
        secret=settings.weshot_jwt_secret,
        issuer=settings.weshot_jwt_issuer,
        sub=str(user_b_id),
        email="creatorb@example.com",
        name="Creator Beta",
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    try:
        with TestClient(app) as client:
            # 1. User A uploads directly via WESHOT JWT without prior /auth/register or /auth/login
            upload_res = client.post(
                "/api/v1/files/upload",
                headers=headers_a,
                files={"file": ("clip.wav", _minimal_wav_bytes(), "audio/wav")},
            )
            assert upload_res.status_code == 201, upload_res.text
            media_file_id = upload_res.json()["media_file"]["id"]

            # Confirm User A was JIT-provisioned with exact sub UUID and normalized email
            with SessionLocal() as db:
                user_a = db.execute(select(User).where(User.id == user_a_id)).scalar_one_or_none()
                assert user_a is not None
                assert user_a.email == "creatora@example.com"
                assert user_a.full_name == "Creator Alpha"
                assert user_a.is_active is True

            # Provisioned WESHOT users cannot authenticate with password login
            bad_login = client.post(
                "/api/v1/auth/login",
                json={"username_or_email": "creatora@example.com", "password": "!weshot-sso-no-password"},
            )
            assert bad_login.status_code == 401

            # 2. Submit transcription job
            job_res = client.post(
                "/api/v1/transcriptions",
                headers={**headers_a, "Idempotency-Key": "weshot-req-1"},
                json={
                    "media_file_id": media_file_id,
                    "language_mode": "auto",
                    "word_timestamps_enabled": True,
                    "vad_enabled": True,
                    "condition_on_previous_text": False,
                },
            )
            assert job_res.status_code == 201, job_res.text
            job_id = job_res.json()["id"]
            assert job_res.json()["status"] == "queued"
            assert dispatched_jobs == [job_id]

            # 3. Simulate worker completion & persist result/segments/words
            with SessionLocal() as db:
                job_row = db.execute(
                    select(TranscriptionJob).where(TranscriptionJob.id == uuid.UUID(job_id))
                ).scalar_one()
                media_row = db.execute(
                    select(MediaFile).where(MediaFile.id == uuid.UUID(media_file_id))
                ).scalar_one()
                result_record = persist_transcription_result(
                    db,
                    job=job_row,
                    media_file=media_row,
                    result=TranscriptionResult(
                        text="Hello WESHOT world",
                        language_mode="auto",
                        detected_language="en",
                        segments=[
                            TranscriptSegment(
                                index=0,
                                start=0.0,
                                end=1.2,
                                text="Hello WESHOT world",
                                words=[
                                    WordTimestamp(word="Hello", start=0.0, end=0.35, probability=0.98),
                                    WordTimestamp(word="WESHOT", start=0.35, end=0.8, probability=0.95),
                                    WordTimestamp(word="world", start=0.8, end=1.2, probability=0.99),
                                ],
                            )
                        ],
                        vad_segments=[VADSegment(start=0.0, end=1.2)],
                        metrics=TranscriptionMetrics(
                            model_id=job_row.model_id,
                            device="cpu",
                            fallback_used=False,
                            model_load_time_sec=0.1,
                            audio_duration_sec=1.2,
                            vad_duration_sec=0.02,
                            speech_duration_sec=1.2,
                            processing_duration_sec=0.2,
                            rtf=0.17,
                            peak_rss_mb=100.0,
                            mlx_peak_memory_mb=None,
                            cpu_percent=12.0,
                        ),
                        word_timestamps_enabled=True,
                    ),
                )
                db.commit()
                result_id = str(result_record.id)

            # 4. Poll job detail and fetch segments by result ID
            detail_res = client.get(f"/api/v1/transcriptions/{job_id}", headers=headers_a)
            assert detail_res.status_code == 200, detail_res.text
            detail_body = detail_res.json()
            assert detail_body["status"] == "completed"
            assert detail_body["result"]["id"] == result_id
            assert detail_body["result"]["full_text"] == "Hello WESHOT world"

            segments_res = client.get(
                f"/api/v1/segments/by-result/{result_id}",
                headers=headers_a,
                params={"page": 1, "page_size": 500},
            )
            assert segments_res.status_code == 200, segments_res.text
            seg_body = segments_res.json()
            assert seg_body["total"] == 1
            assert seg_body["items"][0]["text"] == "Hello WESHOT world"
            assert [w["word"] for w in seg_body["items"][0]["words"]] == [
                "Hello",
                "WESHOT",
                "world",
            ]

            # 5. Per-user isolation: User B cannot view or mutate User A's resources
            assert client.get(f"/api/v1/files/{media_file_id}", headers=headers_b).status_code == 404
            assert client.get(f"/api/v1/transcriptions/{job_id}", headers=headers_b).status_code == 404
            assert client.get(f"/api/v1/segments/by-result/{result_id}", headers=headers_b).status_code == 404
            assert (
                client.post(
                    "/api/v1/transcriptions",
                    headers=headers_b,
                    json={"media_file_id": media_file_id, "language_mode": "auto"},
                ).status_code
                == 404
            )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_weshot_jwt_rejects_invalid_expired_and_wrong_issuer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, engine, SessionLocal, _ = _build_test_context(tmp_path, monkeypatch)
    user_id = uuid.uuid4()

    expired_token = _mint_weshot_jwt(
        secret=settings.weshot_jwt_secret,
        issuer=settings.weshot_jwt_issuer,
        sub=str(user_id),
        exp_offset_sec=-60,
    )
    wrong_issuer_token = _mint_weshot_jwt(
        secret=settings.weshot_jwt_secret,
        issuer="weshot-server-prod",
        sub=str(user_id),
    )
    wrong_secret_token = _mint_weshot_jwt(
        secret="completely-different-secret-key-at-least-32-bytes",
        issuer=settings.weshot_jwt_issuer,
        sub=str(user_id),
    )
    non_uuid_sub_token = _mint_weshot_jwt(
        secret=settings.weshot_jwt_secret,
        issuer=settings.weshot_jwt_issuer,
        sub="not-a-uuid",
    )
    missing_exp_token = _mint_weshot_jwt(
        secret=settings.weshot_jwt_secret,
        issuer=settings.weshot_jwt_issuer,
        sub=str(user_id),
        include_exp=False,
    )
    # Construct alg=none unsigned JWT manually
    none_header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    none_payload = base64.urlsafe_b64encode(
        json.dumps(
            {
                "iss": settings.weshot_jwt_issuer,
                "sub": str(user_id),
                "iat": int(time.time()),
                "exp": int(time.time()) + 3600,
            }
        ).encode()
    ).rstrip(b"=").decode()
    alg_none_token = f"{none_header}.{none_payload}."

    try:
        with TestClient(app) as client:
            for bad_token in (
                expired_token,
                wrong_issuer_token,
                wrong_secret_token,
                non_uuid_sub_token,
                missing_exp_token,
                alg_none_token,
                "malformed.token",
            ):
                auth_header = {"Authorization": f"Bearer {bad_token}"}
                assert client.get("/api/v1/auth/me", headers=auth_header).status_code == 401
                assert (
                    client.post(
                        "/api/v1/files/upload",
                        headers=auth_header,
                        files={"file": ("clip.wav", _minimal_wav_bytes(), "audio/wav")},
                    ).status_code
                    == 401
                )
                assert client.get(f"/api/v1/transcriptions/{uuid.uuid4()}", headers=auth_header).status_code == 401
                assert client.get(f"/api/v1/segments/by-result/{uuid.uuid4()}", headers=auth_header).status_code == 401

            # Valid token should fail if user is deactivated in DB
            valid_token = _mint_weshot_jwt(
                secret=settings.weshot_jwt_secret,
                issuer=settings.weshot_jwt_issuer,
                sub=str(user_id),
            )
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {valid_token}"}).status_code == 200
            with SessionLocal() as db:
                u = db.execute(select(User).where(User.id == user_id)).scalar_one()
                u.is_active = False
                db.commit()
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {valid_token}"}).status_code == 401

            # Also verify unconfigured WESHOT settings reject WESHOT tokens
            settings.weshot_jwt_secret = ""
            settings.weshot_jwt_issuer = ""
            other_token = _mint_weshot_jwt(
                secret="test-weshot-jwt-secret-key-at-least-32-bytes-long-0001",
                issuer="weshot-server-dev",
                sub=str(uuid.uuid4()),
            )
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {other_token}"}).status_code == 401
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_local_auth_api_key_and_short_weshot_secret_sha256_derivation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    short_secret = "short-weshot-secret"
    settings, engine, _, _ = _build_test_context(
        tmp_path,
        monkeypatch,
        weshot_secret=short_secret,
        weshot_issuer="weshot-server-staging",
    )

    try:
        with TestClient(app) as client:
            # 1. Local Whisper Studio registration + Bearer JWT + X-API-Key still work
            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "email": "local@example.com",
                    "username": "local_user",
                    "password": "StrongPassword123!",
                    "full_name": "Local User",
                },
            )
            assert reg.status_code == 201, reg.text
            local_token = reg.json()["access_token"]
            assert (
                client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {local_token}"}).status_code
                == 200
            )

            key_res = client.post(
                "/api/v1/auth/api-keys",
                headers={"Authorization": f"Bearer {local_token}"},
                json={"name": "standalone-key", "scopes": ["read", "write"]},
            )
            assert key_res.status_code == 201
            assert (
                client.get("/api/v1/auth/me", headers={"X-API-Key": key_res.json()["raw_key"]}).status_code
                == 200
            )

            # 2. WESHOT token signed with SHA-256(<32-byte secret) also succeeds
            weshot_uid = uuid.uuid4()
            weshot_token = _mint_weshot_jwt(
                secret=short_secret,
                issuer="weshot-server-staging",
                sub=str(weshot_uid),
                email="staging@weshot.app",
                name="Staging User",
            )
            me_res = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {weshot_token}"},
            )
            assert me_res.status_code == 200, me_res.text
            assert me_res.json()["id"] == str(weshot_uid)
            assert me_res.json()["email"] == "staging@weshot.app"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_weshot_jwt_handles_email_collision_and_name_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, engine, SessionLocal, _ = _build_test_context(tmp_path, monkeypatch)
    weshot_uid = uuid.uuid4()

    try:
        with TestClient(app) as client:
            # Pre-register a standalone user with the same email
            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "email": "shared@example.com",
                    "username": "standalone_shared",
                    "password": "StrongPassword123!",
                    "full_name": "Standalone User",
                },
            )
            assert reg.status_code == 201
            standalone_id = reg.json()["user"]["id"]
            assert standalone_id != str(weshot_uid)

            # WESHOT token with different sub UUID and same email should provision cleanly
            first_token = _mint_weshot_jwt(
                secret=settings.weshot_jwt_secret,
                issuer=settings.weshot_jwt_issuer,
                sub=str(weshot_uid),
                email="shared@example.com",
                name="First Display Name",
            )
            first_me = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {first_token}"},
            )
            assert first_me.status_code == 200, first_me.text
            assert first_me.json()["id"] == str(weshot_uid)
            assert first_me.json()["full_name"] == "First Display Name"

            # Subsequent WESHOT token with updated display name syncs full_name
            second_token = _mint_weshot_jwt(
                secret=settings.weshot_jwt_secret,
                issuer=settings.weshot_jwt_issuer,
                sub=str(weshot_uid),
                email="shared@example.com",
                name="Updated Display Name",
            )
            second_me = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {second_token}"},
            )
            assert second_me.status_code == 200, second_me.text
            assert second_me.json()["full_name"] == "Updated Display Name"

            with SessionLocal() as db:
                row = db.execute(select(User).where(User.id == weshot_uid)).scalar_one()
                assert row.full_name == "Updated Display Name"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
