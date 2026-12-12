"""Phase 3 tests for 17-table schema, FileRegistry, security, and FastAPI app."""

from __future__ import annotations

import hashlib
import io
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.core.security import (
    create_access_token,
    decode_jwt_token,
    generate_api_key,
    hash_api_key,
    hash_password,
    verify_password,
)
from backend.app.main import app
from backend.app.models import Base
from backend.app.services.file_registry import (
    FileRegistry,
    FileTooLargeError,
    FileValidationError,
    PathTraversalError,
    resolve_safe_storage_path,
    sanitize_filename,
)

EXPECTED_17_TABLES = {
    "users",
    "api_keys",
    "projects",
    "media_files",
    "file_integrity_records",
    "transcription_jobs",
    "transcription_results",
    "speakers",
    "transcript_segments",
    "transcript_words",
    "text_overlays",
    "timeline_revisions",
    "export_records",
    "model_registry",
    "worker_status",
    "system_events",
    "audit_logs",
}


def test_all_17_tables_registered_in_metadata():
    actual = set(Base.metadata.tables.keys())
    assert actual == EXPECTED_17_TABLES
    assert len(actual) == 17


def test_sanitize_filename_and_traversal_guards(tmp_path: Path):
    safe, ext = sanitize_filename("../../etc/passwd/../My Audio (v1).wav")
    assert ext == ".wav"
    assert "/" not in safe and "\\" not in safe and ".." not in safe

    with pytest.raises(FileValidationError):
        sanitize_filename("")
    with pytest.raises(FileValidationError):
        sanitize_filename("bad\x00name.wav")
    with pytest.raises(PathTraversalError):
        resolve_safe_storage_path("../escape.wav", tmp_path)
    with pytest.raises(PathTraversalError):
        resolve_safe_storage_path("/etc/passwd", tmp_path)


def test_streaming_file_registry_and_size_limit(tmp_path: Path):
    settings = Settings(
        storage_root=tmp_path,
        storage_originals_dir=tmp_path / "originals",
        storage_extracted_audio_dir=tmp_path / "extracted_audio",
        storage_transcripts_dir=tmp_path / "transcripts",
        storage_exports_dir=tmp_path / "exports",
        storage_temporary_dir=tmp_path / "temporary",
        storage_logs_dir=tmp_path / "logs",
        mlx_model_cache_dir=tmp_path / "temporary" / "hf_cache",
        upload_chunk_size_bytes=16,
        max_upload_size_mb=1,
    )
    registry = FileRegistry(settings=settings)
    payload = b"RIFF" + b"A" * 100
    expected_sha = hashlib.sha256(payload).hexdigest()

    file_id, target_path, sha_hex, size_bytes, safe_name, mime = registry.register_stream_sync(
        stream=io.BytesIO(payload),
        filename="../folder/sample clip.wav",
        content_type="audio/wav",
    )
    assert isinstance(file_id, uuid.UUID)
    assert target_path.is_file()
    assert sha_hex == expected_sha
    assert size_bytes == len(payload)
    assert safe_name == "sample_clip.wav"
    assert mime == "audio/wav"

    # Enforce size limit during streaming without loading whole file
    settings_tiny = Settings(
        storage_root=tmp_path,
        storage_originals_dir=tmp_path / "originals",
        storage_extracted_audio_dir=tmp_path / "extracted_audio",
        storage_transcripts_dir=tmp_path / "transcripts",
        storage_exports_dir=tmp_path / "exports",
        storage_temporary_dir=tmp_path / "temporary",
        storage_logs_dir=tmp_path / "logs",
        mlx_model_cache_dir=tmp_path / "temporary" / "hf_cache",
        upload_chunk_size_bytes=8,
        max_upload_size_mb=0,
    )
    tiny_registry = FileRegistry(settings=settings_tiny)
    with pytest.raises(FileTooLargeError):
        tiny_registry.register_stream_sync(
            stream=io.BytesIO(b"123456789"),
            filename="too_big.wav",
            content_type="audio/wav",
        )


def test_password_jwt_and_api_key_security():
    pw_hash = hash_password("StrongPass123!")
    assert verify_password("StrongPass123!", pw_hash) is True
    assert verify_password("WrongPass", pw_hash) is False

    uid = uuid.uuid4()
    token = create_access_token(uid, "user")
    claims = decode_jwt_token(token, expected_type="access")
    assert claims["sub"] == str(uid)
    assert claims["role"] == "user"

    raw_key, prefix, key_hash = generate_api_key()
    assert raw_key.startswith(prefix)
    assert hash_api_key(raw_key) == key_hash


def test_fastapi_liveness_and_auth_required():
    client = TestClient(app)
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    unauth = client.get("/api/v1/projects")
    assert unauth.status_code == 401
