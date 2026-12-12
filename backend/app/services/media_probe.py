"""Lightweight FFprobe wrapper for extracting media metadata safely."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from backend.app.core.config import Settings, get_settings


@dataclass
class ProbedMediaInfo:
    """Measured container and stream metadata from FFprobe."""

    duration_sec: Optional[float] = None
    sample_rate: Optional[int] = None
    channels: Optional[int] = None
    fps: Optional[float] = None
    audio_stream_offset_sec: float = 0.0
    video_stream_offset_sec: float = 0.0
    media_kind: str = "audio"
    audio_codec: Optional[str] = None
    video_codec: Optional[str] = None
    raw_metadata: Dict[str, Any] | None = None


def _parse_fps(rate_str: Optional[str]) -> Optional[float]:
    if not rate_str or rate_str in {"0/0", "N/A"}:
        return None
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
            if den > 0:
                return round(num / den, 4)
        except ValueError:
            return None
    try:
        val = float(rate_str)
        return round(val, 4) if val > 0 else None
    except ValueError:
        return None


def probe_media_file(
    file_path: Path,
    *,
    settings: Optional[Settings] = None,
) -> ProbedMediaInfo:
    """Inspect a media file using FFprobe without mutating the source file."""
    cfg = settings or get_settings()
    cmd = [
        cfg.ffprobe_path,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(file_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except Exception:
        return ProbedMediaInfo()

    if proc.returncode != 0 or not proc.stdout.strip():
        return ProbedMediaInfo()

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return ProbedMediaInfo()

    fmt = payload.get("format") or {}
    streams = payload.get("streams") or []

    duration_sec: Optional[float] = None
    if fmt.get("duration") is not None:
        try:
            duration_sec = round(float(fmt["duration"]), 4)
        except (TypeError, ValueError):
            duration_sec = None

    sample_rate: Optional[int] = None
    channels: Optional[int] = None
    fps: Optional[float] = None
    audio_start_time: Optional[float] = None
    video_start_time: Optional[float] = None
    audio_codec: Optional[str] = None
    video_codec: Optional[str] = None
    has_video = False
    has_audio = False

    for stream in streams:
        codec_type = stream.get("codec_type")
        if codec_type == "audio" and not has_audio:
            has_audio = True
            audio_codec = stream.get("codec_name")
            if stream.get("sample_rate"):
                try:
                    sample_rate = int(stream["sample_rate"])
                except (TypeError, ValueError):
                    pass
            if stream.get("channels"):
                try:
                    channels = int(stream["channels"])
                except (TypeError, ValueError):
                    pass
            if stream.get("start_time") is not None:
                try:
                    audio_start_time = round(float(stream["start_time"]), 6)
                except (TypeError, ValueError):
                    audio_start_time = None
            if duration_sec is None and stream.get("duration") is not None:
                try:
                    duration_sec = round(float(stream["duration"]), 4)
                except (TypeError, ValueError):
                    pass
        elif codec_type == "video" and not has_video:
            # Ignore attached album art MJPEG/PNG cover streams if audio-only container
            disp = stream.get("disposition") or {}
            if disp.get("attached_pic") == 1:
                continue
            has_video = True
            video_codec = stream.get("codec_name")
            if stream.get("start_time") is not None:
                try:
                    video_start_time = round(float(stream["start_time"]), 6)
                except (TypeError, ValueError):
                    video_start_time = None
            fps = _parse_fps(stream.get("avg_frame_rate")) or _parse_fps(
                stream.get("r_frame_rate")
            )

    if audio_start_time is not None and video_start_time is not None:
        audio_offset = round(audio_start_time - video_start_time, 6)
    elif audio_start_time is not None:
        audio_offset = audio_start_time
    else:
        audio_offset = 0.0

    video_offset = video_start_time if video_start_time is not None else 0.0
    media_kind = "video" if has_video else "audio"
    return ProbedMediaInfo(
        duration_sec=duration_sec,
        sample_rate=sample_rate,
        channels=channels,
        fps=fps,
        audio_stream_offset_sec=audio_offset,
        video_stream_offset_sec=video_offset,
        media_kind=media_kind,
        audio_codec=audio_codec,
        video_codec=video_codec,
        raw_metadata={
            "format_name": fmt.get("format_name"),
            "nb_streams": len(streams),
            "audio_start_time_sec": audio_start_time,
            "video_start_time_sec": video_start_time,
            "audio_codec": audio_codec,
            "video_codec": video_codec,
        },
    )
