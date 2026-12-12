"""Celery application configured for single-model native macOS MLX execution."""

from __future__ import annotations

from celery import Celery

from backend.app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "whisper_studio",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["backend.app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=settings.celery_task_acks_late,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    worker_pool=settings.celery_worker_pool,
    worker_concurrency=settings.celery_worker_concurrency,
    broker_connection_retry_on_startup=True,
    task_track_started=True,
)
