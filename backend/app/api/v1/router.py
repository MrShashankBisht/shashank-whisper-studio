"""API v1 router aggregating all domain endpoints."""

from fastapi import APIRouter

from backend.app.api.v1 import (
    auth,
    exports,
    files,
    health,
    projects,
    segments,
    transcriptions,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(projects.router)
api_v1_router.include_router(files.router)
api_v1_router.include_router(transcriptions.router)
api_v1_router.include_router(segments.router)
api_v1_router.include_router(exports.router)
