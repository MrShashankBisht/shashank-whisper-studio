"""Phase 6 end-to-end API integration tests (Auth, SHA-256 Uploads, Jobs/SSE, Non-Destructive Edits, Exports)."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import Settings, get_settings
from backend.app.core.database import Base, get_db
from backend.app.main import app
from backend.app.models.media import MediaFile
from backend.app.models.transcription import TranscriptionJob, TranscriptSegmentRecord
from backend.app.services.timestamp_alignment import persist_transcription_result
from backend.app.services.transcription_engine import (
    TranscriptSegment,
    TranscriptionMetrics,
    TranscriptionResult,
    WordTimestamp,
)


class _AsyncSessionAdapter:
    """Minimal AsyncSession-compatible adapter over a sync SQLAlchemy Session for TestClient."""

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


def _build_temp_settings(tmp_path: Path) -> Settings:
    return Settings(
        storage_root=tmp_path,
        storage_originals_dir=tmp_path / "originals",
        storage_extracted_audio_dir=tmp_path / "extracted_audio",
        storage_transcripts_dir=tmp_path / "transcripts",
        storage_exports_dir=tmp_path / "exports",
        storage_temporary_dir=tmp_path / "temporary",
        storage_logs_dir=tmp_path / "logs",
        mlx_model_cache_dir=tmp_path / "temporary" / "hf_cache",
        rate_limit_requests_per_minute=1000,
    )


def _generate_test_media(ffmpeg_bin: str, out_dir: Path) -> dict[str, tuple[Path, str]]:
    """Generate real valid WAV, MP3, M4A, and MP4 files via FFmpeg."""
    wav_path = out_dir / "sample.wav"
    mp3_path = out_dir / "sample.mp3"
    m4a_path = out_dir / "sample.m4a"
    mp4_path = out_dir / "sample.mp4"

    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=16000:duration=1.6",
            str(wav_path),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [ffmpeg_bin, "-y", "-i", str(wav_path), "-c:a", "libmp3lame", "-b:a", "128k", str(mp3_path)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [ffmpeg_bin, "-y", "-i", str(wav_path), "-c:a", "aac", "-b:a", "128k", str(m4a_path)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=160x120:r=30:d=1.6",
            "-i",
            str(wav_path),
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            "-shortest",
            str(mp4_path),
        ],
        check=True,
        capture_output=True,
    )

    return {
        "wav": (wav_path, "audio/wav"),
        "mp3": (mp3_path, "audio/mpeg"),
        "m4a": (m4a_path, "audio/mp4"),
        "mp4": (mp4_path, "video/mp4"),
    }


@pytest.mark.skipif(not _ffmpeg_available(), reason="FFmpeg binary required")
def test_phase6_end_to_end_api_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    storage_dir = tmp_path / "storage"
    media_dir = tmp_path / "fixtures"
    media_dir.mkdir(parents=True, exist_ok=True)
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

    # Stub Celery task dispatch and Redis event publishing so E2E runs without Docker daemon
    dispatched_jobs: list[str] = []

    async def _noop_async_event(**kwargs):
        return None

    monkeypatch.setattr(
        "backend.app.api.v1.transcriptions.transcribe_media_task.delay",
        lambda job_id_str: dispatched_jobs.append(job_id_str) or SimpleNamespace(id=f"celery-{job_id_str}"),
    )
    monkeypatch.setattr(
        "backend.app.api.v1.transcriptions.publish_job_event_async",
        _noop_async_event,
    )

    try:
        with TestClient(app) as client:
            # 1. Register + Login + Refresh + API Key auth
            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "email": "e2e@example.com",
                    "username": "e2e_user",
                    "password": "StrongPassword123!",
                    "full_name": "E2E Tester",
                },
            )
            assert reg.status_code == 201, reg.text
            login_res = client.post(
                "/api/v1/auth/login",
                json={"username_or_email": "e2e@example.com", "password": "StrongPassword123!"},
            )
            assert login_res.status_code == 200, login_res.text
            reg_data = login_res.json()
            access_token = reg_data["access_token"]
            refresh_token = reg_data["refresh_token"]

            refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
            assert refreshed.status_code == 200
            access_token = refreshed.json()["access_token"]
            jwt_headers = {"Authorization": f"Bearer {access_token}"}

            key_res = client.post(
                "/api/v1/auth/api-keys",
                headers=jwt_headers,
                json={"name": "e2e-cli-key", "scopes": ["read", "write"], "expires_in_days": 30},
            )
            assert key_res.status_code == 201
            raw_api_key = key_res.json()["raw_key"]
            assert raw_api_key.startswith(settings.api_key_prefix)

            me_via_key = client.get("/api/v1/auth/me", headers={"X-API-Key": raw_api_key})
            assert me_via_key.status_code == 200
            assert me_via_key.json()["username"] == "e2e_user"

            # 2. Upload MP3, WAV, M4A, MP4 and verify SHA-256 registry + duplicate detection + integrity
            media_assets = _generate_test_media(settings.ffmpeg_path, media_dir)
            uploaded_ids: dict[str, str] = {}
            for kind, (path, mime) in media_assets.items():
                raw_bytes = path.read_bytes()
                expected_sha = hashlib.sha256(raw_bytes).hexdigest()
                with path.open("rb") as fh:
                    up = client.post(
                        "/api/v1/files/upload",
                        headers=jwt_headers,
                        files={"file": (path.name, fh, mime)},
                    )
                assert up.status_code == 201, up.text
                body = up.json()
                assert body["is_duplicate"] is False
                assert body["media_file"]["sha256_hash"] == expected_sha
                assert body["integrity_record"]["verification_status"] == "verified"
                uploaded_ids[kind] = body["media_file"]["id"]

                # Re-verify integrity on disk
                verify_res = client.post(
                    f"/api/v1/files/{uploaded_ids[kind]}/verify",
                    headers=jwt_headers,
                )
                assert verify_res.status_code == 200
                assert verify_res.json()["verification_status"] == "verified"

                # Download original and confirm byte-for-byte match
                dl_res = client.get(
                    f"/api/v1/files/{uploaded_ids[kind]}/download",
                    headers=jwt_headers,
                )
                assert dl_res.status_code == 200
                assert hashlib.sha256(dl_res.content).hexdigest() == expected_sha

            # Duplicate upload must preserve distinct UUID while flagging duplicate_of_id
            mp4_path, mp4_mime = media_assets["mp4"]
            with mp4_path.open("rb") as fh:
                dup_up = client.post(
                    "/api/v1/files/upload",
                    headers=jwt_headers,
                    files={"file": ("copy_of_sample.mp4", fh, mp4_mime)},
                )
            assert dup_up.status_code == 201
            assert dup_up.json()["is_duplicate"] is True
            assert dup_up.json()["duplicate_of_id"] == uploaded_ids["mp4"]
            assert dup_up.json()["media_file"]["id"] != uploaded_ids["mp4"]

            # 3. Create transcription job with Idempotency-Key
            idem_key = "phase6-e2e-idem-001"
            job_res = client.post(
                "/api/v1/transcriptions",
                headers={**jwt_headers, "Idempotency-Key": idem_key},
                json={
                    "media_file_id": uploaded_ids["mp4"],
                    "model_id": "mlx-community/whisper-large-v3-turbo",
                    "language_mode": "hinglish",
                    "word_timestamps_enabled": True,
                },
            )
            assert job_res.status_code == 201, job_res.text
            job_id = job_res.json()["id"]
            assert job_res.json()["status"] == "queued"
            assert dispatched_jobs == [job_id]

            # Idempotent retry returns the same job without re-dispatching
            job_retry = client.post(
                "/api/v1/transcriptions",
                headers={**jwt_headers, "Idempotency-Key": idem_key},
                json={"media_file_id": uploaded_ids["mp4"]},
            )
            assert job_retry.status_code == 201
            assert job_retry.json()["id"] == job_id
            assert len(dispatched_jobs) == 1

            # Simulate worker execution: processing -> aligning -> completed via persist_transcription_result
            with SessionLocal() as sync_db:
                job_row = sync_db.get(TranscriptionJob, uuid.UUID(job_id))
                media_row = sync_db.get(MediaFile, uuid.UUID(uploaded_ids["mp4"]))
                assert job_row is not None and media_row is not None
                job_row.status = "processing"
                job_row.stage = "transcribing"
                job_row.progress_pct = 50.0
                sync_db.flush()

                job_row.status = "aligning"
                job_row.stage = "persisting"
                job_row.progress_pct = 85.0
                sync_db.flush()

                transcription = TranscriptionResult(
                    text="Namaste Whisper Studio.",
                    language_mode="hinglish",
                    detected_language="en",
                    word_timestamps_enabled=True,
                    segments=[
                        TranscriptSegment(
                            index=0,
                            start=0.0,
                            end=1.4,
                            text="Namaste Whisper Studio.",
                            words=[
                                WordTimestamp(word="Namaste", start=0.0, end=0.45, probability=0.95),
                                WordTimestamp(word="Whisper", start=0.45, end=0.95, probability=0.97),
                                WordTimestamp(word="Studio.", start=0.95, end=1.4, probability=0.96),
                            ],
                        )
                    ],
                    vad_segments=[],
                    metrics=TranscriptionMetrics(
                        model_id="mlx-community/whisper-large-v3-turbo",
                        device="gpu",
                        fallback_used=False,
                        model_load_time_sec=0.5,
                        audio_duration_sec=1.6,
                        vad_duration_sec=0.01,
                        speech_duration_sec=1.4,
                        processing_duration_sec=0.2,
                        rtf=8.0,
                        peak_rss_mb=500.0,
                        mlx_peak_memory_mb=1000.0,
                        cpu_percent=10.0,
                    ),
                )
                result_row = persist_transcription_result(
                    sync_db,
                    job=job_row,
                    media_file=media_row,
                    result=transcription,
                    apply_timeline_offset=True,
                )
                sync_db.commit()
                result_id = str(result_row.id)

            # SSE endpoint streams status snapshot cleanly for completed job
            with client.stream("GET", f"/api/v1/transcriptions/{job_id}/events", headers=jwt_headers) as sse:
                assert sse.status_code == 200
                body_text = "".join(sse.iter_text())
                assert "event: status" in body_text
                assert '"status": "completed"' in body_text

            # 4. Non-destructive segment edit & overlay creation
            segs_res = client.get(f"/api/v1/segments/by-result/{result_id}", headers=jwt_headers)
            assert segs_res.status_code == 200
            seg_items = segs_res.json()["items"]
            assert len(seg_items) == 1
            seg_id = seg_items[0]["id"]
            assert len(seg_items[0]["words"]) == 3

            patch_res = client.patch(
                f"/api/v1/segments/{seg_id}",
                headers=jwt_headers,
                json={"text": "Namaste Whisper Studio v1", "summary": "Corrected title case"},
            )
            assert patch_res.status_code == 200
            patched = patch_res.json()
            assert patched["text"] == "Namaste Whisper Studio v1"
            assert patched["original_text"] == "Namaste Whisper Studio."
            assert patched["is_edited"] is True

            ov_res = client.post(
                "/api/v1/segments/overlays",
                headers=jwt_headers,
                json={
                    "result_id": result_id,
                    "overlay_type": "karaoke",
                    "text": "Namaste Whisper Studio v1",
                    "start_sec": 0.0,
                    "end_sec": 1.4,
                    "track_index": 0,
                    "is_enabled": True,
                    "style_json": {"preset": "karaoke_default"},
                },
            )
            assert ov_res.status_code == 201

            revs_res = client.get(f"/api/v1/segments/revisions/by-result/{result_id}", headers=jwt_headers)
            assert revs_res.status_code == 200
            assert len(revs_res.json()) >= 3  # initial + segment edit + overlay

            # 5. Export SRT, VTT, and Timeline JSON
            for fmt in ("srt", "vtt", "timeline_json"):
                exp_res = client.post(
                    "/api/v1/exports",
                    headers=jwt_headers,
                    json={
                        "result_id": result_id,
                        "format": fmt,
                        "options_json": {"include_overlay_modes": ["sentence", "word", "karaoke"]}
                        if fmt == "timeline_json"
                        else {},
                    },
                )
                assert exp_res.status_code == 201, exp_res.text
                exp_rec = exp_res.json()
                dl_exp = client.get(f"/api/v1/exports/{exp_rec['id']}/download", headers=jwt_headers)
                assert dl_exp.status_code == 200
                assert hashlib.sha256(dl_exp.content).hexdigest() == exp_rec["sha256_hash"]

                if fmt == "srt":
                    assert "Namaste Whisper Studio v1" in dl_exp.text
                elif fmt == "vtt":
                    assert dl_exp.text.startswith("WEBVTT")
                    assert "Namaste Whisper Studio v1" in dl_exp.text
                elif fmt == "timeline_json":
                    tl = json.loads(dl_exp.text)
                    assert tl["schema_version"] == "1.0.0"
                    assert tl["export_type"] == "editing_timeline"
                    assert len(tl["overlays"]) >= 1
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
