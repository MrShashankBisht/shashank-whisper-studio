"""Celery MLX transcription tasks, heartbeat thread, and stale job recovery."""

from __future__ import annotations

import logging
import os
import socket
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import psutil
from celery.signals import worker_ready, worker_shutdown
from sqlalchemy import select

from backend.app.core.config import get_settings
from backend.app.core.database import sync_session_scope
from backend.app.models.media import MediaFile
from backend.app.models.system import SystemEvent, WorkerStatus
from backend.app.models.transcription import TranscriptionJob
from backend.app.services.events import publish_job_event_sync
from backend.app.services.file_registry import resolve_safe_storage_path
from backend.app.services.media_processor import MediaProcessor
from backend.app.services.timestamp_alignment import persist_transcription_result
from backend.app.services.transcription_engine import TranscriptionEngine
from backend.app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_heartbeat_stop = threading.Event()
_heartbeat_thread: Optional[threading.Thread] = None
_active_job_id_lock = threading.Lock()
_active_job_id: Optional[uuid.UUID] = None
_worker_hostname = socket.gethostname()
_worker_name = f"whisper-worker@{_worker_hostname}"


def _set_active_job(job_id: Optional[uuid.UUID]) -> None:
    global _active_job_id
    with _active_job_id_lock:
        _active_job_id = job_id


def _get_active_job() -> Optional[uuid.UUID]:
    with _active_job_id_lock:
        return _active_job_id


def recover_stale_jobs() -> int:
    """Detect orphaned processing/aligning jobs past STALE_JOB_TIMEOUT_SEC and mark failed."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=settings.stale_job_timeout_sec)
    recovered = 0

    try:
        with sync_session_scope() as db:
            stale_jobs = (
                db.execute(
                    select(TranscriptionJob).where(
                        TranscriptionJob.status.in_(["processing", "aligning"]),
                        TranscriptionJob.deleted_at.is_(None),
                    )
                )
                .scalars()
                .all()
            )
            for job in stale_jobs:
                ref_time = job.last_heartbeat_at or job.started_at or job.updated_at
                if ref_time is not None and ref_time.tzinfo is None:
                    ref_time = ref_time.replace(tzinfo=timezone.utc)
                if ref_time is None or ref_time <= cutoff or job.worker_name == _worker_name:
                    job.status = "failed"
                    job.stage = "stale_recovered"
                    job.error_message = (
                        "Job interrupted by worker restart or exceeded stale heartbeat timeout."
                    )
                    job.completed_at = now
                    db.add(
                        SystemEvent(
                            event_type="stale_job_recovered",
                            severity="warning",
                            source=_worker_name,
                            job_id=job.id,
                            media_file_id=job.media_file_id,
                            message=f"Recovered stale transcription job {job.id}.",
                            payload_json={"previous_worker": job.worker_name},
                        )
                    )
                    recovered += 1
                    publish_job_event_sync(
                        job_id=job.id,
                        status="failed",
                        stage="stale_recovered",
                        progress_pct=job.progress_pct,
                        message=job.error_message,
                    )
    except Exception as exc:
        logger.warning("Failed during stale job recovery: %s", exc)
    return recovered


def _upsert_worker_status(*, status: str) -> None:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    proc = psutil.Process()
    rss_mb = round(proc.memory_info().rss / (1024.0 * 1024.0), 2)
    cpu_pct = round(proc.cpu_percent(interval=None), 2)
    engine = TranscriptionEngine.get_instance(settings=settings)
    active_job = _get_active_job()

    try:
        with sync_session_scope() as db:
            row = (
                db.execute(
                    select(WorkerStatus).where(WorkerStatus.worker_name == _worker_name)
                )
                .scalar_one_or_none()
            )
            if row is None:
                row = WorkerStatus(
                    worker_name=_worker_name,
                    hostname=_worker_hostname,
                    pid=os.getpid(),
                    pool_type=settings.celery_worker_pool,
                    concurrency=settings.celery_worker_concurrency,
                    status=status,
                    current_job_id=active_job,
                    loaded_model_id=engine.loaded_model_id,
                    device=engine.active_device,
                    rss_mb=rss_mb,
                    cpu_percent=cpu_pct,
                    last_heartbeat_at=now,
                )
                db.add(row)
            else:
                row.hostname = _worker_hostname
                row.pid = os.getpid()
                row.pool_type = settings.celery_worker_pool
                row.concurrency = settings.celery_worker_concurrency
                row.status = status
                row.current_job_id = active_job
                row.loaded_model_id = engine.loaded_model_id
                row.device = engine.active_device
                row.rss_mb = rss_mb
                row.cpu_percent = cpu_pct
                row.last_heartbeat_at = now

            if active_job is not None:
                job_row = db.get(TranscriptionJob, active_job)
                if job_row is not None and job_row.status in {"processing", "aligning"}:
                    job_row.last_heartbeat_at = now
    except Exception as exc:
        logger.debug("Worker heartbeat update failed: %s", exc)


def _heartbeat_loop() -> None:
    settings = get_settings()
    interval = max(2, settings.worker_heartbeat_interval_sec)
    while not _heartbeat_stop.is_set():
        status = "busy" if _get_active_job() is not None else "online"
        _upsert_worker_status(status=status)
        _heartbeat_stop.wait(timeout=interval)


@worker_ready.connect
def on_worker_ready(sender=None, **kwargs) -> None:
    """Register worker online status, recover stale jobs, and start heartbeat loop."""
    global _worker_name, _heartbeat_thread
    if sender is not None and getattr(sender, "hostname", None):
        _worker_name = str(sender.hostname)
    _heartbeat_stop.clear()
    recover_stale_jobs()
    _upsert_worker_status(status="online")
    if _heartbeat_thread is None or not _heartbeat_thread.is_alive():
        _heartbeat_thread = threading.Thread(
            target=_heartbeat_loop,
            name="whisper-worker-heartbeat",
            daemon=True,
        )
        _heartbeat_thread.start()


@worker_shutdown.connect
def on_worker_shutdown(**kwargs) -> None:
    """Stop heartbeat loop and mark worker offline cleanly."""
    _heartbeat_stop.set()
    if _heartbeat_thread is not None and _heartbeat_thread.is_alive():
        _heartbeat_thread.join(timeout=3.0)
    _set_active_job(None)
    _upsert_worker_status(status="offline")


@celery_app.task(
    bind=True,
    name="whisper_studio.transcribe_media",
    acks_late=True,
)
def transcribe_media_task(self, job_id_str: str) -> dict:
    """Execute MLX Whisper transcription for a durable PostgreSQL TranscriptionJob."""
    settings = get_settings()
    job_id = uuid.UUID(job_id_str)
    _set_active_job(job_id)

    try:
        with sync_session_scope() as db:
            job = db.get(TranscriptionJob, job_id)
            if job is None or job.deleted_at is not None:
                logger.warning("Job %s not found or soft-deleted; skipping.", job_id)
                return {"job_id": job_id_str, "status": "missing"}
            if job.status == "cancelled":
                return {"job_id": job_id_str, "status": "cancelled"}

            media_file = db.get(MediaFile, job.media_file_id)
            if media_file is None or media_file.deleted_at is not None:
                job.status = "failed"
                job.stage = "failed"
                job.error_message = "Associated media file not found."
                job.completed_at = datetime.now(timezone.utc)
                publish_job_event_sync(
                    job_id=job.id,
                    status="failed",
                    stage="failed",
                    progress_pct=0.0,
                    message=job.error_message,
                )
                return {"job_id": job_id_str, "status": "failed"}

            now = datetime.now(timezone.utc)
            job.status = "processing"
            job.stage = "extracting_audio"
            job.progress_pct = 10.0
            job.started_at = now
            job.last_heartbeat_at = now
            job.worker_name = _worker_name
            job.attempt_count = (job.attempt_count or 0) + 1
            if job.queued_at is not None:
                q_at = (
                    job.queued_at
                    if job.queued_at.tzinfo is not None
                    else job.queued_at.replace(tzinfo=timezone.utc)
                )
                job.queue_wait_sec = round(max(0.0, (now - q_at).total_seconds()), 4)

            original_path: Path = resolve_safe_storage_path(
                media_file.storage_path, settings.storage_root
            )
            extracted_rel = media_file.extracted_audio_path
            extracted_abs = (
                resolve_safe_storage_path(extracted_rel, settings.storage_root)
                if extracted_rel
                else None
            )
            if extracted_abs is None or not extracted_abs.is_file():
                processor = MediaProcessor(settings=settings)
                extracted = processor.extract_audio(
                    original_path,
                    file_uuid=media_file.id,
                )
                media_file.extracted_audio_path = extracted.relative_path
                media_file.audio_stream_offset_sec = extracted.audio_stream_offset_sec
                if media_file.duration_sec is None and extracted.source_probe.duration_sec:
                    media_file.duration_sec = extracted.source_probe.duration_sec
                if media_file.fps is None and extracted.source_probe.fps:
                    media_file.fps = extracted.source_probe.fps
                if media_file.sample_rate is None and extracted.source_probe.sample_rate:
                    media_file.sample_rate = extracted.source_probe.sample_rate
                if media_file.channels is None and extracted.source_probe.channels:
                    media_file.channels = extracted.source_probe.channels
                audio_path = extracted.extracted_path
            else:
                audio_path = extracted_abs

            job.stage = "transcribing"
            job.progress_pct = 15.0
            model_id = job.model_id
            language_mode = job.language_mode
            initial_prompt = job.initial_prompt
            word_ts = job.word_timestamps_enabled
            cond_prev = job.condition_on_previous_text
            vad_enabled = job.vad_enabled

        publish_job_event_sync(
            job_id=job_id,
            status="processing",
            stage="transcribing",
            progress_pct=15.0,
            message=f"Transcribing with {model_id}",
        )
        _upsert_worker_status(status="busy")

        engine = TranscriptionEngine.get_instance(settings=settings)
        result = engine.transcribe(
            audio_path,
            model=model_id,
            language=language_mode,
            initial_prompt=initial_prompt,
            word_timestamps=word_ts,
            condition_on_previous_text=cond_prev,
            enable_vad=vad_enabled,
        )

        # Aligning / validating persistence stage
        with sync_session_scope() as db:
            job = db.get(TranscriptionJob, job_id)
            if job is None:
                return {"job_id": job_id_str, "status": "missing"}
            if job.status == "cancelled":
                return {"job_id": job_id_str, "status": "cancelled"}
            job.status = "aligning"
            job.stage = "persisting"
            job.progress_pct = 85.0
            job.last_heartbeat_at = datetime.now(timezone.utc)

        publish_job_event_sync(
            job_id=job_id,
            status="aligning",
            stage="persisting",
            progress_pct=85.0,
            message="Validating timestamp invariants and committing transcript",
        )

        # Atomic commit of result + segments + words + initial revision BEFORE completed status
        with sync_session_scope() as db:
            job = db.get(TranscriptionJob, job_id)
            media_file = db.get(MediaFile, job.media_file_id) if job else None
            if job is None or media_file is None:
                return {"job_id": job_id_str, "status": "missing"}
            if job.status == "cancelled":
                return {"job_id": job_id_str, "status": "cancelled"}

            persist_transcription_result(
                db,
                job=job,
                media_file=media_file,
                result=result,
                apply_timeline_offset=True,
            )

        publish_job_event_sync(
            job_id=job_id,
            status="completed",
            stage="completed",
            progress_pct=100.0,
            message="Transcription completed.",
            extra={
                "rtf": result.metrics.rtf,
                "processing_duration_sec": result.metrics.processing_duration_sec,
            },
        )
        return {"job_id": job_id_str, "status": "completed"}

    except Exception as exc:
        logger.exception("Transcription task failed for job %s", job_id_str)
        err_msg = f"{type(exc).__name__}: {exc}"
        try:
            with sync_session_scope() as db:
                job = db.get(TranscriptionJob, job_id)
                if job is not None and job.status != "cancelled":
                    job.status = "failed"
                    job.stage = "failed"
                    job.error_message = err_msg[:2000]
                    job.completed_at = datetime.now(timezone.utc)
                    db.add(
                        SystemEvent(
                            event_type="transcription_failed",
                            severity="error",
                            source=_worker_name,
                            job_id=job.id,
                            media_file_id=job.media_file_id,
                            message=f"Job {job.id} failed: {err_msg[:500]}",
                            payload_json={"exception": type(exc).__name__},
                        )
                    )
        except Exception:
            logger.exception("Failed recording failure state for job %s", job_id_str)

        publish_job_event_sync(
            job_id=job_id,
            status="failed",
            stage="failed",
            progress_pct=0.0,
            message=err_msg[:500],
        )
        raise
    finally:
        _set_active_job(None)
        _upsert_worker_status(status="online")
