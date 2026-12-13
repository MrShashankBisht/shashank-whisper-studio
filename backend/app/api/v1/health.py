"""Liveness, readiness, and honest system telemetry endpoints (/api/v1/health)."""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import psutil
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import Settings, get_settings
from backend.app.core.database import get_db
from backend.app.models.system import WorkerStatus

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def liveness(settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    """Fast process liveness check."""
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/ready")
async def readiness(
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Dict[str, Any]:
    """Readiness probe verifying PostgreSQL, Redis, storage, and worker heartbeats."""
    checks: Dict[str, Any] = {
        "postgres": {"status": "down"},
        "redis": {"status": "down"},
        "storage": {"status": "down"},
        "workers": {"online": 0, "details": []},
    }
    healthy = True

    # PostgreSQL check
    try:
        await db.execute(text("SELECT 1"))
        checks["postgres"] = {"status": "ok"}
    except Exception as exc:
        healthy = False
        logger.warning("PostgreSQL readiness check failed: %s", exc)
        checks["postgres"] = {"status": "error", "detail": "PostgreSQL connection unavailable."}

    # Redis check
    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        pong = await redis_client.ping()
        checks["redis"] = {"status": "ok" if pong else "error"}
        if not pong:
            healthy = False
    except Exception as exc:
        healthy = False
        logger.warning("Redis readiness check failed: %s", exc)
        checks["redis"] = {"status": "error", "detail": "Redis broker unavailable."}
    finally:
        await redis_client.aclose()

    # Storage writability check
    try:
        settings.ensure_storage_dirs()
        checks["storage"] = {"status": "ok", "root": "./storage"}
    except Exception as exc:
        healthy = False
        logger.warning("Storage readiness check failed: %s", exc)
        checks["storage"] = {"status": "error", "detail": "Storage directory check failed."}

    # Worker heartbeat visibility (informational unless DB down)
    if checks["postgres"]["status"] == "ok":
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(
                seconds=max(30, settings.worker_heartbeat_interval_sec * 4)
            )
            workers = (
                await db.execute(
                    select(WorkerStatus).where(WorkerStatus.deleted_at.is_(None))
                )
            ).scalars().all()
            online_count = 0
            worker_items = []
            for w in workers:
                hb = (
                    w.last_heartbeat_at
                    if w.last_heartbeat_at.tzinfo is not None
                    else w.last_heartbeat_at.replace(tzinfo=timezone.utc)
                )
                is_fresh = hb >= cutoff and w.status in {"online", "busy"}
                if is_fresh:
                    online_count += 1
                worker_items.append(
                    {
                        "worker_name": w.worker_name,
                        "status": w.status if is_fresh else "stale",
                        "pool_type": w.pool_type,
                        "concurrency": w.concurrency,
                        "loaded_model_id": w.loaded_model_id,
                        "last_heartbeat_at": hb.isoformat(),
                    }
                )
            checks["workers"] = {"online": online_count, "details": worker_items}
        except Exception as exc:
            logger.warning("Worker heartbeat query failed: %s", exc)
            checks["workers"] = {"online": 0, "error": "Worker status query failed."}

    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if healthy else "degraded",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "checks": checks,
    }


@router.get("/system")
async def system_metrics(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Dict[str, Any]:
    """Return real measured host RAM, CPU, disk usage, and worker state (never fabricated)."""
    vm = psutil.virtual_memory()
    disk = shutil.disk_usage(settings.storage_root)
    proc = psutil.Process()

    workers = (
        await db.execute(
            select(WorkerStatus)
            .where(WorkerStatus.deleted_at.is_(None))
            .order_by(WorkerStatus.last_heartbeat_at.desc())
        )
    ).scalars().all()

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "host": {
            "cpu_percent": psutil.cpu_percent(interval=0.1),
            "cpu_count_logical": psutil.cpu_count(logical=True),
            "memory_total_mb": round(vm.total / (1024 * 1024), 2),
            "memory_available_mb": round(vm.available / (1024 * 1024), 2),
            "memory_used_percent": vm.percent,
            "gpu_utilization_percent": "Unavailable",
            "gpu_temperature_c": "Unavailable",
        },
        "api_process": {
            "pid": proc.pid,
            "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
        },
        "storage": {
            "path": "./storage",
            "total_gb": round(disk.total / (1024 ** 3), 2),
            "used_gb": round(disk.used / (1024 ** 3), 2),
            "free_gb": round(disk.free / (1024 ** 3), 2),
        },
        "workers": [
            {
                "worker_name": w.worker_name,
                "status": w.status,
                "pool_type": w.pool_type,
                "concurrency": w.concurrency,
                "loaded_model_id": w.loaded_model_id,
                "device": w.device,
                "rss_mb": w.rss_mb,
                "cpu_percent": w.cpu_percent,
                "current_job_id": str(w.current_job_id) if w.current_job_id else None,
                "last_heartbeat_at": w.last_heartbeat_at.isoformat(),
            }
            for w in workers
        ],
    }
