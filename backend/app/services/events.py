"""Redis Pub/Sub publisher and async SSE event stream helper."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import redis
import redis.asyncio as aioredis

from backend.app.core.config import get_settings

logger = logging.getLogger(__name__)


def job_channel_name(job_id: uuid.UUID | str) -> str:
    """Return Redis Pub/Sub channel name for a transcription job."""
    return f"whisper:job:{job_id}"


def publish_job_event_sync(
    *,
    job_id: uuid.UUID | str,
    status: str,
    stage: str,
    progress_pct: float,
    message: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """Publish a job progress/state transition event from sync contexts (Celery)."""
    settings = get_settings()
    payload: Dict[str, Any] = {
        "job_id": str(job_id),
        "status": status,
        "stage": stage,
        "progress_pct": round(float(progress_pct), 2),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if message:
        payload["message"] = message
    if extra:
        payload["extra"] = extra

    client = None
    try:
        client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
        client.publish(job_channel_name(job_id), json.dumps(payload))
    except Exception as exc:
        logger.debug("Redis publish failed for job %s: %s", job_id, exc)
    finally:
        if client is not None:
            client.close()


async def publish_job_event_async(
    *,
    job_id: uuid.UUID | str,
    status: str,
    stage: str,
    progress_pct: float,
    message: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """Publish a job progress/state transition event from async FastAPI handlers."""
    settings = get_settings()
    payload: Dict[str, Any] = {
        "job_id": str(job_id),
        "status": status,
        "stage": stage,
        "progress_pct": round(float(progress_pct), 2),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if message:
        payload["message"] = message
    if extra:
        payload["extra"] = extra

    client = aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        await client.publish(job_channel_name(job_id), json.dumps(payload))
    except Exception as exc:
        logger.debug("Async Redis publish failed for job %s: %s", job_id, exc)
    finally:
        await client.aclose()
