import type { TranscriptSegmentResponse, TextOverlayResponse } from '../types/api';

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) return 'Unavailable';
  if (bytes === 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  const value = bytes / Math.pow(1024, i);
  return `${value.toFixed(i === 0 ? 0 : 2)} ${units[i]}`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return '—';
  const totalMs = Math.max(0, Math.round(seconds * 1000));
  const hrs = Math.floor(totalMs / 3_600_000);
  const mins = Math.floor((totalMs % 3_600_000) / 60_000);
  const secs = Math.floor((totalMs % 60_000) / 1000);
  const ms = totalMs % 1000;
  if (hrs > 0) {
    return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${String(ms).padStart(3, '0')}`;
  }
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${String(ms).padStart(3, '0')}`;
}

export function formatShortDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return '—';
  if (seconds < 60) return `${seconds.toFixed(2)}s`;
  const mins = Math.floor(seconds / 60);
  const rem = seconds % 60;
  return `${mins}m ${rem.toFixed(1)}s`;
}

export function formatSrtTime(seconds: number): string {
  const totalMs = Math.max(0, Math.round(seconds * 1000));
  const hrs = Math.floor(totalMs / 3_600_000);
  const mins = Math.floor((totalMs % 3_600_000) / 60_000);
  const secs = Math.floor((totalMs % 60_000) / 1000);
  const ms = totalMs % 1000;
  return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')},${String(ms).padStart(3, '0')}`;
}

export function formatVttTime(seconds: number): string {
  return formatSrtTime(seconds).replace(',', '.');
}

export function truncateMiddle(value: string, head = 8, tail = 6): string {
  if (!value || value.length <= head + tail + 3) return value;
  return `${value.slice(0, head)}…${value.slice(-tail)}`;
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function confidenceBadgeStyle(prob: number | null | undefined): string {
  if (prob === null || prob === undefined) {
    return 'bg-slate-800/70 text-slate-400 border-slate-700';
  }
  if (prob >= 0.9) return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
  if (prob >= 0.75) return 'bg-sky-500/15 text-sky-300 border-sky-500/30';
  if (prob >= 0.55) return 'bg-amber-500/15 text-amber-300 border-amber-500/30';
  return 'bg-red-500/15 text-red-300 border-red-500/30';
}

export function statusBadgeStyle(status: string): string {
  switch (status.toLowerCase()) {
    case 'completed':
    case 'ready':
    case 'ok':
    case 'online':
    case 'matched':
    case 'verified':
      return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
    case 'processing':
    case 'aligning':
    case 'busy':
    case 'queued':
    case 'validated':
    case 'uploaded':
      return 'bg-sky-500/15 text-sky-300 border-sky-500/30';
    case 'degraded':
    case 'stale':
    case 'cancelled':
      return 'bg-amber-500/15 text-amber-300 border-amber-500/30';
    case 'failed':
    case 'error':
    case 'down':
    case 'mismatch':
    case 'missing':
      return 'bg-red-500/15 text-red-300 border-red-500/30';
    default:
      return 'bg-slate-800 text-slate-300 border-slate-700';
  }
}

export function downloadTextFile(filename: string, content: string, mime = 'text/plain;charset=utf-8'): void {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export function buildLocalExportContent(
  format: 'json' | 'srt' | 'vtt' | 'txt' | 'csv' | 'timeline_json',
  options: {
    filename: string;
    mediaFileId: string;
    sha256Hash: string;
    durationSec: number | null;
    fps: number | null;
    audioOffsetSec: number;
    resultId: string;
    jobId: string;
    detectedLanguage: string | null;
    timingGranularity: string;
    segments: TranscriptSegmentResponse[];
    overlays: TextOverlayResponse[];
  },
): { content: string; ext: string; mime: string } {
  const { segments, overlays } = options;

  if (format === 'srt') {
    const content = segments
      .map(
        (seg, idx) =>
          `${idx + 1}\n${formatSrtTime(seg.start_sec)} --> ${formatSrtTime(seg.end_sec)}\n${seg.text.trim()}\n`,
      )
      .join('\n');
    return { content, ext: '.srt', mime: 'application/x-subrip' };
  }

  if (format === 'vtt') {
    const cues = segments
      .map(
        (seg) =>
          `${formatVttTime(seg.start_sec)} --> ${formatVttTime(seg.end_sec)}\n${seg.text.trim()}\n`,
      )
      .join('\n');
    return { content: `WEBVTT\n\n${cues}`, ext: '.vtt', mime: 'text/vtt' };
  }

  if (format === 'txt') {
    const content = segments
      .map((seg) => `[${formatDuration(seg.start_sec)} - ${formatDuration(seg.end_sec)}] ${seg.text.trim()}`)
      .join('\n');
    return { content, ext: '.txt', mime: 'text/plain' };
  }

  if (format === 'csv') {
    const header = 'segment_index,start_sec,end_sec,text,is_edited,avg_logprob';
    const rows = segments.map((s) => {
      const escaped = `"${s.text.replace(/"/g, '""')}"`;
      return `${s.segment_index},${s.start_sec.toFixed(3)},${s.end_sec.toFixed(3)},${escaped},${s.is_edited},${s.avg_logprob ?? ''}`;
    });
    return { content: [header, ...rows].join('\n'), ext: '.csv', mime: 'text/csv' };
  }

  if (format === 'timeline_json') {
    const payload = {
      schema_version: '1.0.0',
      export_type: 'editing_timeline',
      exported_at: new Date().toISOString(),
      source_media: {
        media_file_id: options.mediaFileId,
        filename: options.filename,
        sha256_hash: options.sha256Hash,
        duration_sec: options.durationSec,
        fps: options.fps,
        frame_duration_sec: options.fps ? Number((1 / options.fps).toFixed(6)) : null,
        time_base: 'seconds',
        time_base_rational: options.fps ? `1/${Math.round(options.fps)}` : '1/1000',
        audio_stream_offset_sec: options.audioOffsetSec,
      },
      transcript: {
        result_id: options.resultId,
        job_id: options.jobId,
        detected_language: options.detectedLanguage,
        timing_granularity: options.timingGranularity,
        word_timestamps_enabled: segments.some((s) => s.words.length > 0),
        segments: segments.map((s) => ({
          id: s.id,
          segment_index: s.segment_index,
          start: s.start_sec,
          end: s.end_sec,
          duration: Number((s.end_sec - s.start_sec).toFixed(4)),
          text: s.text,
          original_text: s.original_text,
          is_edited: s.is_edited,
          avg_logprob: s.avg_logprob,
          no_speech_prob: s.no_speech_prob,
          words: s.words.map((w) => ({
            id: w.id,
            word_index: w.word_index,
            word: w.word,
            start: w.start_sec,
            end: w.end_sec,
            duration: Number((w.end_sec - w.start_sec).toFixed(4)),
            probability: w.probability,
            is_edited: w.is_edited,
          })),
        })),
      },
      styles: {
        sentence_default: {
          style_id: 'sentence_default',
          font_family: 'Inter',
          font_size_px: 32,
          color: '#F8FAFC',
          background_color: 'rgba(15, 23, 42, 0.78)',
        },
        karaoke_base: {
          style_id: 'karaoke_base',
          font_family: 'Inter',
          font_size_px: 36,
          color: '#CBD5E1',
          background_color: 'rgba(2, 6, 23, 0.80)',
        },
        karaoke_highlight: {
          style_id: 'karaoke_highlight',
          color: '#38BDF8',
          scale: 1.06,
        },
      },
      overlays: overlays.map((o) => ({
        id: o.id,
        overlay_type: o.overlay_type,
        track_index: o.track_index,
        start: o.start_sec,
        end: o.end_sec,
        text: o.text,
        is_enabled: o.is_enabled,
        style_id: o.overlay_type === 'karaoke' ? 'karaoke_base' : 'sentence_default',
        style_json: o.style_json,
      })),
    };
    return {
      content: JSON.stringify(payload, null, 2),
      ext: '.timeline.json',
      mime: 'application/json',
    };
  }

  return {
    content: JSON.stringify(
      {
        schema_version: '1.0.0',
        result_id: options.resultId,
        job_id: options.jobId,
        detected_language: options.detectedLanguage,
        timing_granularity: options.timingGranularity,
        segments,
      },
      null,
      2,
    ),
    ext: '.json',
    mime: 'application/json',
  };
}
