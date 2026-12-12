"""Initial 17-table normalized schema for Whisper Studio.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

JSONB_VARIANT = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    # 1. users
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=128), nullable=True),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.UniqueConstraint("username", name="uq_users_username"),
    )
    op.create_index("ix_users_email", "users", ["email"])
    op.create_index("ix_users_username", "users", ["username"])
    op.create_index("ix_users_deleted_at", "users", ["deleted_at"])

    # 2. api_keys
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("key_prefix", sa.String(length=32), nullable=False),
        sa.Column("key_hash", sa.String(length=128), nullable=False),
        sa.Column("scopes", JSONB_VARIANT, nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_api_keys_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_api_keys"),
        sa.UniqueConstraint("key_hash", name="uq_api_keys_key_hash"),
    )
    op.create_index("ix_api_keys_user_id", "api_keys", ["user_id"])
    op.create_index("ix_api_keys_key_prefix", "api_keys", ["key_prefix"])
    op.create_index("ix_api_keys_user_active", "api_keys", ["user_id", "revoked_at"])
    op.create_index("ix_api_keys_deleted_at", "api_keys", ["deleted_at"])

    # 3. projects
    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("default_language", sa.String(length=32), nullable=False),
        sa.Column("default_model", sa.String(length=128), nullable=False),
        sa.Column("settings_json", JSONB_VARIANT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name="fk_projects_owner_id_users", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_projects"),
    )
    op.create_index("ix_projects_owner_id", "projects", ["owner_id"])
    op.create_index("ix_projects_name", "projects", ["name"])
    op.create_index("ix_projects_owner_created", "projects", ["owner_id", "created_at"])
    op.create_index("ix_projects_deleted_at", "projects", ["deleted_at"])

    # 4. media_files
    op.create_table(
        "media_files",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("uploaded_by_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("duplicate_of_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("original_filename", sa.String(length=512), nullable=False),
        sa.Column("sanitized_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_path", sa.String(length=1024), nullable=False),
        sa.Column("extracted_audio_path", sa.String(length=1024), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("file_extension", sa.String(length=16), nullable=False),
        sa.Column("media_kind", sa.String(length=16), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("duration_sec", sa.Float(), nullable=True),
        sa.Column("sample_rate", sa.Integer(), nullable=True),
        sa.Column("channels", sa.Integer(), nullable=True),
        sa.Column("fps", sa.Float(), nullable=True),
        sa.Column("audio_stream_offset_sec", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("metadata_json", JSONB_VARIANT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_media_files_project_id_projects", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploaded_by_id"], ["users.id"], name="fk_media_files_uploaded_by_id_users", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["duplicate_of_id"], ["media_files.id"], name="fk_media_files_duplicate_of_id_media_files", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_media_files"),
        sa.UniqueConstraint("storage_path", name="uq_media_files_storage_path"),
    )
    op.create_index("ix_media_files_project_id", "media_files", ["project_id"])
    op.create_index("ix_media_files_uploaded_by_id", "media_files", ["uploaded_by_id"])
    op.create_index("ix_media_files_sha256_hash", "media_files", ["sha256_hash"])
    op.create_index("ix_media_files_status", "media_files", ["status"])
    op.create_index("ix_media_files_project_created", "media_files", ["project_id", "created_at"])
    op.create_index("ix_media_files_sha256_status", "media_files", ["sha256_hash", "status"])
    op.create_index("ix_media_files_deleted_at", "media_files", ["deleted_at"])

    # 5. file_integrity_records
    op.create_table(
        "file_integrity_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("media_file_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("checked_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("sha256_expected", sa.String(length=64), nullable=False),
        sa.Column("sha256_actual", sa.String(length=64), nullable=True),
        sa.Column("size_expected", sa.BigInteger(), nullable=False),
        sa.Column("size_actual", sa.BigInteger(), nullable=True),
        sa.Column("verification_status", sa.String(length=32), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["media_file_id"], ["media_files.id"], name="fk_file_integrity_records_media_file_id_media_files", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["checked_by_id"], ["users.id"], name="fk_file_integrity_records_checked_by_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_file_integrity_records"),
    )
    op.create_index("ix_file_integrity_records_media_file_id", "file_integrity_records", ["media_file_id"])
    op.create_index("ix_file_integrity_records_verification_status", "file_integrity_records", ["verification_status"])
    op.create_index("ix_integrity_file_checked", "file_integrity_records", ["media_file_id", "checked_at"])
    op.create_index("ix_file_integrity_records_deleted_at", "file_integrity_records", ["deleted_at"])

    # 6. transcription_jobs
    op.create_table(
        "transcription_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("media_file_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=False),
        sa.Column("language_mode", sa.String(length=32), nullable=False),
        sa.Column("initial_prompt", sa.Text(), nullable=True),
        sa.Column("word_timestamps_enabled", sa.Boolean(), nullable=False),
        sa.Column("vad_enabled", sa.Boolean(), nullable=False),
        sa.Column("condition_on_previous_text", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("stage", sa.String(length=64), nullable=False),
        sa.Column("progress_pct", sa.Float(), nullable=False),
        sa.Column("celery_task_id", sa.String(length=128), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("worker_name", sa.String(length=128), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("queue_wait_sec", sa.Float(), nullable=True),
        sa.Column("processing_duration_sec", sa.Float(), nullable=True),
        sa.Column("rtf", sa.Float(), nullable=True),
        sa.Column("peak_rss_mb", sa.Float(), nullable=True),
        sa.Column("mlx_peak_memory_mb", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_transcription_jobs_project_id_projects", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["media_file_id"], ["media_files.id"], name="fk_transcription_jobs_media_file_id_media_files", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], name="fk_transcription_jobs_created_by_id_users", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_transcription_jobs"),
        sa.UniqueConstraint("created_by_id", "idempotency_key", name="uq_jobs_user_idempotency"),
    )
    op.create_index("ix_transcription_jobs_project_id", "transcription_jobs", ["project_id"])
    op.create_index("ix_transcription_jobs_media_file_id", "transcription_jobs", ["media_file_id"])
    op.create_index("ix_transcription_jobs_created_by_id", "transcription_jobs", ["created_by_id"])
    op.create_index("ix_transcription_jobs_status", "transcription_jobs", ["status"])
    op.create_index("ix_transcription_jobs_celery_task_id", "transcription_jobs", ["celery_task_id"])
    op.create_index("ix_transcription_jobs_last_heartbeat_at", "transcription_jobs", ["last_heartbeat_at"])
    op.create_index("ix_jobs_status_queued", "transcription_jobs", ["status", "queued_at"])
    op.create_index("ix_jobs_project_created", "transcription_jobs", ["project_id", "created_at"])
    op.create_index("ix_transcription_jobs_deleted_at", "transcription_jobs", ["deleted_at"])

    # 7. transcription_results
    op.create_table(
        "transcription_results",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("media_file_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("detected_language", sa.String(length=32), nullable=True),
        sa.Column("full_text", sa.Text(), nullable=False),
        sa.Column("word_timestamps_enabled", sa.Boolean(), nullable=False),
        sa.Column("timing_granularity", sa.String(length=16), nullable=False),
        sa.Column("vad_segments_json", JSONB_VARIANT, nullable=False),
        sa.Column("metrics_json", JSONB_VARIANT, nullable=False),
        sa.Column("raw_metadata_json", JSONB_VARIANT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["job_id"], ["transcription_jobs.id"], name="fk_transcription_results_job_id_transcription_jobs", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["media_file_id"], ["media_files.id"], name="fk_transcription_results_media_file_id_media_files", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_transcription_results"),
        sa.UniqueConstraint("job_id", name="uq_transcription_results_job_id"),
    )
    op.create_index("ix_transcription_results_job_id", "transcription_results", ["job_id"])
    op.create_index("ix_transcription_results_media_file_id", "transcription_results", ["media_file_id"])
    op.create_index("ix_transcription_results_deleted_at", "transcription_results", ["deleted_at"])

    # 8. speakers
    op.create_table(
        "speakers",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("result_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("color_hex", sa.String(length=16), nullable=False),
        sa.Column("metadata_json", JSONB_VARIANT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["result_id"], ["transcription_results.id"], name="fk_speakers_result_id_transcription_results", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_speakers"),
        sa.UniqueConstraint("result_id", "label", name="uq_speakers_result_label"),
    )
    op.create_index("ix_speakers_result_id", "speakers", ["result_id"])
    op.create_index("ix_speakers_deleted_at", "speakers", ["deleted_at"])

    # 9. transcript_segments
    op.create_table(
        "transcript_segments",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("result_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("speaker_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("avg_logprob", sa.Float(), nullable=True),
        sa.Column("no_speech_prob", sa.Float(), nullable=True),
        sa.Column("compression_ratio", sa.Float(), nullable=True),
        sa.Column("is_edited", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("start_sec >= 0 AND end_sec > start_sec", name="ck_transcript_segments_valid_segment_bounds"),
        sa.ForeignKeyConstraint(["result_id"], ["transcription_results.id"], name="fk_transcript_segments_result_id_transcription_results", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["speaker_id"], ["speakers.id"], name="fk_transcript_segments_speaker_id_speakers", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_transcript_segments"),
        sa.UniqueConstraint("result_id", "segment_index", name="uq_segments_result_index"),
    )
    op.create_index("ix_transcript_segments_result_id", "transcript_segments", ["result_id"])
    op.create_index("ix_transcript_segments_speaker_id", "transcript_segments", ["speaker_id"])
    op.create_index("ix_segments_result_time", "transcript_segments", ["result_id", "start_sec", "end_sec"])
    op.create_index("ix_transcript_segments_deleted_at", "transcript_segments", ["deleted_at"])

    # 10. transcript_words
    op.create_table(
        "transcript_words",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("segment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("word_index", sa.Integer(), nullable=False),
        sa.Column("word", sa.String(length=255), nullable=False),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=False),
        sa.Column("probability", sa.Float(), nullable=True),
        sa.Column("is_edited", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("start_sec >= 0 AND end_sec > start_sec", name="ck_transcript_words_valid_word_bounds"),
        sa.ForeignKeyConstraint(["segment_id"], ["transcript_segments.id"], name="fk_transcript_words_segment_id_transcript_segments", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_transcript_words"),
        sa.UniqueConstraint("segment_id", "word_index", name="uq_words_segment_index"),
    )
    op.create_index("ix_transcript_words_segment_id", "transcript_words", ["segment_id"])
    op.create_index("ix_words_segment_time", "transcript_words", ["segment_id", "start_sec"])
    op.create_index("ix_transcript_words_deleted_at", "transcript_words", ["deleted_at"])

    # 11. text_overlays
    op.create_table(
        "text_overlays",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("result_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("overlay_type", sa.String(length=32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("start_sec", sa.Float(), nullable=False),
        sa.Column("end_sec", sa.Float(), nullable=False),
        sa.Column("track_index", sa.Integer(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("style_json", JSONB_VARIANT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("start_sec >= 0 AND end_sec > start_sec", name="ck_text_overlays_valid_overlay_bounds"),
        sa.ForeignKeyConstraint(["result_id"], ["transcription_results.id"], name="fk_text_overlays_result_id_transcription_results", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_text_overlays_project_id_projects", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_text_overlays"),
    )
    op.create_index("ix_text_overlays_result_id", "text_overlays", ["result_id"])
    op.create_index("ix_text_overlays_project_id", "text_overlays", ["project_id"])
    op.create_index("ix_overlays_result_time", "text_overlays", ["result_id", "start_sec", "end_sec"])
    op.create_index("ix_text_overlays_deleted_at", "text_overlays", ["deleted_at"])

    # 12. timeline_revisions
    op.create_table(
        "timeline_revisions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("result_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("parent_revision_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("snapshot_json", JSONB_VARIANT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["result_id"], ["transcription_results.id"], name="fk_timeline_revisions_result_id_transcription_results", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_timeline_revisions_project_id_projects", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], name="fk_timeline_revisions_created_by_id_users", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["parent_revision_id"], ["timeline_revisions.id"], name="fk_timeline_revisions_parent_revision_id_timeline_revisions", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_timeline_revisions"),
        sa.UniqueConstraint("result_id", "revision_number", name="uq_revisions_result_number"),
    )
    op.create_index("ix_timeline_revisions_result_id", "timeline_revisions", ["result_id"])
    op.create_index("ix_timeline_revisions_project_id", "timeline_revisions", ["project_id"])
    op.create_index("ix_revisions_project_created", "timeline_revisions", ["project_id", "created_at"])
    op.create_index("ix_timeline_revisions_deleted_at", "timeline_revisions", ["deleted_at"])

    # 13. export_records
    op.create_table(
        "export_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("result_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("format", sa.String(length=32), nullable=False),
        sa.Column("schema_version", sa.String(length=32), nullable=False),
        sa.Column("storage_path", sa.String(length=1024), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False),
        sa.Column("options_json", JSONB_VARIANT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["result_id"], ["transcription_results.id"], name="fk_export_records_result_id_transcription_results", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_export_records_project_id_projects", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], name="fk_export_records_created_by_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_export_records"),
        sa.UniqueConstraint("storage_path", name="uq_export_records_storage_path"),
    )
    op.create_index("ix_export_records_result_id", "export_records", ["result_id"])
    op.create_index("ix_export_records_project_id", "export_records", ["project_id"])
    op.create_index("ix_export_records_sha256_hash", "export_records", ["sha256_hash"])
    op.create_index("ix_exports_result_format", "export_records", ["result_id", "format"])
    op.create_index("ix_export_records_deleted_at", "export_records", ["deleted_at"])

    # 14. model_registry
    op.create_table(
        "model_registry",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("engine", sa.String(length=32), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("is_downloaded", sa.Boolean(), nullable=False),
        sa.Column("local_cache_path", sa.String(length=1024), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("supported_languages_json", JSONB_VARIANT, nullable=False),
        sa.Column("last_loaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("avg_rtf", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_model_registry"),
        sa.UniqueConstraint("model_id", name="uq_model_registry_model_id"),
    )
    op.create_index("ix_model_registry_model_id", "model_registry", ["model_id"])
    op.create_index("ix_model_registry_deleted_at", "model_registry", ["deleted_at"])

    # 15. worker_status
    op.create_table(
        "worker_status",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("worker_name", sa.String(length=128), nullable=False),
        sa.Column("hostname", sa.String(length=255), nullable=False),
        sa.Column("pid", sa.Integer(), nullable=True),
        sa.Column("pool_type", sa.String(length=32), nullable=False),
        sa.Column("concurrency", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("current_job_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("loaded_model_id", sa.String(length=128), nullable=True),
        sa.Column("device", sa.String(length=32), nullable=True),
        sa.Column("rss_mb", sa.Float(), nullable=True),
        sa.Column("cpu_percent", sa.Float(), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["current_job_id"], ["transcription_jobs.id"], name="fk_worker_status_current_job_id_transcription_jobs", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_worker_status"),
        sa.UniqueConstraint("worker_name", name="uq_worker_status_worker_name"),
    )
    op.create_index("ix_worker_status_worker_name", "worker_status", ["worker_name"])
    op.create_index("ix_worker_status_status", "worker_status", ["status"])
    op.create_index("ix_worker_status_last_heartbeat_at", "worker_status", ["last_heartbeat_at"])
    op.create_index("ix_worker_status_deleted_at", "worker_status", ["deleted_at"])

    # 16. system_events
    op.create_table(
        "system_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("media_file_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("payload_json", JSONB_VARIANT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["job_id"], ["transcription_jobs.id"], name="fk_system_events_job_id_transcription_jobs", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["media_file_id"], ["media_files.id"], name="fk_system_events_media_file_id_media_files", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_system_events"),
    )
    op.create_index("ix_system_events_event_type", "system_events", ["event_type"])
    op.create_index("ix_system_events_job_id", "system_events", ["job_id"])
    op.create_index("ix_system_events_media_file_id", "system_events", ["media_file_id"])
    op.create_index("ix_system_events_severity_created", "system_events", ["severity", "created_at"])
    op.create_index("ix_system_events_deleted_at", "system_events", ["deleted_at"])

    # 17. audit_logs
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("api_key_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=64), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("details_json", JSONB_VARIANT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_audit_logs_user_id_users", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["api_key_id"], ["api_keys.id"], name="fk_audit_logs_api_key_id_api_keys", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
    )
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_api_key_id", "audit_logs", ["api_key_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_request_id", "audit_logs", ["request_id"])
    op.create_index("ix_audit_logs_resource", "audit_logs", ["resource_type", "resource_id"])
    op.create_index("ix_audit_logs_created", "audit_logs", ["created_at"])
    op.create_index("ix_audit_logs_deleted_at", "audit_logs", ["deleted_at"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("system_events")
    op.drop_table("worker_status")
    op.drop_table("model_registry")
    op.drop_table("export_records")
    op.drop_table("timeline_revisions")
    op.drop_table("text_overlays")
    op.drop_table("transcript_words")
    op.drop_table("transcript_segments")
    op.drop_table("speakers")
    op.drop_table("transcription_results")
    op.drop_table("transcription_jobs")
    op.drop_table("file_integrity_records")
    op.drop_table("media_files")
    op.drop_table("projects")
    op.drop_table("api_keys")
    op.drop_table("users")
