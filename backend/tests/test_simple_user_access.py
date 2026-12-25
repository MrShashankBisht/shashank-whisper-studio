"""Tests for auth-free Whisper API access with simple user info headers and default user fallback."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import AsyncGenerator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import Settings, get_settings
from backend.app.core.database import Base, get_db
from backend.app.core.security import DEFAULT_USER_UUID
from backend.app.main import app
from backend.app.models.auth import User


class _SyncSessionAsyncAdapter:
    """Minimal async wrapper around sync SQLite Session for FastAPI TestClient."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, instance) -> None:
        self._session.add(instance)

    def add_all(self, instances) -> None:
        self._session.add_all(instances)

    async def execute(self, statement, *args, **kwargs):
        return self._session.execute(statement, *args, **kwargs)

    async def flush(self, objects=None) -> None:
        self._session.flush(objects=objects)

    async def commit(self) -> None:
        self._session.commit()

    async def rollback(self) -> None:
        self._session.rollback()

    async def refresh(self, instance, attribute_names=None) -> None:
        self._session.refresh(instance, attribute_names=attribute_names)

    async def get(self, entity, ident, **kwargs):
        return self._session.get(entity, ident, **kwargs)

    async def close(self) -> None:
        self._session.close()


def _build_test_settings(root: Path) -> Settings:
    s = Settings(
        storage_root=root,
        storage_originals_dir=root / "originals",
        storage_extracted_audio_dir=root / "extracted_audio",
        storage_transcripts_dir=root / "transcripts",
        storage_exports_dir=root / "exports",
        storage_temporary_dir=root / "temporary",
        storage_logs_dir=root / "logs",
        mlx_model_cache_dir=root / "temporary" / "hf_cache",
        rate_limit_requests_per_minute=1000,
    )
    s.ensure_storage_dirs()
    return s


def test_auth_free_default_user_and_simple_user_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "simple_user.db"
    engine = create_engine(
        f"sqlite+pysqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False, autoflush=False)
    settings = _build_test_settings(tmp_path / "storage")

    async def override_get_db() -> AsyncGenerator[_SyncSessionAsyncAdapter, None]:
        db = SessionLocal()
        try:
            yield _SyncSessionAsyncAdapter(db)
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr("backend.app.api.v1.health.get_settings", lambda: settings)

    try:
        with TestClient(app) as client:
            # 1. Calling with no auth or user headers resolves to default local user
            me_default = client.get("/api/v1/auth/me")
            assert me_default.status_code == 200, me_default.text
            assert me_default.json()["id"] == str(DEFAULT_USER_UUID)
            assert me_default.json()["username"] == "default"

            # 2. Calling with simple user headers resolves/provisions distinct users
            user_a_id = str(uuid.uuid4())
            headers_a = {
                "X-User-Id": user_a_id,
                "X-User-Email": "alice@example.com",
                "X-User-Name": "alice",
            }
            headers_b = {
                "X-User-Email": "bob@example.com",
                "X-User-Name": "bob",
            }

            me_a = client.get("/api/v1/auth/me", headers=headers_a)
            assert me_a.status_code == 200
            assert me_a.json()["id"] == user_a_id
            assert me_a.json()["email"] == "alice@example.com"

            me_b = client.get("/api/v1/auth/me", headers=headers_b)
            assert me_b.status_code == 200
            assert me_b.json()["id"] != user_a_id
            assert me_b.json()["email"] == "bob@example.com"

            # 3. User A uploads a file; User B cannot see User A's file
            wav_bytes = b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
            up_a = client.post(
                "/api/v1/files/upload",
                headers=headers_a,
                files={"file": ("alice_clip.wav", wav_bytes, "audio/wav")},
            )
            assert up_a.status_code == 201, up_a.text
            file_a_id = up_a.json()["media_file"]["id"]

            list_a = client.get("/api/v1/files", headers=headers_a)
            assert list_a.status_code == 200
            assert any(item["id"] == file_a_id for item in list_a.json()["items"])

            list_b = client.get("/api/v1/files", headers=headers_b)
            assert list_b.status_code == 200
            assert all(item["id"] != file_a_id for item in list_b.json()["items"])

            # 4. Old JWT auth routes are removed
            assert client.post("/api/v1/auth/login", json={}).status_code == 404
            assert client.post("/api/v1/auth/register", json={}).status_code == 404

        with SessionLocal() as db:
            users = db.execute(select(User)).scalars().all()
            assert len(users) == 3
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
