# Whisper Studio — Export Schema & Consumption Guide

**Current Schema Version:** `1.0.0` (`EXPORT_SCHEMA_VERSION`)  
**Canonical Exporter Module:** `backend/app/services/exporters.py`  
**Example Outputs:** [`examples/`](../examples/)

---

## 1. Overview of Supported Export Formats

Whisper Studio generates deterministic, non-destructive, SHA-256 verified export artifacts in `storage/exports/{result_id}/{export_id}{ext}` and records every artifact in PostgreSQL (`export_records`).

| Format Key | Extension | MIME Type | Purpose |
| :--- | :--- | :--- | :--- |
| `json` | `.json` | `application/json` | Full structured transcript with segment/word timestamps, edits, and runtime metrics |
| `srt` | `.srt` | `application/x-subrip` | SubRip subtitle file (`HH:MM:SS,mmm --> HH:MM:SS,mmm`) |
| `vtt` | `.vtt` | `text/vtt` | WebVTT subtitles with optional inline karaoke word timing tags (`options.karaoke = true`) |
| `txt` | `.txt` | `text/plain` | Clean plain-text transcript (`options.include_timestamps = true` optional) |
| `csv` | `.csv` | `text/csv` | Tabular segment CSV or word-level CSV (`options.granularity = "word"`) |
| `timeline_json` | `.timeline.json` | `application/json` | Non-destructive **Editing Timeline JSON** with source media metadata, separated visual styles, and sentence/word/karaoke overlays |

---

## 2. Timestamp Integrity & Granularity Guarantees

Every exported transcript satisfies strict invariants enforced prior to PostgreSQL persistence (`backend/app/services/timestamp_alignment.py`):

1. **Strict Bounds:** `0.0 <= segment.start < segment.end <= media.duration_sec`
2. **Word Containment:** `segment.start <= word.start < word.end <= segment.end`
3. **Monotonic Ordering:**
   - Adjacent segments never move backward or overlap: `segment[i].start >= segment[i - 1].end`
   - Adjacent words never move backward or overlap: `word[j].start >= word[j - 1].end`
4. **Original Video Timeline Offset:** If a video container's audio stream starts at a non-zero offset (`audio_stream_offset_sec`), Whisper timestamps computed on `extracted.wav` are shifted onto the original media timeline and `audio_stream_offset_sec` is preserved in `source_media`.
5. **No Fabricated Word Timestamps:** Whisper Studio **never** invents word-level timestamps by evenly dividing segment durations. Instead, `timing_granularity` is reported honestly:
   - `"word"`: Every non-empty segment has aligned word timestamps.
   - `"partial"`: Some segments have word timestamps while others have segment-level bounds only.
   - `"segment"`: Word alignment was disabled or unavailable from the model.

---

## 3. Editing Timeline JSON (`timeline_json`, Schema `1.0.0`)

Designed for video editors, canvas/WebGL caption renderers, FFmpeg subtitle pipelines, and Remotion/web timeline players.

### Top-Level Structure

```json
{
  "schema_version": "1.0.0",
  "export_type": "editing_timeline",
  "exported_at": "2026-12-13T00:00:00+00:00",
  "source_media": { ... },
  "transcript": { ... },
  "styles": { ... },
  "overlays": [ ... ],
  "options": { ... }
}
```

### 3.1 `source_media`
Preserves exact provenance and timing base for frame-accurate NLE synchronization:

| Field | Type | Description |
| :--- | :--- | :--- |
| `media_file_id` | `UUID string` | Stable Whisper Studio media UUID |
| `filename` | `string` | Sanitized original filename |
| `sha256_hash` | `string (64 hex)` | Streaming SHA-256 digest of the immutable original file |
| `extracted_audio_path` | `string \| null` | Relative path to normalized 16 kHz mono WAV (`storage/extracted_audio/{id}/extracted.wav`) |
| `duration_sec` | `number \| null` | Container duration in seconds |
| `fps` | `number \| null` | Probed video frame rate (null for audio-only media) |
| `frame_duration_sec` | `number \| null` | `1 / fps` in seconds when `fps` is present |
| `time_base` | `"seconds"` | Primary timeline unit used by all `start`/`end` values |
| `time_base_rational` | `string` | Frame rational (`"1/30"`, `"1001/30000"`) or `"1/1000"` for audio-only |
| `audio_stream_offset_sec` | `number` | Probed container audio stream offset relative to video `t=0` |

### 3.2 `transcript`
- `result_id`, `job_id`, `detected_language`, `timing_granularity`, `word_timestamps_enabled`, `word_alignment_available`
- `segments`: Ordered array of segments, each containing `id`, `segment_index`, `start`, `end`, `duration`, `text`, `original_text`, `is_edited`, `speaker_id`, `avg_logprob`, `no_speech_prob`, `compression_ratio`, and `words[]`.

### 3.3 `styles` (Separated Visual Styling Metadata)
Visual styling is decoupled from caption text and timing in a top-level `styles` dictionary keyed by `style_id`. Built-in presets include:
- `sentence_default`: Standard bottom-center sentence caption box
- `word_default`: Center-lower single-word pop caption
- `karaoke_base`: Base caption styling for multi-word karaoke cues
- `karaoke_highlight`: Active-word highlight styling (`color`, `background_color`, `scale`)

Custom `TextOverlay.style_json` payloads are normalized and deduplicated into deterministic `custom_<hash>` entries in `styles`.

### 3.4 `overlays`
Each overlay references a `style_id` (and `highlight_style_id` for karaoke) inside `styles`:

| `overlay_type` | Description | Extra Fields |
| :--- | :--- | :--- |
| `sentence` | Phrase or sentence caption cue | `style_id` |
| `word` | Single-word timed caption cue (only when real word timings exist) | `style_id` |
| `karaoke` | Sentence cue with active-word highlight timeline | `style_id`, `highlight_style_id`, `highlight_granularity` (`"word" \| "segment"`), `word_highlights[]` |
| `custom` | User-authored timeline text overlay | `style_id` |

Passing `options_json: {"include_overlay_modes": ["sentence", "word", "karaoke"]}` in `POST /api/v1/exports` automatically appends generated non-destructive overlay tracks alongside any user-created `TextOverlay` rows.

---

## 4. Consumption Examples

### Python: Render Active Karaoke Word at Playhead `t`

```python
import json
from pathlib import Path

timeline = json.loads(Path("examples/sample_editing_timeline.timeline.json").read_text())
styles = timeline["styles"]

def active_karaoke_state(playhead_sec: float):
    for ov in timeline["overlays"]:
        if not ov["is_enabled"] or ov["overlay_type"] != "karaoke":
            continue
        if ov["start"] <= playhead_sec <= ov["end"]:
            base_style = styles[ov["style_id"]]
            hl_style = styles.get(ov.get("highlight_style_id", ""))
            active_word = next(
                (w for w in ov.get("word_highlights", []) if w["start"] <= playhead_sec <= w["end"]),
                None,
            )
            return {"cue": ov["text"], "base_style": base_style, "highlight_style": hl_style, "active_word": active_word}
    return None
```

### Converting Timeline Seconds to Frame Indices

```python
fps = timeline["source_media"]["fps"] or 30.0
offset = timeline["source_media"]["audio_stream_offset_sec"]

for seg in timeline["transcript"]["segments"]:
    start_frame = round(seg["start"] * fps)
    end_frame = round(seg["end"] * fps)
    print(f"Frames {start_frame}..{end_frame} (audio_offset={offset}s): {seg['text']}")
```

### FFmpeg Subtitle Burn-In (from `.srt` or `.vtt`)

```bash
ffmpeg -i source_video.mp4 -vf "subtitles=examples/sample_transcript.srt" -c:a copy output_subtitled.mp4
```
