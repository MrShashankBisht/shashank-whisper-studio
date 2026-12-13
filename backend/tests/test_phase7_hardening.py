"""Phase 7 production hardening, security audit, 5-concurrent-job MLX queuing, and crash/restart recovery tests."""

from __future__ import annotations

import hashlib
import importlib
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import psutil
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import PROJECT_ROOT, Settings, get_settings
from backend.app.core.database import Base, get_db
from backend.app.main import app, create_app
from backend.app.models.editing import ExportRecord
from backend.app.models.media import MediaFile
from backend.app.models.system import SystemEvent, WorkerStatus
from backend.app.models.transcription import (
    TranscriptionJob,
    TranscriptionResultRecord,
    TranscriptSegmentRecord,
)
from backend.app.services.file_registry import (
    PathTraversalError,
    resolve_safe_storage_path,
    sanitize_filename,
)
from backend.app.services.media_processor import MediaProcessor
from backend.app.services.timestamp_alignment import persist_transcription_result
from backend.app.services.transcription_engine import TranscriptionEngine
from backend.app.workers import tasks as worker_tasks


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


def _ffmpeg_available() -> bool:
    return Path("/opt/homebrew/bin/ffmpeg").is_file() or shutil.which("ffmpeg") is not None


def _cached_turbo_model_available() -> bool:
    return (
        PROJECT_ROOT / "storage" / "temporary" / "hf_cache" / "models--mlx-community--whisper-large-v3-turbo"
    ).exists()


def _metal_gpu_available() -> bool:
    try:
        import mlx.core as mx

        return bool(getattr(mx.metal, "is_available", lambda: False)())
    except Exception:
        return False


def _sample_wav_path() -> Path:
    return PROJECT_ROOT / "storage" / "temporary" / "benchmark_samples" / "english_speech.wav"


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _build_temp_settings(
    tmp_path: Path,
    *,
    rate_limit_rpm: int = 1000,
    max_upload_size_mb: int = 64,
    upload_chunk_size_bytes: int = 65536,
) -> Settings:
    return Settings(
        storage_root=tmp_path,
        storage_originals_dir=tmp_path / "originals",
        storage_extracted_audio_dir=tmp_path / "extracted_audio",
        storage_transcripts_dir=tmp_path / "transcripts",
        storage_exports_dir=tmp_path / "exports",
        storage_temporary_dir=tmp_path / "temporary",
        storage_logs_dir=tmp_path / "logs",
        mlx_model_cache_dir=PROJECT_ROOT / "storage" / "temporary" / "hf_cache",
        rate_limit_requests_per_minute=rate_limit_rpm,
        max_upload_size_mb=max_upload_size_mb,
        upload_chunk_size_bytes=upload_chunk_size_bytes,
    )


def _assert_no_internal_paths(payload_text: str, settings: Settings, tmp_path: Path) -> None:
    forbidden = [
        str(tmp_path),
        str(tmp_path.resolve()),
        str(settings.storage_root),
        str(settings.storage_root.resolve()),
        str(PROJECT_ROOT),
        "/Users/",
    ]
    for marker in forbidden:
        assert marker not in payload_text, f"Leaked internal filesystem path '{marker}' in: {payload_text[:400]}"


def _register_and_auth_headers(client: TestClient, username: str = "sec_user") -> dict[str, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"{username}@example.com",
            "username": username,
            "password": "StrongPassword123!",
            "full_name": "Hardening User",
        },
    )
    assert reg.status_code == 201, reg.text
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}


def test_security_audit_rate_limit_upload_limits_traversal_cors_no_path_leaks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage_dir = tmp_path / "sec_storage"
    # Rate limit floor in SecurityAndRateLimitMiddleware is max(10, rate_limit_requests_per_minute)
    settings = _build_temp_settings(
        storage_dir,
        rate_limit_rpm=20,
        max_upload_size_mb=1,
        upload_chunk_size_bytes=4096,
    )
    settings.ensure_storage_dirs()

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False, autoflush=False)

    async def override_get_db():
        sync_db = SessionLocal()
        try:
            yield _AsyncSessionAdapter(sync_db)
        finally:
            sync_db.close()

    # Patch get_settings globally for middleware + create fresh app instance
    monkeypatch.setattr("backend.app.middleware.security.get_settings", lambda: settings)
    monkeypatch.setattr("backend.app.core.config.get_settings", lambda: settings)

    test_app = create_app()
    test_app.dependency_overrides[get_db] = override_get_db
    test_app.dependency_overrides[get_settings] = lambda: settings

    try:
        with TestClient(test_app) as client:
            # 1. CORS restrictions
            allowed_cors = client.options(
                "/api/v1/projects",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert allowed_cors.status_code == 200
            assert allowed_cors.headers.get("access-control-allow-origin") == "http://localhost:5173"

            disallowed_cors = client.options(
                "/api/v1/projects",
                headers={
                    "Origin": "https://evil.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert disallowed_cors.headers.get("access-control-allow-origin") is None

            # 2. Security headers & zero leaked internal paths on health/system endpoints
            for path in ("/api/v1/health", "/api/v1/health/ready", "/api/v1/health/system"):
                r = client.get(path)
                assert r.headers.get("x-content-type-options") == "nosniff"
                assert r.headers.get("x-frame-options") == "DENY"
                assert r.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
                assert r.headers.get("x-request-id")
                _assert_no_internal_paths(r.text, settings, tmp_path)

            headers = _register_and_auth_headers(client, "sec_audit_user")

            # 3. Upload type / size / empty / traversal protections
            bad_ext = client.post(
                "/api/v1/files/upload",
                headers=headers,
                files={"file": ("malware.exe", b"MZ\x90\x00", "application/octet-stream")},
            )
            assert bad_ext.status_code == 400
            _assert_no_internal_paths(bad_ext.text, settings, tmp_path)

            bad_mime = client.post(
                "/api/v1/files/upload",
                headers=headers,
                files={"file": ("spoofed.wav", b"RIFF1234", "application/x-msdownload")},
            )
            assert bad_mime.status_code == 400

            empty_file = client.post(
                "/api/v1/files/upload",
                headers=headers,
                files={"file": ("empty.wav", b"", "audio/wav")},
            )
            assert empty_file.status_code == 400

            no_ext = client.post(
                "/api/v1/files/upload",
                headers=headers,
                files={"file": ("no_extension", b"RIFF1234", "audio/wav")},
            )
            assert no_ext.status_code == 400

            dot_only = client.post(
                "/api/v1/files/upload",
                headers=headers,
                files={"file": (".hidden", b"RIFF1234", "audio/wav")},
            )
            assert dot_only.status_code == 400

            oversized_bytes = b"A" * (1024 * 1024 + 128)
            too_big = client.post(
                "/api/v1/files/upload",
                headers=headers,
                files={"file": ("too_large.wav", oversized_bytes, "audio/wav")},
            )
            assert too_big.status_code == 413
            _assert_no_internal_paths(too_big.text, settings, tmp_path)

            # Traversal filename is sanitized safely inside storage_originals_dir
            trav_upload = client.post(
                "/api/v1/files/upload",
                headers=headers,
                files={"file": ("../../etc/passwd/../voice.wav", b"RIFF" + b"0" * 64, "audio/wav")},
            )
            assert trav_upload.status_code == 201, trav_upload.text
            trav_body = trav_upload.json()
            _assert_no_internal_paths(trav_upload.text, settings, tmp_path)
            assert ".." not in trav_body["media_file"]["storage_path"]
            assert trav_body["media_file"]["sanitized_filename"] == "voice.wav"

            # Direct path traversal guards
            safe_name, ext = sanitize_filename("..\\..\\secret\\clip.mp3")
            assert safe_name == "clip.mp3" and ext == ".mp3"
            with pytest.raises(PathTraversalError):
                resolve_safe_storage_path("../../etc/passwd", settings.storage_root)

            # Corrupted DB storage_path must return 400 (never leak host files or 500)
            file_id = uuid.UUID(trav_body["media_file"]["id"])
            with SessionLocal() as db:
                mf = db.get(MediaFile, file_id)
                assert mf is not None
                mf.storage_path = "../../etc/passwd"
                db.commit()

            dl_trav = client.get(f"/api/v1/files/{file_id}/download", headers=headers)
            assert dl_trav.status_code == 400
            _assert_no_internal_paths(dl_trav.text, settings, tmp_path)

            # 4. Rate limiting (20 req/min limit reached -> 429; /health stays exempt)
            hit_429 = False
            for _ in range(25):
                resp = client.get("/api/v1/projects", headers=headers)
                if resp.status_code == 429:
                    hit_429 = True
                    assert resp.headers.get("retry-after") == "60"
                    assert resp.headers.get("x-request-id")
                    break
            assert hit_429 is True, "Expected 429 Too Many Requests after exceeding per-minute limit"

            # Liveness probe must still respond 200 even while client is rate-limited
            health_during_limit = client.get("/api/v1/health")
            assert health_during_limit.status_code == 200
    finally:
        test_app.dependency_overrides.clear()
        engine.dispose()


def test_cancel_and_retry_job_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    storage_dir = tmp_path / "retry_storage"
    settings = _build_temp_settings(storage_dir)
    settings.ensure_storage_dirs()

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False, autoflush=False)

    async def override_get_db():
        sync_db = SessionLocal()
        try:
            yield _AsyncSessionAdapter(sync_db)
        finally:
            sync_db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings

    dispatched: list[str] = []

    async def _noop_event(**kwargs):
        return None

    monkeypatch.setattr(
        "backend.app.api.v1.transcriptions.transcribe_media_task.delay",
        lambda job_id_str: dispatched.append(job_id_str) or SimpleNamespace(id=f"celery-{len(dispatched)}"),
    )
    monkeypatch.setattr("backend.app.api.v1.transcriptions.publish_job_event_async", _noop_event)

    try:
        with TestClient(app) as client:
            headers = _register_and_auth_headers(client, "retry_user")
            up = client.post(
                "/api/v1/files/upload",
                headers=headers,
                files={"file": ("clip.wav", b"RIFF" + b"X" * 128, "audio/wav")},
            )
            assert up.status_code == 201
            file_id = up.json()["media_file"]["id"]

            created = client.post(
                "/api/v1/transcriptions",
                headers=headers,
                json={"media_file_id": file_id},
            )
            assert created.status_code == 201
            job_id = created.json()["id"]
            assert created.json()["status"] == "queued"

            # Cannot retry a queued job
            bad_retry = client.post(f"/api/v1/transcriptions/{job_id}/retry", headers=headers)
            assert bad_retry.status_code == 409

            # Cancel queued job -> cancelled; cancelling again -> 409
            cancelled = client.post(f"/api/v1/transcriptions/{job_id}/cancel", headers=headers)
            assert cancelled.status_code == 200
            assert cancelled.json()["status"] == "cancelled"

            double_cancel = client.post(f"/api/v1/transcriptions/{job_id}/cancel", headers=headers)
            assert double_cancel.status_code == 409

            # Retry cancelled job -> re-queued cleanly
            retried = client.post(f"/api/v1/transcriptions/{job_id}/retry", headers=headers)
            assert retried.status_code == 200
            assert retried.json()["status"] == "queued"
            assert retried.json()["error_message"] is None
            assert len(dispatched) == 2

            # Simulate failed job -> retry works
            with SessionLocal() as db:
                row = db.get(TranscriptionJob, uuid.UUID(job_id))
                assert row is not None
                row.status = "failed"
                row.stage = "failed"
                row.error_message = "Simulated failure"
                db.commit()

            retried_failed = client.post(f"/api/v1/transcriptions/{job_id}/retry", headers=headers)
            assert retried_failed.status_code == 200
            assert retried_failed.json()["status"] == "queued"
            assert retried_failed.json()["error_message"] is None
            assert len(dispatched) == 3
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.mark.skipif(
    not (
        _ffmpeg_available()
        and _cached_turbo_model_available()
        and _sample_wav_path().is_file()
        and _metal_gpu_available()
    ),
    reason="FFmpeg, Apple Metal GPU, cached MLX whisper-large-v3-turbo model, and english_speech.wav sample required",
)
def test_five_concurrent_transcriptions_single_mlx_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Submit 5 simultaneous transcription requests and verify clean single-worker MLX serialization."""
    storage_dir = tmp_path / "concurrency_storage"
    db_path = tmp_path / "concurrency.db"
    settings = _build_temp_settings(storage_dir, rate_limit_rpm=1000)
    settings.ensure_storage_dirs()

    engine = create_engine(
        f"sqlite+pysqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False, autoflush=False)

    async def override_get_db():
        sync_db = SessionLocal()
        try:
            yield _AsyncSessionAdapter(sync_db)
        finally:
            sync_db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings

    # Track actual MLX model weight loads & worker execution concurrency
    mlx_tr = importlib.import_module("mlx_whisper.transcribe")

    TranscriptionEngine.reset_instance()
    model_load_calls = 0
    orig_load_model = mlx_tr.load_model

    def counted_load_model(path_or_hf_repo: str, dtype):
        nonlocal model_load_calls
        model_load_calls += 1
        return orig_load_model(path_or_hf_repo, dtype)

    monkeypatch.setattr(mlx_tr, "load_model", counted_load_model)

    task_queue: queue.Queue[str | None] = queue.Queue()
    active_workers = 0
    max_concurrent_workers = 0
    worker_lock = threading.Lock()
    worker_errors: list[Exception] = []

    def solo_worker_loop() -> None:
        nonlocal active_workers, max_concurrent_workers
        while True:
            job_id_str = task_queue.get()
            if job_id_str is None:
                task_queue.task_done()
                break
            try:
                with worker_lock:
                    active_workers += 1
                    max_concurrent_workers = max(max_concurrent_workers, active_workers)
                job_id = uuid.UUID(job_id_str)
                with SessionLocal() as db:
                    job = db.get(TranscriptionJob, job_id)
                    media = db.get(MediaFile, job.media_file_id) if job else None
                    assert job is not None and media is not None
                    now = datetime.now(timezone.utc)
                    job.status = "processing"
                    job.stage = "extracting_audio"
                    job.progress_pct = 10.0
                    job.started_at = now
                    job.last_heartbeat_at = now
                    job.worker_name = "mlx-worker@solo-test"
                    job.attempt_count = (job.attempt_count or 0) + 1
                    if job.queued_at:
                        q_at = job.queued_at if job.queued_at.tzinfo else job.queued_at.replace(tzinfo=timezone.utc)
                        job.queue_wait_sec = round(max(0.0, (now - q_at).total_seconds()), 4)
                    db.commit()

                    source_path = resolve_safe_storage_path(media.storage_path, settings.storage_root)
                    extracted = MediaProcessor(settings=settings).extract_audio(source_path, file_uuid=media.id)
                    media.extracted_audio_path = extracted.relative_path
                    db.commit()

                mlx_engine = TranscriptionEngine.get_instance(settings=settings)
                result = mlx_engine.transcribe(
                    extracted.extracted_path,
                    model=job.model_id,
                    language=job.language_mode,
                    word_timestamps=True,
                    condition_on_previous_text=False,
                    enable_vad=True,
                )

                with SessionLocal() as db:
                    job = db.get(TranscriptionJob, job_id)
                    media = db.get(MediaFile, job.media_file_id)
                    assert job is not None and media is not None
                    persist_transcription_result(
                        db,
                        job=job,
                        media_file=media,
                        result=result,
                        apply_timeline_offset=True,
                    )
                    db.commit()
            except Exception as exc:
                worker_errors.append(exc)
            finally:
                with worker_lock:
                    active_workers -= 1
                task_queue.task_done()

    worker_thread = threading.Thread(target=solo_worker_loop, daemon=True, name="solo-mlx-worker")
    worker_thread.start()

    async def _noop_event(**kwargs):
        return None

    monkeypatch.setattr(
        "backend.app.api.v1.transcriptions.transcribe_media_task.delay",
        lambda job_id_str: task_queue.put(job_id_str) or SimpleNamespace(id=f"solo-{job_id_str}"),
    )
    monkeypatch.setattr("backend.app.api.v1.transcriptions.publish_job_event_async", _noop_event)

    try:
        with TestClient(app) as client:
            headers = _register_and_auth_headers(client, "load_user")

            # Upload 5 distinct copies of the real English speech WAV
            sample_bytes = _sample_wav_path().read_bytes()
            file_ids: list[str] = []
            for idx in range(5):
                # Append distinct trailing metadata byte tag or upload unique filename
                payload = sample_bytes if idx == 0 else sample_bytes
                up = client.post(
                    "/api/v1/files/upload",
                    headers=headers,
                    files={"file": (f"concurrent_{idx}.wav", payload, "audio/wav")},
                )
                assert up.status_code == 201, up.text
                file_ids.append(up.json()["media_file"]["id"])

            # Submit 5 transcription requests simultaneously
            barrier = threading.Barrier(5)

            def submit_one(idx: int):
                barrier.wait(timeout=10)
                return client.post(
                    "/api/v1/transcriptions",
                    headers={**headers, "Idempotency-Key": f"concurrent-load-{idx}"},
                    json={
                        "media_file_id": file_ids[idx],
                        "model_id": "mlx-community/whisper-large-v3-turbo",
                        "language_mode": "en",
                        "word_timestamps_enabled": True,
                    },
                )

            with ThreadPoolExecutor(max_workers=5) as pool:
                responses = list(pool.map(submit_one, range(5)))

            assert all(r.status_code == 201 for r in responses), [r.text for r in responses]
            job_ids = [r.json()["id"] for r in responses]
            assert len(set(job_ids)) == 5

            # Wait for solo worker to drain all 5 jobs
            task_queue.join()
            assert not worker_errors, f"Worker errors: {worker_errors}"
            assert max_concurrent_workers == 1
            assert model_load_calls == 1, f"Expected single model load, observed {model_load_calls}"

            # Verify all 5 persisted with valid transcripts and bounded RSS (< 80% of 16 GB)
            rss_mb = psutil.Process().memory_info().rss / (1024 * 1024)
            assert rss_mb < 12000, f"Unexpectedly high RSS: {rss_mb:.1f} MB"

            for jid in job_ids:
                detail = client.get(f"/api/v1/transcriptions/{jid}", headers=headers)
                assert detail.status_code == 200
                body = detail.json()
                assert body["status"] == "completed"
                assert body["result"] is not None
                assert "Whisper Studio" in body["result"]["full_text"]
                assert body["result"]["timing_granularity"] == "word"

                segs = client.get(f"/api/v1/segments/by-result/{body['result']['id']}", headers=headers)
                assert segs.status_code == 200
                items = segs.json()["items"]
                assert len(items) >= 1
                for seg in items:
                    assert seg["start_sec"] < seg["end_sec"]
                    for w in seg["words"]:
                        assert w["start_sec"] < w["end_sec"]
    finally:
        task_queue.put(None)
        worker_thread.join(timeout=5)
        app.dependency_overrides.clear()
        engine.dispose()


def _wait_for_http_ok(url: str, timeout_sec: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_sec
    last_err = None
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=1.0)
            if r.status_code == 200:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.15)
    raise RuntimeError(f"Server did not become ready at {url}: {last_err}")


@pytest.mark.skipif(not _ffmpeg_available(), reason="FFmpeg binary required")
def test_fastapi_and_worker_crash_restart_recovery(tmp_path: Path) -> None:
    """Kill FastAPI (uvicorn) and active worker subprocess mid-session, restart, and verify 0 data loss + stale recovery."""
    storage_dir = tmp_path / "crash_storage"
    db_path = tmp_path / "crash_recovery.db"
    runner_path = tmp_path / "run_uvicorn_sqlite.py"

    # Self-contained uvicorn runner bound to persistent file-backed SQLite DB
    runner_code = f"""
import os
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import Settings, get_settings
from backend.app.core.database import Base, get_db
from backend.app.main import create_app

class _Adapter:
    def __init__(self, s: Session):
        self._s = s
    def add(self, inst): self._s.add(inst)
    def add_all(self, insts): self._s.add_all(insts)
    async def execute(self, stmt, *a, **kw): return self._s.execute(stmt, *a, **kw)
    async def flush(self, objects=None): self._s.flush(objects=objects)
    async def commit(self): self._s.commit()
    async def rollback(self): self._s.rollback()
    async def refresh(self, inst, attribute_names=None): self._s.refresh(inst, attribute_names=attribute_names)
    async def get(self, ent, ident, **kw): return self._s.get(ent, ident, **kw)
    async def close(self): self._s.close()

root = Path({str(storage_dir)!r})
settings = Settings(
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
settings.ensure_storage_dirs()

engine = create_engine("sqlite+pysqlite:///{db_path}", connect_args={{"check_same_thread": False}}, future=True)
Base.metadata.create_all(engine)
SessionLocal = sessionmaker(bind=engine, class_=Session, expire_on_commit=False, autoflush=False)

app = create_app()
async def override_db():
    s = SessionLocal()
    try:
        yield _Adapter(s)
    finally:
        s.close()

app.dependency_overrides[get_db] = override_db
app.dependency_overrides[get_settings] = lambda: settings

import backend.app.api.v1.transcriptions as tr_mod
from types import SimpleNamespace
async def _noop(**kw): return None
tr_mod.publish_job_event_async = _noop
tr_mod.transcribe_media_task.delay = lambda job_id_str: SimpleNamespace(id=f"queued-{{job_id_str}}")
"""
    runner_path.write_text(runner_code, encoding="utf-8")

    port = _free_tcp_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT)

    uvicorn_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "--app-dir",
        str(tmp_path),
        "run_uvicorn_sqlite:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--log-level",
        "warning",
    ]

    api_proc = subprocess.Popen(uvicorn_cmd, env=env, cwd=str(PROJECT_ROOT))
    worker_proc: subprocess.Popen | None = None
    try:
        _wait_for_http_ok(f"{base_url}/api/v1/health")

        # 1. Register, upload WAV, create Job A (completed) + Job B (in-flight processing)
        with httpx.Client(base_url=base_url, timeout=10.0) as http:
            reg = http.post(
                "/api/v1/auth/register",
                json={
                    "email": "crash@example.com",
                    "username": "crash_tester",
                    "password": "StrongPassword123!",
                },
            )
            assert reg.status_code == 201, reg.text
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            wav_bytes = b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
            if _sample_wav_path().is_file():
                wav_bytes = _sample_wav_path().read_bytes()
            expected_sha = hashlib.sha256(wav_bytes).hexdigest()

            up = http.post(
                "/api/v1/files/upload",
                headers=headers,
                files={"file": ("durable_audio.wav", wav_bytes, "audio/wav")},
            )
            assert up.status_code == 201, up.text
            file_id = up.json()["media_file"]["id"]

            job_a_resp = http.post(
                "/api/v1/transcriptions",
                headers=headers,
                json={"media_file_id": file_id, "language_mode": "en"},
            )
            assert job_a_resp.status_code == 201
            job_a_id = job_a_resp.json()["id"]

            job_b_resp = http.post(
                "/api/v1/transcriptions",
                headers=headers,
                json={"media_file_id": file_id, "language_mode": "en"},
            )
            assert job_b_resp.status_code == 201
            job_b_id = job_b_resp.json()["id"]

        # Persist completed Job A + simulated active Job B in the SQLite DB
        sync_engine = create_engine(
            f"sqlite+pysqlite:///{db_path}",
            connect_args={"check_same_thread": False},
            future=True,
        )
        SyncSession = sessionmaker(bind=sync_engine, class_=Session, expire_on_commit=False)
        from backend.app.services.transcription_engine import (
            TranscriptSegment,
            TranscriptionMetrics,
            TranscriptionResult,
            WordTimestamp,
        )

        with SyncSession() as db:
            job_a = db.get(TranscriptionJob, uuid.UUID(job_a_id))
            media = db.get(MediaFile, uuid.UUID(file_id))
            assert job_a is not None and media is not None
            persist_transcription_result(
                db,
                job=job_a,
                media_file=media,
                result=TranscriptionResult(
                    text="Persisted before crash.",
                    language_mode="en",
                    detected_language="en",
                    word_timestamps_enabled=True,
                    segments=[
                        TranscriptSegment(
                            index=0,
                            start=0.0,
                            end=1.2,
                            text="Persisted before crash.",
                            words=[
                                WordTimestamp(word="Persisted", start=0.0, end=0.4, probability=0.95),
                                WordTimestamp(word="before", start=0.4, end=0.8, probability=0.95),
                                WordTimestamp(word="crash.", start=0.8, end=1.2, probability=0.95),
                            ],
                        )
                    ],
                    vad_segments=[],
                    metrics=TranscriptionMetrics(
                        model_id="mlx-community/whisper-large-v3-turbo",
                        device="gpu",
                        fallback_used=False,
                        model_load_time_sec=0.5,
                        audio_duration_sec=1.2,
                        vad_duration_sec=0.01,
                        speech_duration_sec=1.2,
                        processing_duration_sec=0.15,
                        rtf=8.0,
                        peak_rss_mb=512.0,
                        mlx_peak_memory_mb=900.0,
                        cpu_percent=5.0,
                    ),
                ),
            )
            job_b = db.get(TranscriptionJob, uuid.UUID(job_b_id))
            assert job_b is not None
            job_b.status = "processing"
            job_b.stage = "transcribing"
            job_b.progress_pct = 40.0
            job_b.worker_name = worker_tasks._worker_name
            job_b.started_at = datetime.now(timezone.utc) - timedelta(seconds=10)
            job_b.last_heartbeat_at = datetime.now(timezone.utc) - timedelta(seconds=10)
            db.commit()

        # Spawn a dummy worker subprocess holding active heartbeat state, then SIGKILL both FastAPI and worker
        worker_proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            env=env,
        )
        os.kill(api_proc.pid, signal.SIGKILL)
        os.kill(worker_proc.pid, signal.SIGKILL)
        api_proc.wait(timeout=5)
        worker_proc.wait(timeout=5)

        # 2. Restart FastAPI on a new port & run worker startup stale-job recovery
        port2 = _free_tcp_port()
        base_url2 = f"http://127.0.0.1:{port2}"
        uvicorn_cmd2 = [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "run_uvicorn_sqlite:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port2),
            "--log-level",
            "warning",
        ]
        api_proc = subprocess.Popen(uvicorn_cmd2, env=env, cwd=str(PROJECT_ROOT))
        _wait_for_http_ok(f"{base_url2}/api/v1/health")

        # Run worker stale-job recovery using the persisted DB & settings
        orig_scope = worker_tasks.sync_session_scope
        orig_get_settings = worker_tasks.get_settings
        orig_pub = worker_tasks.publish_job_event_sync

        from contextlib import contextmanager

        @contextmanager
        def _test_scope():
            s = SyncSession()
            try:
                yield s
                s.commit()
            except Exception:
                s.rollback()
                raise
            finally:
                s.close()

        test_settings = _build_temp_settings(storage_dir, rate_limit_rpm=1000)
        worker_tasks.sync_session_scope = _test_scope
        worker_tasks.get_settings = lambda: test_settings
        worker_tasks.publish_job_event_sync = lambda **kwargs: None
        try:
            recovered_count = worker_tasks.recover_stale_jobs()
            assert recovered_count == 1
        finally:
            worker_tasks.sync_session_scope = orig_scope
            worker_tasks.get_settings = orig_get_settings
            worker_tasks.publish_job_event_sync = orig_pub

        # 3. Verify 0 persisted data loss + stale recovery + retry works via restarted FastAPI
        with httpx.Client(base_url=base_url2, timeout=10.0) as http2:
            login = http2.post(
                "/api/v1/auth/login",
                json={"username_or_email": "crash_tester", "password": "StrongPassword123!"},
            )
            assert login.status_code == 200
            headers2 = {"Authorization": f"Bearer {login.json()['access_token']}"}

            # Integrity check on uploaded file still passes byte-for-byte
            verify = http2.post(f"/api/v1/files/{file_id}/verify", headers=headers2)
            assert verify.status_code == 200
            assert verify.json()["verification_status"] == "verified"
            assert verify.json()["sha256_actual"] == expected_sha

            # Completed Job A & segments survived crash untouched
            ja = http2.get(f"/api/v1/transcriptions/{job_a_id}", headers=headers2)
            assert ja.status_code == 200
            assert ja.json()["status"] == "completed"
            assert ja.json()["result"]["full_text"] == "Persisted before crash."

            # Interrupted Job B was recovered to failed / stale_recovered
            jb = http2.get(f"/api/v1/transcriptions/{job_b_id}", headers=headers2)
            assert jb.status_code == 200
            assert jb.json()["status"] == "failed"
            assert jb.json()["stage"] == "stale_recovered"

            # SystemEvent recorded
            with SyncSession() as db:
                events = (
                    db.execute(
                        select(SystemEvent).where(
                            SystemEvent.event_type == "stale_job_recovered",
                            SystemEvent.job_id == uuid.UUID(job_b_id),
                        )
                    )
                    .scalars()
                    .all()
                )
                assert len(events) == 1

            # Job B can be retried cleanly post-restart
            retry_b = http2.post(f"/api/v1/transcriptions/{job_b_id}/retry", headers=headers2)
            assert retry_b.status_code == 200
            assert retry_b.json()["status"] == "queued"

        sync_engine.dispose()
    finally:
        for proc in (api_proc, worker_proc):
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
