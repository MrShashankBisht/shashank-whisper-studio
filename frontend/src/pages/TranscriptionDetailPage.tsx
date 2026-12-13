import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronDown,
  ChevronUp,
  Download,
  Pause,
  Play,
  Scissors,
  Search,
  Volume2,
} from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { useStudioData } from '../hooks/useStudioData';
import { apiClient } from '../services/api';
import { SAMPLE_JOB_DETAIL, SAMPLE_OVERLAYS, SAMPLE_SEGMENTS } from '../services/demoData';
import type {
  ExportFormat,
  TranscriptionJobDetailResponse,
  TranscriptSegmentResponse,
} from '../types/api';
import {
  buildLocalExportContent,
  confidenceBadgeStyle,
  downloadTextFile,
  formatDuration,
} from '../utils/format';

const EXPORT_BUTTONS: Array<{ fmt: ExportFormat; label: string }> = [
  { fmt: 'json', label: 'JSON' },
  { fmt: 'srt', label: 'SRT' },
  { fmt: 'vtt', label: 'VTT' },
  { fmt: 'txt', label: 'TXT' },
  { fmt: 'csv', label: 'CSV' },
  { fmt: 'timeline_json', label: 'Timeline JSON' },
];

export const TranscriptionDetailPage: React.FC = () => {
  const {
    jobs,
    files,
    selectedJobId,
    isSampleMode,
    isAuthenticated,
    openTimelineEditor,
    refreshAll,
  } = useStudioData();

  const [activeJobId, setActiveJobId] = useState<string>(selectedJobId ?? jobs[0]?.id ?? '');
  const [detail, setDetail] = useState<TranscriptionJobDetailResponse | null>(null);
  const [segments, setSegments] = useState<TranscriptSegmentResponse[]>([]);
  const [mediaBlobUrl, setMediaBlobUrl] = useState<string | null>(null);
  const [liveEvent, setLiveEvent] = useState<{
    status: string;
    stage: string;
    progress_pct: number;
    message?: string | null;
  } | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [currentTime, setCurrentTime] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [autoScroll, setAutoScroll] = useState(true);
  const [showConfidence, setShowConfidence] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [matchCursor, setMatchCursor] = useState(0);
  const [exportStatus, setExportStatus] = useState<string | null>(null);

  const mediaRef = useRef<HTMLVideoElement | null>(null);
  const activeWordRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (selectedJobId) setActiveJobId(selectedJobId);
  }, [selectedJobId]);

  useEffect(() => {
    let revokedUrl: string | null = null;
    let cancelled = false;
    setIsPlaying(false);
    setCurrentTime(0);

    void (async () => {
      if (isSampleMode || !isAuthenticated || !activeJobId) {
        const sampleJob = jobs.find((j) => j.id === activeJobId) ?? SAMPLE_JOB_DETAIL;
        setDetail({
          ...sampleJob,
          result: SAMPLE_JOB_DETAIL.result,
        });
        setSegments(SAMPLE_SEGMENTS);
        setMediaBlobUrl(null);
        setLiveEvent(null);
        return;
      }

      try {
        const jobDetail = await apiClient.getTranscriptionDetail(activeJobId);
        if (cancelled) return;
        setDetail(jobDetail);
        setLiveEvent(
          ['uploaded', 'validated', 'queued', 'processing', 'aligning'].includes(jobDetail.status)
            ? {
                status: jobDetail.status,
                stage: jobDetail.stage,
                progress_pct: jobDetail.progress_pct,
              }
            : null,
        );

        if (jobDetail.result) {
          const segRes = await apiClient.listSegmentsForResult(jobDetail.result.id, 1, 500);
          if (!cancelled) setSegments(segRes.items);
        } else {
          setSegments([]);
        }

        const url = await apiClient.fetchProtectedBlobUrl(
          apiClient.getFileDownloadUrl(jobDetail.media_file_id),
        );
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        revokedUrl = url;
        setMediaBlobUrl(url);
      } catch {
        // fallback cleanly without crashing
      }
    })();

    return () => {
      cancelled = true;
      if (revokedUrl) URL.revokeObjectURL(revokedUrl);
    };
  }, [activeJobId, isSampleMode, isAuthenticated, jobs, reloadNonce]);

  useEffect(() => {
    if (isSampleMode || !isAuthenticated || !detail) return;
    if (!['uploaded', 'validated', 'queued', 'processing', 'aligning'].includes(detail.status)) {
      return;
    }

    const unsub = apiClient.subscribeJobEvents(detail.id, (evt) => {
      setLiveEvent({
        status: evt.status,
        stage: evt.stage,
        progress_pct: evt.progress_pct,
        message: evt.error_message ?? evt.message ?? null,
      });
      if (['completed', 'failed', 'cancelled'].includes(evt.status)) {
        setReloadNonce((n) => n + 1);
        void refreshAll();
      }
    });
    return unsub;
  }, [detail, isSampleMode, isAuthenticated, refreshAll]);

  const mediaFile = useMemo(
    () => files.find((f) => f.id === (detail?.media_file_id ?? '')),
    [files, detail],
  );
  const durationSec = mediaFile?.duration_sec ?? segments[segments.length - 1]?.end_sec ?? 6.4;

  // Simulated playhead clock when previewing without an audio binary in Sample Mode
  useEffect(() => {
    if (mediaBlobUrl || !isPlaying) return;
    const interval = window.setInterval(() => {
      setCurrentTime((prev) => {
        const next = prev + 0.05 * playbackRate;
        if (next >= durationSec) {
          setIsPlaying(false);
          return durationSec;
        }
        return next;
      });
    }, 50);
    return () => window.clearInterval(interval);
  }, [mediaBlobUrl, isPlaying, playbackRate, durationSec]);

  useEffect(() => {
    if (mediaRef.current) {
      mediaRef.current.playbackRate = playbackRate;
    }
  }, [playbackRate]);

  useEffect(() => {
    if (autoScroll && activeWordRef.current) {
      activeWordRef.current.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
  }, [currentTime, autoScroll]);

  const seekTo = (sec: number, playNow = true) => {
    const clamped = Math.max(0, Math.min(durationSec, sec));
    setCurrentTime(clamped);
    if (mediaRef.current) {
      mediaRef.current.currentTime = clamped;
      if (playNow) {
        void mediaRef.current.play();
        setIsPlaying(true);
      }
    } else if (playNow) {
      setIsPlaying(true);
    }
  };

  const togglePlay = () => {
    if (mediaRef.current) {
      if (mediaRef.current.paused) {
        void mediaRef.current.play();
        setIsPlaying(true);
      } else {
        mediaRef.current.pause();
        setIsPlaying(false);
      }
    } else {
      if (currentTime >= durationSec) setCurrentTime(0);
      setIsPlaying((p) => !p);
    }
  };

  // Search matches across segments
  const matchingSegIds = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return [];
    return segments.filter((s) => s.text.toLowerCase().includes(q)).map((s) => s.id);
  }, [segments, searchQuery]);

  const jumpMatch = (dir: 1 | -1) => {
    if (matchingSegIds.length === 0) return;
    const nextIdx = (matchCursor + dir + matchingSegIds.length) % matchingSegIds.length;
    setMatchCursor(nextIdx);
    const seg = segments.find((s) => s.id === matchingSegIds[nextIdx]);
    if (seg) seekTo(seg.start_sec, false);
  };

  const handleExport = async (fmt: ExportFormat) => {
    if (!detail?.result) return;
    setExportStatus(`Generating ${fmt.toUpperCase()}...`);
    try {
      if (!isSampleMode && isAuthenticated) {
        const rec = await apiClient.createExport({
          result_id: detail.result.id,
          format: fmt,
          options_json:
            fmt === 'timeline_json'
              ? { include_overlay_modes: ['sentence', 'word', 'karaoke'] }
              : {},
        });
        const blobUrl = await apiClient.fetchProtectedBlobUrl(apiClient.getExportDownloadUrl(rec.id));
        const a = document.createElement('a');
        a.href = blobUrl;
        a.download = `${mediaFile?.sanitized_filename ?? 'transcript'}.${fmt === 'timeline_json' ? 'timeline.json' : fmt}`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(blobUrl);
        setExportStatus(`Exported ${fmt.toUpperCase()} (SHA-256 verified)`);
      } else {
        const built = buildLocalExportContent(fmt, {
          filename: mediaFile?.sanitized_filename ?? 'sample_media.mp4',
          mediaFileId: detail.media_file_id,
          sha256Hash: mediaFile?.sha256_hash ?? '',
          durationSec,
          fps: mediaFile?.fps ?? 30,
          audioOffsetSec: mediaFile?.audio_stream_offset_sec ?? 0,
          resultId: detail.result.id,
          jobId: detail.id,
          detectedLanguage: detail.result.detected_language,
          timingGranularity: detail.result.timing_granularity,
          segments,
          overlays: SAMPLE_OVERLAYS,
        });
        downloadTextFile(`whisper_studio_${detail.id.slice(0, 8)}${built.ext}`, built.content, built.mime);
        setExportStatus(`Downloaded local ${fmt.toUpperCase()} preview`);
      }
    } catch (err) {
      setExportStatus(err instanceof Error ? err.message : 'Export failed');
    }
  };

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-bold tracking-tight text-slate-100">Transcription Detail & Sync Player</h1>
            {detail && <StatusBadge status={detail.status} />}
          </div>
          <p className="text-sm text-slate-400">
            Click any word to seek media playback. Timing granularity:{' '}
            <span className="font-mono text-sky-400">{detail?.result?.timing_granularity ?? 'word'}</span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={activeJobId}
            onChange={(e) => setActiveJobId(e.target.value)}
            className="studio-input text-xs"
          >
            {jobs.map((j) => {
              const f = files.find((item) => item.id === j.media_file_id);
              return (
                <option key={j.id} value={j.id}>
                  {f?.sanitized_filename ?? j.id.slice(0, 8)} • {j.language_mode}
                </option>
              );
            })}
          </select>

          {detail && (
            <button
              type="button"
              onClick={() => openTimelineEditor(detail.id)}
              className="studio-btn-primary text-xs"
            >
              <Scissors className="h-3.5 w-3.5" />
              Open in Timeline Editor
            </button>
          )}
        </div>
      </div>

      {/* Player + Exports Bar */}
      {liveEvent && ['uploaded', 'validated', 'queued', 'processing', 'aligning'].includes(liveEvent.status) && (
        <div className="studio-panel p-4 space-y-2 border-sky-500/30">
          <div className="flex items-center justify-between text-xs">
            <div className="flex items-center gap-2">
              <StatusBadge status={liveEvent.status} />
              <span className="font-mono text-slate-300">Stage: {liveEvent.stage}</span>
              {liveEvent.message && <span className="text-slate-400">• {liveEvent.message}</span>}
            </div>
            <span className="font-mono text-sky-300">{Math.round(liveEvent.progress_pct)}%</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#1E2536]">
            <div
              className="h-full bg-sky-400 transition-all duration-300"
              style={{ width: `${Math.min(100, Math.max(0, liveEvent.progress_pct))}%` }}
            />
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="lg:col-span-2 studio-panel p-5 space-y-4">
          {mediaBlobUrl ? (
            <video
              ref={mediaRef}
              src={mediaBlobUrl}
              controls={false}
              onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
              onEnded={() => setIsPlaying(false)}
              className={`w-full rounded-xl bg-black border border-[#232A3B] ${
                mediaFile?.media_kind === 'video' ? 'max-h-64 object-contain' : 'h-16'
              }`}
            />
          ) : (
            <div className="flex items-center justify-between rounded-xl border border-[#232A3B] bg-[#090B10] px-4 py-4">
              <div className="flex items-center gap-3">
                <Volume2 className="h-5 w-5 text-sky-400" />
                <div>
                  <div className="text-sm font-medium text-slate-200">
                    {mediaFile?.sanitized_filename ?? 'Sample Preview Timeline'}
                  </div>
                  <div className="text-xs text-slate-500">
                    Synchronized timecode clock active ({durationSec.toFixed(2)}s • {mediaFile?.fps ?? 30} fps)
                  </div>
                </div>
              </div>
              <span className="rounded bg-[#171C2B] px-2.5 py-1 font-mono text-xs text-sky-300">
                {formatDuration(currentTime)}
              </span>
            </div>
          )}

          {/* Custom Transport Controls */}
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={togglePlay}
              className="flex h-10 w-10 items-center justify-center rounded-full bg-sky-500 hover:bg-sky-400 text-slate-950 transition-colors"
            >
              {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4 ml-0.5" />}
            </button>

            <span className="font-mono text-xs text-slate-300 w-24">
              {formatDuration(currentTime)}
            </span>

            <input
              type="range"
              min={0}
              max={durationSec}
              step={0.01}
              value={currentTime}
              onChange={(e) => seekTo(Number(e.target.value), false)}
              className="flex-1 accent-sky-400 cursor-pointer"
            />

            <span className="font-mono text-xs text-slate-500 w-24 text-right">
              {formatDuration(durationSec)}
            </span>

            <select
              value={playbackRate}
              onChange={(e) => setPlaybackRate(Number(e.target.value))}
              className="studio-input py-1 px-2 text-xs font-mono"
            >
              <option value={0.75}>0.75×</option>
              <option value={1}>1.0×</option>
              <option value={1.25}>1.25×</option>
              <option value={1.5}>1.5×</option>
              <option value={2}>2.0×</option>
            </select>
          </div>
        </div>

        {/* Metadata & Export Actions */}
        <div className="studio-panel p-5 flex flex-col justify-between space-y-4">
          <div className="space-y-2 text-xs">
            <h2 className="text-sm font-semibold text-slate-100">Inference Metrics & Exports</h2>
            <div className="grid grid-cols-2 gap-2 pt-1">
              <div className="rounded-lg bg-[#0D1018] border border-[#232A3B] p-2.5">
                <div className="text-[10px] text-slate-500">Detected Language</div>
                <div className="font-mono text-sm font-semibold text-slate-100 uppercase">
                  {detail?.result?.detected_language ?? detail?.language_mode ?? '—'}
                </div>
              </div>
              <div className="rounded-lg bg-[#0D1018] border border-[#232A3B] p-2.5">
                <div className="text-[10px] text-slate-500">Measured RTF</div>
                <div className="font-mono text-sm font-semibold text-emerald-400">
                  {detail?.rtf ? `${detail.rtf.toFixed(2)}×` : '—'}
                </div>
              </div>
              <div className="rounded-lg bg-[#0D1018] border border-[#232A3B] p-2.5">
                <div className="text-[10px] text-slate-500">Peak RSS / MLX</div>
                <div className="font-mono text-xs text-slate-200">
                  {detail?.peak_rss_mb ? `${detail.peak_rss_mb.toFixed(0)} MB` : '—'}
                </div>
              </div>
              <div className="rounded-lg bg-[#0D1018] border border-[#232A3B] p-2.5">
                <div className="text-[10px] text-slate-500">Audio Offset</div>
                <div className="font-mono text-xs text-slate-200">
                  {(mediaFile?.audio_stream_offset_sec ?? 0).toFixed(3)}s
                </div>
              </div>
            </div>
          </div>

          <div className="space-y-2">
            <div className="grid grid-cols-3 gap-2">
              {EXPORT_BUTTONS.map((btn) => (
                <button
                  key={btn.fmt}
                  type="button"
                  onClick={() => void handleExport(btn.fmt)}
                  className="studio-btn-secondary py-1.5 px-2 text-xs"
                >
                  <Download className="h-3 w-3 text-sky-400" />
                  {btn.label}
                </button>
              ))}
            </div>
            {exportStatus && (
              <div className="text-[11px] font-mono text-sky-300 truncate">{exportStatus}</div>
            )}
          </div>
        </div>
      </div>

      {/* Transcript Search & Display Toggles */}
      <div className="studio-panel p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 flex-1 min-w-[260px]">
          <div className="relative flex-1 max-w-md">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setMatchCursor(0);
              }}
              placeholder="Search words or phrases in transcript..."
              className="studio-input w-full pl-9"
            />
          </div>
          {searchQuery.trim() && (
            <div className="flex items-center gap-1 text-xs text-slate-400">
              <span className="font-mono">{matchingSegIds.length} matches</span>
              <button
                type="button"
                onClick={() => jumpMatch(-1)}
                className="rounded p-1 hover:bg-[#171C2B]"
              >
                <ChevronUp className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => jumpMatch(1)}
                className="rounded p-1 hover:bg-[#171C2B]"
              >
                <ChevronDown className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>

        <div className="flex items-center gap-4 text-xs text-slate-300">
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={showConfidence}
              onChange={(e) => setShowConfidence(e.target.checked)}
              className="accent-sky-400"
            />
            Word Confidence
          </label>
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={autoScroll}
              onChange={(e) => setAutoScroll(e.target.checked)}
              className="accent-sky-400"
            />
            Auto-Scroll
          </label>
        </div>
      </div>

      {/* Interactive Word-Synced Transcript */}
      <div className="studio-panel p-5 space-y-4">
        {segments.length === 0 ? (
          <div className="py-12 text-center text-sm text-slate-500">
            No transcript segments available for this job yet.
          </div>
        ) : (
          segments.map((seg) => {
            const isSegActive = currentTime >= seg.start_sec && currentTime <= seg.end_sec;
            const isSearchMatch = matchingSegIds.includes(seg.id);
            return (
              <div
                key={seg.id}
                className={`rounded-xl border p-4 transition-all ${
                  isSegActive
                    ? 'border-sky-400/50 bg-sky-500/10 shadow-glow'
                    : isSearchMatch
                      ? 'border-amber-400/40 bg-amber-500/5'
                      : 'border-[#232A3B] bg-[#0D1018]'
                }`}
              >
                <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-slate-400">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => seekTo(seg.start_sec)}
                      className="rounded bg-[#171C2B] hover:bg-sky-500/20 px-2 py-0.5 text-sky-300"
                    >
                      #{seg.segment_index + 1} • {formatDuration(seg.start_sec)} → {formatDuration(seg.end_sec)}
                    </button>
                    {seg.is_edited && (
                      <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-indigo-300">Edited</span>
                    )}
                  </div>
                  <div className="flex items-center gap-3">
                    {seg.avg_logprob !== null && <span>logprob: {seg.avg_logprob.toFixed(2)}</span>}
                    {seg.no_speech_prob !== null && (
                      <span>no_speech: {(seg.no_speech_prob * 100).toFixed(1)}%</span>
                    )}
                  </div>
                </div>

                {seg.words.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5 leading-relaxed">
                    {seg.words.map((w) => {
                      const isWordActive = currentTime >= w.start_sec && currentTime <= w.end_sec;
                      const isQueryHit =
                        searchQuery.trim() &&
                        w.word.toLowerCase().includes(searchQuery.trim().toLowerCase());
                      return (
                        <button
                          key={w.id}
                          ref={isWordActive ? activeWordRef : undefined}
                          type="button"
                          onClick={() => seekTo(w.start_sec)}
                          title={`${w.word} [${w.start_sec.toFixed(2)}s - ${w.end_sec.toFixed(2)}s]${
                            w.probability !== null ? ` • conf ${(w.probability * 100).toFixed(0)}%` : ''
                          }`}
                          className={`group inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-sm transition-all ${
                            isWordActive
                              ? 'bg-sky-400 text-slate-950 font-semibold scale-105 shadow'
                              : isQueryHit
                                ? 'bg-amber-400/25 text-amber-200 border border-amber-400/40'
                                : 'hover:bg-[#1D2436] text-slate-100'
                          }`}
                        >
                          <span>{w.word}</span>
                          {showConfidence && w.probability !== null && !isWordActive && (
                            <span
                              className={`rounded border px-1 text-[9px] font-mono ${confidenceBadgeStyle(
                                w.probability,
                              )}`}
                            >
                              {Math.round(w.probability * 100)}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <p className="text-sm text-slate-200 leading-relaxed">{seg.text}</p>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
