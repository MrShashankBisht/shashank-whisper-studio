"""Whisper Studio FastAPI application entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import get_settings
from backend.app.core.database import dispose_engines, get_async_session_factory
from backend.app.middleware.security import SecurityAndRateLimitMiddleware
from backend.app.models.system import ModelRegistry

logger = logging.getLogger(__name__)


async def _seed_model_registry() -> None:
    """Ensure configured Whisper models exist in model_registry."""
    settings = get_settings()
    factory = get_async_session_factory()
    async with factory() as db:
        try:
            existing_ids = set(
                (await db.execute(select(ModelRegistry.model_id))).scalars().all()
            )
            added = False
            engine_label = (
                "faster-whisper"
                if settings.whisper_engine == "faster-whisper"
                else "mlx-whisper"
            )
            for model_id in settings.mlx_allowed_models:
                if model_id in existing_ids:
                    continue
                display = model_id.split("/")[-1]
                db.add(
                    ModelRegistry(
                        model_id=model_id,
                        display_name=display,
                        engine=engine_label,
                        is_enabled=True,
                        is_default=(model_id == settings.mlx_default_model),
                        is_downloaded=False,
                        supported_languages_json=["auto", "en", "hi", "hinglish"],
                    )
                )
                added = True
            if added:
                await db.commit()
        except Exception as exc:
            await db.rollback()
            logger.debug("Skipping model_registry seed (DB not migrated yet?): %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_storage_dirs()
    await _seed_model_registry()
    yield
    await dispose_engines()


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Self-hosted cross-platform Whisper transcription (MLX / Faster-Whisper CUDA) and media intelligence API.",
        openapi_url=f"{settings.api_v1_prefix}/openapi.json",
        docs_url=f"{settings.api_v1_prefix}/docs",
        redoc_url=f"{settings.api_v1_prefix}/redoc",
        root_path=settings.root_path,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(SecurityAndRateLimitMiddleware)
    application.include_router(api_v1_router, prefix=settings.api_v1_prefix)
    return application


app = create_app()
