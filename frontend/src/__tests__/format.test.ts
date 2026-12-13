import { describe, expect, it } from 'vitest';
import { SAMPLE_FILES, SAMPLE_OVERLAYS, SAMPLE_SEGMENTS } from '../services/demoData';
import {
  buildLocalExportContent,
  confidenceBadgeStyle,
  formatBytes,
  formatDuration,
  formatShortDuration,
  formatSrtTime,
  formatVttTime,
  statusBadgeStyle,
  truncateMiddle,
} from '../utils/format';

describe('format utilities', () => {
  it('formats byte counts cleanly and reports Unavailable for nullish values', () => {
    expect(formatBytes(null)).toBe('Unavailable');
    expect(formatBytes(undefined)).toBe('Unavailable');
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1024 * 1024 * 2.5)).toBe('2.50 MB');
  });

  it('formats media, SRT, and VTT timestamps accurately', () => {
    expect(formatDuration(null)).toBe('—');
    expect(formatDuration(65.432)).toBe('01:05.432');
    expect(formatDuration(3661.5)).toBe('01:01:01.500');
    expect(formatShortDuration(12.345)).toBe('12.35s');
    expect(formatShortDuration(125)).toBe('2m 5.0s');
    expect(formatSrtTime(3661.25)).toBe('01:01:01,250');
    expect(formatVttTime(3661.25)).toBe('01:01:01.250');
  });

  it('truncates long hashes/UUIDs and resolves status/confidence styles', () => {
    const hash = '2b03dee48620237d6ffdbdc90be48bee5e681b3499d3249d6e73dca58da0592f';
    expect(truncateMiddle(hash, 8, 6)).toBe('2b03dee4…a0592f');
    expect(statusBadgeStyle('completed')).toContain('emerald');
    expect(statusBadgeStyle('failed')).toContain('red');
    expect(statusBadgeStyle('cancelled')).toContain('amber');
    expect(confidenceBadgeStyle(0.95)).toContain('emerald');
    expect(confidenceBadgeStyle(null)).toContain('slate');
  });

  it('builds valid SRT, VTT, CSV, and versioned Timeline JSON exports', () => {
    const baseOpts = {
      filename: SAMPLE_FILES[0].sanitized_filename,
      mediaFileId: SAMPLE_FILES[0].id,
      sha256Hash: SAMPLE_FILES[0].sha256_hash,
      durationSec: SAMPLE_FILES[0].duration_sec,
      fps: SAMPLE_FILES[0].fps,
      audioOffsetSec: SAMPLE_FILES[0].audio_stream_offset_sec,
      resultId: '22222222-2222-4222-8222-222222222222',
      jobId: '33333333-3333-4333-8333-333333333333',
      detectedLanguage: 'en',
      timingGranularity: 'word',
      segments: SAMPLE_SEGMENTS,
      overlays: SAMPLE_OVERLAYS,
    };

    const srt = buildLocalExportContent('srt', baseOpts);
    expect(srt.ext).toBe('.srt');
    expect(srt.content).toContain('00:00:00,120 --> 00:00:02,950');
    expect(srt.content).toContain('Namaste, welcome to Whisper Studio on Apple Silicon.');

    const vtt = buildLocalExportContent('vtt', baseOpts);
    expect(vtt.content.startsWith('WEBVTT')).toBe(true);
    expect(vtt.content).toContain('00:00:00.120 --> 00:00:02.950');

    const csv = buildLocalExportContent('csv', baseOpts);
    expect(csv.content.split('\n')).toHaveLength(3);

    const tl = buildLocalExportContent('timeline_json', baseOpts);
    const parsed = JSON.parse(tl.content);
    expect(parsed.schema_version).toBe('1.0.0');
    expect(parsed.export_type).toBe('editing_timeline');
    expect(parsed.source_media.audio_stream_offset_sec).toBe(0.12);
    expect(parsed.transcript.segments).toHaveLength(2);
    expect(parsed.overlays).toHaveLength(3);
  });
});
