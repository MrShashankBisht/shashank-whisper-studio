"""Streaming SHA-256 File Registry with path-traversal protection and duplicate detection."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import BinaryIO, Optional

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import Settings, get_settings
from backend.app.models.media import FileIntegrityRecord, MediaFile
from backend.app.services.media_probe import probe_media_file

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}
ALLOWED_MIME_PREFIXES = ("audio/", "video/")
ALLOWED_GENERIC_MIMES = {"application/octet-stream", "application/ogg", "application/mp4"}

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class FileRegistryError(ValueError):
    """Base error for invalid or unsafe file operations."""


class FileValidationError(FileRegistryError):
    """Raised when filename, extension, MIME type, or content is invalid."""


class FileTooLargeError(FileRegistryError):
    """Raised when an upload exceeds MAX_UPLOAD_SIZE_MB."""


class PathTraversalError(FileRegistryError):
    """Raised when a path attempts to escape configured storage boundaries."""


@dataclass
class RegisteredUploadResult:
    """Result returned after streaming upload commit."""

    media_file: MediaFile
    integrity_record: FileIntegrityRecord
    is_duplicate: bool
    duplicate_of_id: Optional[uuid.UUID]


def sanitize_filename(raw_filename: Optional[str]) -> tuple[str, str]:
    """Sanitize an untrusted upload filename and return (sanitized_name, extension).

    Strips path segments, control bytes, and traversal tokens without altering
    valid extensions.
    """
    if not raw_filename or not raw_filename.strip():
        raise FileValidationError("Filename must not be empty.")

    if "\x00" in raw_filename:
        raise FileValidationError("Filename contains null bytes.")

    # Handle both POSIX and Windows separators before taking basename
    posix_name = PurePosixPath(raw_filename.replace("\\", "/")).name
    win_name = PureWindowsPath(posix_name).name
    base_name = win_name.strip().lstrip(".")

    if not base_name or base_name in {".", ".."}:
        raise FileValidationError("Invalid filename.")

    ext = Path(base_name).suffix.lower()
    stem = Path(base_name).stem

    safe_stem = _SAFE_NAME_RE.sub("_", stem).strip("._-") or "media_upload"
    safe_stem = safe_stem[:180]
    safe_name = f"{safe_stem}{ext}"
    return safe_name, ext


def resolve_safe_storage_path(candidate: Path | str, root_dir: Path) -> Path:
    """Ensure a candidate path resolves strictly inside root_dir."""
    root_resolved = root_dir.resolve()
    candidate_path = Path(candidate)
    if ".." in candidate_path.parts:
        raise PathTraversalError("Path traversal sequence '..' is not permitted.")
    resolved = (
        candidate_path.resolve()
        if candidate_path.is_absolute()
        else (root_resolved / candidate_path).resolve()
    )
    if not resolved.is_relative_to(root_resolved):
        raise PathTraversalError(
            f"Resolved path '{resolved}' escapes allowed storage root '{root_resolved}'."
        )
    return resolved


def validate_upload_type(
    *,
    extension: str,
    content_type: Optional[str],
    settings: Settings,
) -> str:
    """Validate file extension and MIME type, returning canonical MIME string."""
    allowed_exts = {e.lower() for e in settings.allowed_media_extensions}
    if not extension or extension not in allowed_exts:
        raise FileValidationError(
            f"Unsupported media extension '{extension or '(none)'}'. "
            f"Allowed: {sorted(allowed_exts)}"
        )

    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if not mime:
        guessed, _ = mimetypes.guess_type(f"upload{extension}")
        mime = guessed or "application/octet-stream"

    if not (
        mime.startswith(ALLOWED_MIME_PREFIXES) or mime in ALLOWED_GENERIC_MIMES
    ):
        raise FileValidationError(
            f"Unsupported MIME type '{mime}' for media extension '{extension}'."
        )
    return mime


def stream_hash_file(
    file_path: Path,
    *,
    chunk_size: int = 1048576,
) -> tuple[str, int]:
    """Compute (sha256_hex, size_bytes) for an existing file via chunked reads."""
    digest = hashlib.sha256()
    total_bytes = 0
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
            total_bytes += len(chunk)
    return digest.hexdigest(), total_bytes


class FileRegistry:
    """Streaming SHA-256 file registry with atomic storage and duplicate detection."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_storage_dirs()

    async def register_upload(
        self,
        db: AsyncSession,
        *,
        upload_file: UploadFile,
        project_id: uuid.UUID,
        uploaded_by_id: uuid.UUID,
    ) -> RegisteredUploadResult:
        """Stream an UploadFile to disk, compute SHA-256, detect duplicates, and persist DB rows."""
        raw_name = upload_file.filename or "upload"
        sanitized_name, ext = sanitize_filename(raw_name)
        mime_type = validate_upload_type(
            extension=ext,
            content_type=upload_file.content_type,
            settings=self.settings,
        )

        file_uuid = uuid.uuid4()
        chunk_size = self.settings.upload_chunk_size_bytes
        max_bytes = self.settings.max_upload_size_bytes

        tmp_part_path = resolve_safe_storage_path(
            f"{file_uuid}.part",
            self.settings.storage_temporary_dir,
        )
        target_dir = resolve_safe_storage_path(
            str(file_uuid),
            self.settings.storage_originals_dir,
        )
        target_dir.mkdir(parents=True, exist_ok=False)
        target_path = resolve_safe_storage_path(
            target_dir / sanitized_name,
            self.settings.storage_originals_dir,
        )

        if target_path.exists():
            raise FileRegistryError(f"Target file already exists: {target_path}")

        sha256 = hashlib.sha256()
        total_bytes = 0

        try:
            with tmp_part_path.open("wb") as out_fh:
                while True:
                    chunk = await upload_file.read(chunk_size)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise FileTooLargeError(
                            f"Upload exceeds maximum allowed size of {self.settings.max_upload_size_mb} MB."
                        )
                    sha256.update(chunk)
                    out_fh.write(chunk)
                out_fh.flush()
                os.fsync(out_fh.fileno())

            if total_bytes == 0:
                raise FileValidationError("Uploaded file is empty (0 bytes).")

            os.replace(tmp_part_path, target_path)
        except Exception:
            if tmp_part_path.exists():
                tmp_part_path.unlink(missing_ok=True)
            if target_path.exists():
                target_path.unlink(missing_ok=True)
            if target_dir.exists() and not any(target_dir.iterdir()):
                target_dir.rmdir()
            raise

        digest_hex = sha256.hexdigest()

        # Duplicate detection via SHA-256 while preserving distinct UUID + storage path identity
        dup_stmt = (
            select(MediaFile)
            .where(
                MediaFile.sha256_hash == digest_hex,
                MediaFile.deleted_at.is_(None),
            )
            .order_by(MediaFile.created_at.asc())
            .limit(1)
        )
        existing_match = (await db.execute(dup_stmt)).scalar_one_or_none()
        duplicate_of_id = existing_match.id if existing_match else None

        probed = probe_media_file(target_path, settings=self.settings)
        media_kind = (
            "video" if ext in VIDEO_EXTENSIONS or probed.media_kind == "video" else "audio"
        )

        rel_storage_path = str(target_path.relative_to(self.settings.storage_root))
        media_file = MediaFile(
            id=file_uuid,
            project_id=project_id,
            uploaded_by_id=uploaded_by_id,
            duplicate_of_id=duplicate_of_id,
            original_filename=raw_name[:512],
            sanitized_filename=sanitized_name,
            storage_path=rel_storage_path,
            mime_type=mime_type,
            file_extension=ext,
            media_kind=media_kind,
            size_bytes=total_bytes,
            sha256_hash=digest_hex,
            duration_sec=probed.duration_sec,
            sample_rate=probed.sample_rate,
            channels=probed.channels,
            fps=probed.fps,
            audio_stream_offset_sec=probed.audio_stream_offset_sec,
            status="registered",
            metadata_json=probed.raw_metadata or {},
        )
        db.add(media_file)

        integrity = FileIntegrityRecord(
            media_file_id=file_uuid,
            checked_by_id=uploaded_by_id,
            sha256_expected=digest_hex,
            sha256_actual=digest_hex,
            size_expected=total_bytes,
            size_actual=total_bytes,
            verification_status="verified",
            details="Initial streaming SHA-256 registration check passed.",
            checked_at=datetime.now(timezone.utc),
        )
        db.add(integrity)
        await db.flush()

        return RegisteredUploadResult(
            media_file=media_file,
            integrity_record=integrity,
            is_duplicate=duplicate_of_id is not None,
            duplicate_of_id=duplicate_of_id,
        )

    def register_stream_sync(
        self,
        *,
        stream: BinaryIO,
        filename: str,
        content_type: Optional[str] = None,
    ) -> tuple[uuid.UUID, Path, str, int, str, str]:
        """Synchronous streaming helper for CLI/tests without FastAPI UploadFile."""
        sanitized_name, ext = sanitize_filename(filename)
        mime_type = validate_upload_type(
            extension=ext,
            content_type=content_type,
            settings=self.settings,
        )
        file_uuid = uuid.uuid4()
        chunk_size = self.settings.upload_chunk_size_bytes
        max_bytes = self.settings.max_upload_size_bytes

        tmp_part_path = resolve_safe_storage_path(
            f"{file_uuid}.part",
            self.settings.storage_temporary_dir,
        )
        target_dir = resolve_safe_storage_path(
            str(file_uuid),
            self.settings.storage_originals_dir,
        )
        target_dir.mkdir(parents=True, exist_ok=False)
        target_path = resolve_safe_storage_path(
            target_dir / sanitized_name,
            self.settings.storage_originals_dir,
        )

        sha256 = hashlib.sha256()
        total_bytes = 0
        try:
            with tmp_part_path.open("wb") as out_fh:
                while True:
                    chunk = stream.read(chunk_size)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise FileTooLargeError("Stream exceeds maximum upload size.")
                    sha256.update(chunk)
                    out_fh.write(chunk)
                out_fh.flush()
                os.fsync(out_fh.fileno())
            if total_bytes == 0:
                raise FileValidationError("Stream is empty (0 bytes).")
            os.replace(tmp_part_path, target_path)
        except Exception:
            tmp_part_path.unlink(missing_ok=True)
            target_path.unlink(missing_ok=True)
            if target_dir.exists() and not any(target_dir.iterdir()):
                target_dir.rmdir()
            raise

        return file_uuid, target_path, sha256.hexdigest(), total_bytes, sanitized_name, mime_type

    def resolve_media_path(self, media_file: MediaFile) -> Path:
        """Resolve a MediaFile's stored relative path safely inside storage_root."""
        return resolve_safe_storage_path(
            media_file.storage_path,
            self.settings.storage_root,
        )

    async def verify_integrity(
        self,
        db: AsyncSession,
        *,
        media_file: MediaFile,
        checked_by_id: Optional[uuid.UUID] = None,
    ) -> FileIntegrityRecord:
        """Re-compute SHA-256 on disk in chunks and log a FileIntegrityRecord."""
        resolved_path = self.resolve_media_path(media_file)
        checked_at = datetime.now(timezone.utc)

        if not resolved_path.is_file():
            record = FileIntegrityRecord(
                media_file_id=media_file.id,
                checked_by_id=checked_by_id,
                sha256_expected=media_file.sha256_hash,
                sha256_actual=None,
                size_expected=media_file.size_bytes,
                size_actual=None,
                verification_status="missing",
                details="Original file not found on disk.",
                checked_at=checked_at,
            )
            media_file.status = "missing"
            db.add(record)
            await db.flush()
            return record

        actual_sha256, actual_size = stream_hash_file(
            resolved_path,
            chunk_size=self.settings.upload_chunk_size_bytes,
        )
        matched = (
            actual_sha256 == media_file.sha256_hash
            and actual_size == media_file.size_bytes
        )
        status = "verified" if matched else "mismatch"
        details = (
            "SHA-256 and byte size match registered values."
            if matched
            else f"Integrity mismatch: expected {media_file.sha256_hash} ({media_file.size_bytes} B), "
            f"got {actual_sha256} ({actual_size} B)."
        )
        record = FileIntegrityRecord(
            media_file_id=media_file.id,
            checked_by_id=checked_by_id,
            sha256_expected=media_file.sha256_hash,
            sha256_actual=actual_sha256,
            size_expected=media_file.size_bytes,
            size_actual=actual_size,
            verification_status=status,
            details=details,
            checked_at=checked_at,
        )
        if not matched:
            media_file.status = "corrupted"
        db.add(record)
        await db.flush()
        return record
