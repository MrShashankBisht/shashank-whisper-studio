"""Application configuration loaded from environment variables and .env."""

import shutil
import sys
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _default_binary(name: str) -> str:
    """Resolve media binary path cross-platform (PATH first, then Homebrew on macOS)."""
    found = shutil.which(name)
    if found:
        return found
    if sys.platform == "darwin":
        homebrew = Path(f"/opt/homebrew/bin/{name}")
        if homebrew.is_file():
            return str(homebrew)
    return name


class Settings(BaseSettings):
    """Runtime settings for Whisper Studio backend, API, worker, and transcription engine."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "shashank-whisper-studio"
    app_env: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    root_path: str = ""
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    frontend_url: str = "http://localhost:5173"
    cors_origins: List[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # PostgreSQL (Docker mapped to host port 5433 to avoid local 5432 conflict)
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5433
    postgres_db: str = "whisper_studio"
    postgres_user: str = "whisper_studio"
    postgres_password: str = "change_me_postgres_password"
    database_url: str = (
        "postgresql+asyncpg://whisper_studio:change_me_postgres_password@127.0.0.1:5433/whisper_studio"
    )
    database_url_sync: str = (
        "postgresql+psycopg://whisper_studio:change_me_postgres_password@127.0.0.1:5433/whisper_studio"
    )

    # Redis & Celery
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_db: int = 0
    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_broker_url: str = "redis://127.0.0.1:6379/0"
    celery_result_backend: str = "redis://127.0.0.1:6379/1"
    celery_worker_pool: str = "solo"
    celery_worker_concurrency: int = 1
    celery_task_acks_late: bool = True
    worker_heartbeat_interval_sec: int = 10
    stale_job_timeout_sec: int = 1800

    # Cross-Platform Whisper Engine (auto | mlx | faster-whisper)
    whisper_engine: str = "auto"
    faster_whisper_device: str = "auto"
    faster_whisper_compute_type: str = "auto"
    faster_whisper_cpu_threads: int = 4
    faster_whisper_beam_size: int = 5

    # Model selection & cache (canonical IDs work across MLX and Faster-Whisper)
    mlx_default_model: str = "mlx-community/whisper-large-v3-turbo"
    mlx_allowed_models: List[str] = Field(
        default_factory=lambda: [
            "mlx-community/whisper-small",
            "mlx-community/whisper-medium",
            "mlx-community/whisper-large-v3",
            "mlx-community/whisper-large-v3-turbo",
        ]
    )
    mlx_model_cache_dir: Path = PROJECT_ROOT / "storage" / "temporary" / "hf_cache"
    default_language: str = "auto"
    enable_word_timestamps: bool = True
    condition_on_previous_text: bool = False
    enable_vad: bool = True
    allow_cpu_fallback: bool = True

    # Media Processing (cross-platform PATH resolution)
    ffmpeg_path: str = Field(default_factory=lambda: _default_binary("ffmpeg"))
    ffprobe_path: str = Field(default_factory=lambda: _default_binary("ffprobe"))
    audio_sample_rate: int = 16000
    audio_channels: int = 1

    # Storage Paths
    storage_root: Path = PROJECT_ROOT / "storage"
    storage_originals_dir: Path = PROJECT_ROOT / "storage" / "originals"
    storage_extracted_audio_dir: Path = PROJECT_ROOT / "storage" / "extracted_audio"
    storage_transcripts_dir: Path = PROJECT_ROOT / "storage" / "transcripts"
    storage_exports_dir: Path = PROJECT_ROOT / "storage" / "exports"
    storage_temporary_dir: Path = PROJECT_ROOT / "storage" / "temporary"
    storage_logs_dir: Path = PROJECT_ROOT / "storage" / "logs"

    # Upload Limits & Retention
    max_upload_size_mb: int = 2048
    upload_chunk_size_bytes: int = 1048576
    allowed_media_extensions: List[str] = Field(
        default_factory=lambda: [
            ".mp3",
            ".wav",
            ".m4a",
            ".flac",
            ".ogg",
            ".aac",
            ".mp4",
            ".mov",
            ".mkv",
            ".webm",
        ]
    )
    temp_retention_hours: int = 24

    # Security, JWT & API Keys
    jwt_secret_key: str = "change_me_generate_at_least_32_random_bytes"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60
    jwt_refresh_token_expire_days: int = 7
    weshot_jwt_secret: str = ""
    weshot_jwt_issuer: str = ""
    api_key_hash_secret: str = "change_me_api_key_hmac_secret"
    api_key_prefix: str = "ws_live_"
    rate_limit_requests_per_minute: int = 120

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @field_validator(
        "mlx_model_cache_dir",
        "storage_root",
        "storage_originals_dir",
        "storage_extracted_audio_dir",
        "storage_transcripts_dir",
        "storage_exports_dir",
        "storage_temporary_dir",
        "storage_logs_dir",
        mode="before",
    )
    @classmethod
    def _resolve_relative_path(cls, value: str | Path) -> Path:
        path = Path(value)
        if not path.is_absolute():
            return (PROJECT_ROOT / path).resolve()
        return path

    def ensure_storage_dirs(self) -> None:
        """Create required runtime storage directories if absent."""
        for directory in (
            self.storage_root,
            self.storage_originals_dir,
            self.storage_extracted_audio_dir,
            self.storage_transcripts_dir,
            self.storage_exports_dir,
            self.storage_temporary_dir,
            self.storage_logs_dir,
            self.mlx_model_cache_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
