"""Application configuration loaded from environment variables and .env."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Runtime settings for Whisper Studio backend and MLX Whisper engine."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Whisper Studio"
    app_env: str = "development"
    debug: bool = False
    log_level: str = "INFO"

    # Apple Silicon MLX Whisper Engine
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

    # Media Processing
    ffmpeg_path: str = "/opt/homebrew/bin/ffmpeg"
    ffprobe_path: str = "/opt/homebrew/bin/ffprobe"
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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
