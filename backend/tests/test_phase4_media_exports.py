"""Phase 4 verification tests: MediaProcessor, timestamp invariants, DB persistence, and all 6 exports."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, selectinload

from backend.app.core.config import Settings
from backend.app.models import (
    Base,
    ExportRecord,
    MediaFile,
    Project,
    TextOverlay,
    TimelineRevision,
    TranscriptionJob,
    TranscriptionResultRecord,
    TranscriptSegmentRecord,
    TranscriptWordRecord,
    User,
)
from backend.app.services.exporters import (
    EXPORT_SCHEMA_VERSION,
    render_export_bytes,
    write_export_artifact,
)
from backend.app.services.file_registry import FileRegistry, stream_hash_file
from backend.app.services.media_processor import MediaProcessingError, MediaProcessor
from backend.app.services.timestamp_alignment import (
    TimestampInvariantError,
    align_and_validate_segments,
    persist_transcription_result,
    verify_timestamp_invariants,
)
from backend.app.services.transcription_engine import (
    TranscriptSegment,
    TranscriptionMetrics,
    TranscriptionResult,
    WordTimestamp,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _build_temp_settings(tmp_path: Path) -> Settings:
    return Settings(
        storage_root=tmp_path,
        storage_originals_dir=tmp_path / "originals",
        storage_extracted_audio_dir=tmp_path / "extracted_audio",
        storage_transcripts_dir=tmp_path / "transcripts",
        storage_exports_dir=tmp_path / "exports",
        storage_temporary_dir=tmp_path / "temporary",
        storage_logs_dir=tmp_path / "logs",
        mlx_model_cache_dir=tmp_path / "temporary" / "hf_cache",
    )


def _ffmpeg_available() -> bool:
    return Path("/opt/homebrew/bin/ffmpeg").is_file() or shutil.which("ffmpeg") is not None


@pytest.mark.skipif(not _ffmpeg_available(), reason="FFmpeg binary required")
def test_media_processor_probe_and_extract_wav_with_offset(tmp_path: Path) -> None:
    settings = _build_temp_settings(tmp_path)
    registry = FileRegistry(settings=settings)
    processor = MediaProcessor(settings=settings)

    # Create a real 2.0s 44.1kHz stereo WAV and mux with a 2.5s 30fps MP4 with +0.5s audio offset
    raw_wav = tmp_path / "tone_stereo.wav"
    muxed_mp4 = tmp_path / "video_with_offset.mp4"
    subprocess.run(
        [
            settings.ffmpeg_path,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=44100:duration=2.0",
            "-ac",
            "2",
            str(raw_wav),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            settings.ffmpeg_path,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=160x120:r=30:d=2.5",
            "-itsoffset",
            "0.5",
            "-i",
            str(raw_wav),
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            "-shortest",
            str(muxed_mp4),
        ],
        check=True,
        capture_output=True,
    )

    with muxed_mp4.open("rb") as fh:
        file_uuid, stored_path, sha_before, size_before, _, _ = registry.register_stream_sync(
            stream=fh,
            filename="demo_clip.mp4",
            content_type="video/mp4",
        )

    probed = processor.probe(stored_path)
    assert probed.media_kind == "video"
    assert probed.fps is not None and abs(probed.fps - 30.0) < 0.1
    assert probed.duration_sec is not None and probed.duration_sec >= 2.0
    assert probed.audio_stream_offset_sec >= 0.4

    extracted = processor.extract_audio(stored_path, file_uuid=file_uuid)
    assert extracted.extracted_path == settings.storage_extracted_audio_dir / str(file_uuid) / "extracted.wav"
    assert extracted.extracted_path.is_file()
    assert extracted.sample_rate == 16000
    assert extracted.channels == 1
    assert extracted.timeline_offset_preserved is True
    assert extracted.audio_stream_offset_sec == probed.audio_stream_offset_sec
    assert extracted.relative_path == f"extracted_audio/{file_uuid}/extracted.wav"

    # Original file must remain byte-for-byte immutable
    sha_after, size_after = stream_hash_file(stored_path)
    assert sha_after == sha_before
    assert size_after == size_before

    with pytest.raises(MediaProcessingError):
        processor.extract_audio(tmp_path / "does_not_exist.mp4", file_uuid=uuid.uuid4())


def test_timestamp_alignment_invariants_and_honest_granularity() -> None:
    # Overlapping segments & words plus container audio offset
    raw_segments = [
        TranscriptSegment(
            index=0,
            start=0.0,
            end=1.2,
            text="Hello Whisper",
            words=[
                WordTimestamp(word="Hello", start=0.0, end=0.55, probability=0.96),
                WordTimestamp(word="Whisper", start=0.50, end=1.2, probability=0.92),
            ],
        ),
        TranscriptSegment(
            index=1,
            start=1.1,
            end=2.6,
            text="Studio",
            words=[
                WordTimestamp(word="Studio", start=1.15, end=2.6, probability=0.89),
            ],
        ),
    ]

    aligned = align_and_validate_segments(
        raw_segments,
        media_duration_sec=3.0,
        audio_stream_offset_sec=0.5,
        word_timestamps_enabled=True,
        apply_timeline_offset=True,
    )
    assert aligned.timing_granularity == "word"
    assert aligned.word_alignment_available is True
    assert aligned.timeline_offset_applied_sec == 0.5
    assert aligned.segments[0].start == 0.5
    assert aligned.segments[0].end == 1.7
    assert aligned.segments[1].start == 1.7  # Monotonic clamp (1.1 + 0.5 = 1.6 < 1.7)
    assert aligned.segments[1].end == 3.0  # Clamped to media duration 3.0
    verify_timestamp_invariants(aligned.segments, media_duration_sec=3.0)

    # Missing word timestamps must never be fabricated
    no_words_segments = [
        TranscriptSegment(index=0, start=0.0, end=1.5, text="First sentence", words=[]),
        TranscriptSegment(index=1, start=1.5, end=2.8, text="Second sentence", words=[]),
    ]
    seg_only = align_and_validate_segments(
        no_words_segments,
        media_duration_sec=3.0,
        word_timestamps_enabled=True,
    )
    assert seg_only.timing_granularity == "segment"
    assert seg_only.word_alignment_available is False
    assert all(len(s.words) == 0 for s in seg_only.segments)

    # Partial word availability flagged honestly as "partial"
    partial_segments = [
        TranscriptSegment(
            index=0,
            start=0.0,
            end=1.0,
            text="Aligned",
            words=[WordTimestamp(word="Aligned", start=0.0, end=1.0, probability=0.9)],
        ),
        TranscriptSegment(index=1, start=1.0, end=2.0, text="Unaligned", words=[]),
    ]
    partial = align_and_validate_segments(partial_segments, media_duration_sec=2.5)
    assert partial.timing_granularity == "partial"
    assert partial.missing_word_segment_indices == [1]

    # Direct invariant checker must reject invalid bounds
    bad = [TranscriptSegment(index=0, start=1.5, end=1.0, text="Bad")]
    with pytest.raises(TimestampInvariantError):
        verify_timestamp_invariants(bad, media_duration_sec=3.0)


def test_persist_hierarchy_and_all_six_export_formats(tmp_path: Path) -> None:
    settings = _build_temp_settings(tmp_path)
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        user = User(
            email="phase4@whisper.local",
            username="phase4",
            full_name="Phase Four",
            password_hash="not-a-real-hash",
            role="admin",
        )
        db.add(user)
        db.flush()

        project = Project(
            owner_id=user.id,
            name="Phase 4 Demo Project",
            default_language="en",
            default_model="mlx-community/whisper-large-v3-turbo",
        )
        db.add(project)
        db.flush()

        media_sha = hashlib.sha256(b"demo-media-bytes").hexdigest()
        media_file = MediaFile(
            project_id=project.id,
            uploaded_by_id=user.id,
            original_filename="interview.mp4",
            sanitized_filename="interview.mp4",
            storage_path="originals/demo/interview.mp4",
            extracted_audio_path="extracted_audio/demo/extracted.wav",
            mime_type="video/mp4",
            file_extension=".mp4",
            media_kind="video",
            size_bytes=1024,
            sha256_hash=media_sha,
            duration_sec=5.0,
            sample_rate=48000,
            channels=2,
            fps=29.97,
            audio_stream_offset_sec=0.25,
            status="registered",
        )
        db.add(media_file)
        db.flush()

        job = TranscriptionJob(
            project_id=project.id,
            media_file_id=media_file.id,
            created_by_id=user.id,
            model_id="mlx-community/whisper-large-v3-turbo",
            language_mode="hinglish",
            status="aligning",
            stage="persisting",
            progress_pct=85.0,
        )
        db.add(job)
        db.flush()

        transcription = TranscriptionResult(
            text="Namaste welcome to Whisper Studio.",
            language_mode="hinglish",
            detected_language="en",
            word_timestamps_enabled=True,
            segments=[
                TranscriptSegment(
                    index=0,
                    start=0.0,
                    end=1.8,
                    text="Namaste welcome",
                    words=[
                        WordTimestamp(word="Namaste", start=0.0, end=0.8, probability=0.95),
                        WordTimestamp(word="welcome", start=0.8, end=1.8, probability=0.94),
                    ],
                ),
                TranscriptSegment(
                    index=1,
                    start=1.8,
                    end=3.4,
                    text="to Whisper Studio.",
                    words=[
                        WordTimestamp(word="to", start=1.8, end=2.1, probability=0.97),
                        WordTimestamp(word="Whisper", start=2.1, end=2.7, probability=0.98),
                        WordTimestamp(word="Studio.", start=2.7, end=3.4, probability=0.96),
                    ],
                ),
            ],
            vad_segments=[],
            metrics=TranscriptionMetrics(
                model_id="mlx-community/whisper-large-v3-turbo",
                device="gpu",
                fallback_used=False,
                model_load_time_sec=0.5,
                audio_duration_sec=4.75,
                vad_duration_sec=0.02,
                speech_duration_sec=3.4,
                processing_duration_sec=0.45,
                rtf=10.55,
                peak_rss_mb=512.0,
                mlx_peak_memory_mb=1200.0,
                cpu_percent=12.0,
            ),
        )

        res_row = persist_transcription_result(
            db,
            job=job,
            media_file=media_file,
            result=transcription,
            apply_timeline_offset=True,
        )

        # Add user-authored overlays (sentence, word, karaoke with custom styling)
        overlays = [
            TextOverlay(
                result_id=res_row.id,
                project_id=project.id,
                overlay_type="sentence",
                text="Namaste welcome",
                start_sec=0.25,
                end_sec=2.05,
                track_index=0,
                style_json={"font_size_px": 34, "color": "#FFFFFF"},
            ),
            TextOverlay(
                result_id=res_row.id,
                project_id=project.id,
                overlay_type="word",
                text="Whisper",
                start_sec=2.35,
                end_sec=2.95,
                track_index=1,
                style_json={"color": "#FACC15"},
            ),
            TextOverlay(
                result_id=res_row.id,
                project_id=project.id,
                overlay_type="karaoke",
                text="to Whisper Studio.",
                start_sec=2.05,
                end_sec=3.65,
                track_index=2,
                style_json={"highlight_style": {"color": "#22D3EE"}},
            ),
        ]
        db.add_all(overlays)
        db.commit()

        assert job.status == "completed"
        loaded_segs = (
            db.execute(
                select(TranscriptSegmentRecord)
                .options(selectinload(TranscriptSegmentRecord.words))
                .where(TranscriptSegmentRecord.result_id == res_row.id)
                .order_by(TranscriptSegmentRecord.segment_index.asc())
            )
            .scalars()
            .all()
        )
        assert len(loaded_segs) == 2
        assert loaded_segs[0].start_sec == 0.25  # +0.25s offset applied
        assert len(loaded_segs[0].words) == 2
        assert len(loaded_segs[1].words) == 3

        rev_count = len(
            db.execute(
                select(TimelineRevision).where(TimelineRevision.result_id == res_row.id)
            )
            .scalars()
            .all()
        )
        assert rev_count == 1

        # Verify all 6 export formats
        for fmt in ("json", "srt", "vtt", "txt", "csv", "timeline_json"):
            options = {}
            if fmt == "timeline_json":
                options = {"include_overlay_modes": ["sentence", "word", "karaoke"]}
            content, ext = render_export_bytes(
                fmt=fmt,
                result=res_row,
                media_file=media_file,
                segments=loaded_segs,
                overlays=overlays,
                options=options,
            )
            export_id = uuid.uuid4()
            rel_path, size_bytes, sha_hex = write_export_artifact(
                result_id=res_row.id,
                export_id=export_id,
                content=content,
                extension=ext,
                settings=settings,
            )
            assert (settings.storage_root / rel_path).is_file()
            assert size_bytes == len(content)
            assert sha_hex == hashlib.sha256(content).hexdigest()

            db.add(
                ExportRecord(
                    id=export_id,
                    result_id=res_row.id,
                    project_id=project.id,
                    created_by_id=user.id,
                    format=fmt,
                    schema_version=EXPORT_SCHEMA_VERSION,
                    storage_path=rel_path,
                    file_size_bytes=size_bytes,
                    sha256_hash=sha_hex,
                    options_json=options,
                )
            )

            if fmt == "json":
                parsed = json.loads(content.decode("utf-8"))
                assert parsed["schema_version"] == EXPORT_SCHEMA_VERSION
                assert parsed["source_media"]["sha256_hash"] == media_sha
                assert len(parsed["segments"]) == 2
                assert len(parsed["segments"][1]["words"]) == 3
            elif fmt == "srt":
                srt_text = content.decode("utf-8")
                assert "00:00:00,250 --> 00:00:02,050" in srt_text
                assert "Namaste welcome" in srt_text
            elif fmt == "vtt":
                vtt_text = content.decode("utf-8")
                assert vtt_text.startswith("WEBVTT")
                assert "00:00:00.250 --> 00:00:02.050" in vtt_text
            elif fmt == "txt":
                assert "Namaste welcome" in content.decode("utf-8")
            elif fmt == "csv":
                rows = list(csv.reader(io.StringIO(content.decode("utf-8"))))
                assert rows[0][0] == "segment_index"
                assert len(rows) == 3
            elif fmt == "timeline_json":
                tl = json.loads(content.decode("utf-8"))
                assert tl["schema_version"] == EXPORT_SCHEMA_VERSION
                assert tl["export_type"] == "editing_timeline"
                assert tl["source_media"]["sha256_hash"] == media_sha
                assert tl["source_media"]["fps"] == 29.97
                assert tl["source_media"]["time_base"] == "seconds"
                assert tl["source_media"]["time_base_rational"] == "1001/30000"
                assert tl["source_media"]["audio_stream_offset_sec"] == 0.25
                assert isinstance(tl["styles"], dict) and len(tl["styles"]) >= 4
                overlay_types = {ov["overlay_type"] for ov in tl["overlays"]}
                assert {"sentence", "word", "karaoke"}.issubset(overlay_types)
                karaoke_items = [ov for ov in tl["overlays"] if ov["overlay_type"] == "karaoke"]
                assert all("highlight_style_id" in ov and ov["style_id"] in tl["styles"] for ov in karaoke_items)
                assert any(len(ov["word_highlights"]) == 3 for ov in karaoke_items)

        # Also check karaoke VTT and word-level CSV modes
        vtt_karaoke, _ = render_export_bytes(
            fmt="vtt",
            result=res_row,
            media_file=media_file,
            segments=loaded_segs,
            overlays=overlays,
            options={"karaoke": True},
        )
        assert "<c>" in vtt_karaoke.decode("utf-8")

        csv_words, _ = render_export_bytes(
            fmt="csv",
            result=res_row,
            media_file=media_file,
            segments=loaded_segs,
            overlays=overlays,
            options={"granularity": "word"},
        )
        word_rows = list(csv.reader(io.StringIO(csv_words.decode("utf-8"))))
        assert word_rows[0][:4] == ["segment_index", "word_index", "start_sec", "end_sec"]
        assert len(word_rows) == 6  # header + 5 words

        db.commit()


def test_examples_directory_contains_valid_exports() -> None:
    examples_dir = PROJECT_ROOT / "examples"
    expected_files = [
        "sample_transcript.json",
        "sample_transcript.srt",
        "sample_transcript.vtt",
        "sample_transcript.txt",
        "sample_transcript.csv",
        "sample_editing_timeline.timeline.json",
    ]
    for name in expected_files:
        path = examples_dir / name
        assert path.is_file(), f"Missing example export: {path}"
        assert path.stat().st_size > 0

    tl = json.loads((examples_dir / "sample_editing_timeline.timeline.json").read_text("utf-8"))
    assert tl["schema_version"] == EXPORT_SCHEMA_VERSION
    assert tl["export_type"] == "editing_timeline"
    assert "styles" in tl and "overlays" in tl and "source_media" in tl
    assert {"sentence", "word", "karaoke"}.issubset({ov["overlay_type"] for ov in tl["overlays"]})


def test_exporter_shim_empty_txt_and_routes_registered() -> None:
    from backend.app.main import app
    from backend.app.services import exporter as compat_exporter

    assert compat_exporter.EXPORT_SCHEMA_VERSION == EXPORT_SCHEMA_VERSION
    assert compat_exporter.render_export_bytes is render_export_bytes

    empty_res = SimpleNamespace(
        id=uuid.uuid4(),
        job_id=uuid.uuid4(),
        detected_language=None,
        timing_granularity="segment",
        word_timestamps_enabled=False,
        full_text="",
        metrics_json={},
    )
    empty_media = SimpleNamespace(
        id=uuid.uuid4(),
        sanitized_filename="silence.wav",
        sha256_hash="0" * 64,
        extracted_audio_path=None,
        duration_sec=1.0,
        fps=None,
        audio_stream_offset_sec=0.0,
    )
    txt_bytes, txt_ext = render_export_bytes(
        fmt="txt",
        result=empty_res,
        media_file=empty_media,
        segments=[],
        overlays=[],
    )
    assert isinstance(txt_bytes, bytes)
    assert txt_ext == ".txt"

    openapi_paths = set(app.openapi()["paths"].keys())
    assert "/api/v1/files/{file_id}/extract-audio" in openapi_paths
    assert "/api/v1/exports" in openapi_paths
