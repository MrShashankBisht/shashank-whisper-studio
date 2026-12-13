import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  CheckCircle2,
  Download,
  Eye,
  EyeOff,
  GitMerge,
  History,
  Layers,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Save,
  Scissors,
  Trash2,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { useStudioData } from '../hooks/useStudioData';
import { apiClient } from '../services/api';
import {
  SAMPLE_JOB_DETAIL,
  SAMPLE_OVERLAYS,
  SAMPLE_REVISIONS,
  SAMPLE_SEGMENTS,
} from '../services/demoData';
import { WaveformCanvas } from '../timeline/WaveformCanvas';
import type {
  OverlayType,
  TextOverlayResponse,
  TimelineRevisionResponse,
  TranscriptSegmentResponse,
} from '../types/api';
import { buildLocalExportContent, downloadTextFile, formatDuration, formatTimestamp } from '../utils/format';

export const TimelineEditorPage: React.FC = () => {
  const { jobs, files, selectedJobId, isSampleMode, isAuthenticated } = useStudioData();

  const [activeJobId, setActiveJobId] = useState<string>(selectedJobId ?? jobs[0]?.id ?? '');
  const [resultId, setResultId] = useState<string>(SAMPLE_JOB_DETAIL.result?.id ?? '');
  const [segments, setSegments] = useState<TranscriptSegmentResponse[]>(SAMPLE_SEGMENTS);
  const [overlays, setOverlays] = useState<TextOverlayResponse[]>(SAMPLE_OVERLAYS);
  const [revisions, setRevisions] = useState<TimelineRevisionResponse[]>(SAMPLE_REVISIONS);
  const [mediaUrl, setMediaUrl] = useState<string | null>(null);

  const [selectedSegId, setSelectedSegId] = useState<string>(SAMPLE_SEGMENTS[0]?.id ?? '');
  const [editText, setEditText] = useState('');
  const [editStart, setEditStart] = useState(0);
  const [editEnd, setEditEnd] = useState(0);

  const [currentTime, setCurrentTime] = useState(0.4);
  const [isPlaying, setIsPlaying] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [showRevisions, setShowRevisions] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const mediaRef = useRef<HTMLVideoElement | null>(null);

  // New Overlay Form State
  const [newOverlayType, setNewOverlayType] = useState<OverlayType>('sentence');
  const [newOverlayText, setNewOverlayText] = useState('');
  const [newOverlayTrack, setNewOverlayTrack] = useState(0);

  useEffect(() => {
    if (selectedJobId) setActiveJobId(selectedJobId);
  }, [selectedJobId]);

  useEffect(() => {
    let revokedUrl: string | null = null;
    let cancelled = false;
    setIsPlaying(false);

    void (async () => {
      if (isSampleMode || !isAuthenticated || !activeJobId) {
        setResultId(SAMPLE_JOB_DETAIL.result?.id ?? '');
        setSegments(SAMPLE_SEGMENTS);
        setOverlays(SAMPLE_OVERLAYS);
        setRevisions(SAMPLE_REVISIONS);
        setSelectedSegId(SAMPLE_SEGMENTS[0]?.id ?? '');
        setMediaUrl(null);
        return;
      }
      try {
        const jobDetail = await apiClient.getTranscriptionDetail(activeJobId);
        if (cancelled) return;
        if (!jobDetail.result) {
          setResultId('');
          setSegments([]);
          setOverlays([]);
          setRevisions([]);
          setSelectedSegId('');
          setMediaUrl(null);
          return;
        }
        const rId = jobDetail.result.id;
        setResultId(rId);
        const [segRes, ovRes, revRes, blobUrl] = await Promise.all([
          apiClient.listSegmentsForResult(rId, 1, 500),
          apiClient.listOverlaysForResult(rId),
          apiClient.listRevisionsForResult(rId),
          apiClient.fetchProtectedBlobUrl(apiClient.getFileDownloadUrl(jobDetail.media_file_id)).catch(() => null),
        ]);
        if (cancelled) {
          if (blobUrl) URL.revokeObjectURL(blobUrl);
          return;
        }
        revokedUrl = blobUrl;
        setMediaUrl(blobUrl);
        setSegments(segRes.items);
        setOverlays(ovRes);
        setRevisions(revRes);
        setCurrentTime(0);
        if (segRes.items[0]) setSelectedSegId(segRes.items[0].id);
      } catch {
        // leave current state
      }
    })();

    return () => {
      cancelled = true;
      if (revokedUrl) URL.revokeObjectURL(revokedUrl);
    };
  }, [activeJobId, isSampleMode, isAuthenticated]);

  const activeJob = useMemo(() => jobs.find((j) => j.id === activeJobId) ?? SAMPLE_JOB_DETAIL, [jobs, activeJobId]);
  const mediaFile = useMemo(
    () => files.find((f) => f.id === activeJob.media_file_id),
    [files, activeJob],
  );
  const durationSec = Math.max(
    mediaFile?.duration_sec ?? 0,
    segments[segments.length - 1]?.end_sec ?? 0,
    6.4,
  );

  const selectedSegment = useMemo(
    () => segments.find((s) => s.id === selectedSegId) ?? segments[0] ?? null,
    [segments, selectedSegId],
  );

  useEffect(() => {
    if (selectedSegment) {
      setEditText(selectedSegment.text);
      setEditStart(selectedSegment.start_sec);
      setEditEnd(selectedSegment.end_sec);
    }
  }, [selectedSegment]);

  // Simulated playback timer only when no real media binary is attached (e.g. Sample Mode)
  useEffect(() => {
    if (mediaUrl || !isPlaying) return;
    const timer = window.setInterval(() => {
      setCurrentTime((t) => {
        if (t + 0.05 >= durationSec) {
          setIsPlaying(false);
          return durationSec;
        }
        return t + 0.05;
      });
    }, 50);
    return () => window.clearInterval(timer);
  }, [mediaUrl, isPlaying, durationSec]);

  const seekTo = (sec: number) => {
    const clamped = Math.max(0, Math.min(durationSec, sec));
    setCurrentTime(clamped);
    if (mediaRef.current) {
      mediaRef.current.currentTime = clamped;
    }
  };

  const togglePlayback = () => {
    if (mediaRef.current) {
      if (mediaRef.current.paused) {
        if (mediaRef.current.currentTime >= durationSec) {
          mediaRef.current.currentTime = 0;
        }
        void mediaRef.current.play();
        setIsPlaying(true);
      } else {
        mediaRef.current.pause();
        setIsPlaying(false);
      }
      return;
    }
    if (currentTime >= durationSec) setCurrentTime(0);
    setIsPlaying((p) => !p);
  };

  const recordLocalRevision = (
    summary: string,
    nextSegments: TranscriptSegmentResponse[],
    nextOverlays: TextOverlayResponse[],
  ) => {
    const nextNum = (revisions[0]?.revision_number ?? 0) + 1;
    const rev: TimelineRevisionResponse = {
      id: crypto.randomUUID(),
      result_id: resultId,
      project_id: activeJob.project_id,
      created_by_id: null,
      parent_revision_id: revisions[0]?.id ?? null,
      revision_number: nextNum,
      summary,
      snapshot_json: {
        segments: nextSegments.map((s) => ({
          id: s.id,
          segment_index: s.segment_index,
          start_sec: s.start_sec,
          end_sec: s.end_sec,
          text: s.text,
          is_edited: s.is_edited,
        })),
        overlays: nextOverlays.map((o) => ({
          id: o.id,
          overlay_type: o.overlay_type,
          text: o.text,
          start_sec: o.start_sec,
          end_sec: o.end_sec,
          track_index: o.track_index,
          is_enabled: o.is_enabled,
        })),
      },
      created_at: new Date().toISOString(),
    };
    setRevisions((prev) => [rev, ...prev]);
  };

  const handleSaveSegment = async () => {
    if (!selectedSegment) return;
    if (editEnd <= editStart) {
      setNotice('Error: Segment end_sec must be strictly greater than start_sec.');
      return;
    }

    if (!isSampleMode && isAuthenticated) {
      try {
        const updated = await apiClient.updateSegment(selectedSegment.id, {
          text: editText,
          start_sec: editStart,
          end_sec: editEnd,
          summary: `Edited segment #${selectedSegment.segment_index + 1}`,
        });
        setSegments((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
        const revs = await apiClient.listRevisionsForResult(resultId);
        setRevisions(revs);
        setNotice('Saved segment revision to PostgreSQL.');
        return;
      } catch (err) {
        setNotice(err instanceof Error ? err.message : 'Segment update failed.');
        return;
      }
    }

    const next = segments.map((s) =>
      s.id === selectedSegment.id
        ? {
            ...s,
            text: editText.trim(),
            start_sec: editStart,
            end_sec: editEnd,
            is_edited: editText.trim() !== s.original_text || editStart !== s.start_sec || editEnd !== s.end_sec,
          }
        : s,
    );
    setSegments(next);
    recordLocalRevision(`Edited segment #${selectedSegment.segment_index + 1}`, next, overlays);
    setNotice('Recorded non-destructive segment revision.');
  };

  const handleSplitSegment = () => {
    if (!selectedSegment) return;
    const splitTime =
      currentTime > selectedSegment.start_sec + 0.15 && currentTime < selectedSegment.end_sec - 0.15
        ? Number(currentTime.toFixed(3))
        : Number(((selectedSegment.start_sec + selectedSegment.end_sec) / 2).toFixed(3));

    const leftWords = selectedSegment.words.filter((w) => w.end_sec <= splitTime);
    const rightWords = selectedSegment.words.filter((w) => w.start_sec >= splitTime);

    const wordsArr = selectedSegment.text.trim().split(/\s+/);
    const midIdx = Math.max(1, Math.floor(wordsArr.length / 2));
    const leftText =
      leftWords.length > 0 ? leftWords.map((w) => w.word).join(' ') : wordsArr.slice(0, midIdx).join(' ');
    const rightText =
      rightWords.length > 0 ? rightWords.map((w) => w.word).join(' ') : wordsArr.slice(midIdx).join(' ');

    const segA: TranscriptSegmentResponse = {
      ...selectedSegment,
      end_sec: splitTime,
      text: leftText || selectedSegment.text,
      is_edited: true,
      words: leftWords,
    };
    const segB: TranscriptSegmentResponse = {
      ...selectedSegment,
      id: crypto.randomUUID(),
      start_sec: splitTime,
      text: rightText || selectedSegment.text,
      is_edited: true,
      words: rightWords,
    };

    const idx = segments.findIndex((s) => s.id === selectedSegment.id);
    const next = [
      ...segments.slice(0, idx),
      segA,
      segB,
      ...segments.slice(idx + 1),
    ].map((s, i) => ({ ...s, segment_index: i }));

    setSegments(next);
    setSelectedSegId(segA.id);
    recordLocalRevision(`Split segment #${selectedSegment.segment_index + 1} at ${splitTime.toFixed(2)}s`, next, overlays);
    setNotice(`Split segment at ${splitTime.toFixed(2)}s.`);
  };

  const handleMergeWithNext = () => {
    if (!selectedSegment) return;
    const idx = segments.findIndex((s) => s.id === selectedSegment.id);
    if (idx < 0 || idx >= segments.length - 1) {
      setNotice('Select a segment that has a following segment to merge.');
      return;
    }
    const nextSeg = segments[idx + 1];
    const merged: TranscriptSegmentResponse = {
      ...selectedSegment,
      end_sec: nextSeg.end_sec,
      text: `${selectedSegment.text.trim()} ${nextSeg.text.trim()}`,
      is_edited: true,
      words: [...selectedSegment.words, ...nextSeg.words].map((w, i) => ({
        ...w,
        word_index: i,
      })),
    };
    const next = [...segments.slice(0, idx), merged, ...segments.slice(idx + 2)].map((s, i) => ({
      ...s,
      segment_index: i,
    }));
    setSegments(next);
    setSelectedSegId(merged.id);
    recordLocalRevision(
      `Merged segments #${selectedSegment.segment_index + 1} + #${nextSeg.segment_index + 1}`,
      next,
      overlays,
    );
    setNotice('Merged segment with next segment.');
  };

  const handleCreateOverlay = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newOverlayText.trim()) return;
    const startSec = Number(currentTime.toFixed(2));
    const endSec = Number(Math.min(durationSec, startSec + 2.2).toFixed(2));
    if (endSec <= startSec) return;

    if (!isSampleMode && isAuthenticated && resultId) {
      try {
        const created = await apiClient.createOverlay({
          result_id: resultId,
          overlay_type: newOverlayType,
          text: newOverlayText.trim(),
          start_sec: startSec,
          end_sec: endSec,
          track_index: newOverlayTrack,
          is_enabled: true,
          style_json: { preset: `${newOverlayType}_default` },
        });
        setOverlays((prev) => [...prev, created]);
        setNewOverlayText('');
        const revs = await apiClient.listRevisionsForResult(resultId);
        setRevisions(revs);
        setNotice('Overlay created on backend.');
        return;
      } catch (err) {
        setNotice(err instanceof Error ? err.message : 'Failed to create overlay.');
        return;
      }
    }

    const created: TextOverlayResponse = {
      id: crypto.randomUUID(),
      result_id: resultId,
      project_id: activeJob.project_id,
      overlay_type: newOverlayType,
      text: newOverlayText.trim(),
      start_sec: startSec,
      end_sec: endSec,
      track_index: newOverlayTrack,
      is_enabled: true,
      style_json: { preset: `${newOverlayType}_default` },
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
    const nextOverlays = [...overlays, created];
    setOverlays(nextOverlays);
    setNewOverlayText('');
    recordLocalRevision(`Added ${newOverlayType} overlay`, segments, nextOverlays);
  };

  const handleToggleOverlay = async (overlay: TextOverlayResponse) => {
    if (!isSampleMode && isAuthenticated) {
      try {
        const updated = await apiClient.updateOverlay(overlay.id, { is_enabled: !overlay.is_enabled });
        setOverlays((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
        return;
      } catch {
        return;
      }
    }
    const next = overlays.map((o) => (o.id === overlay.id ? { ...o, is_enabled: !o.is_enabled } : o));
    setOverlays(next);
    recordLocalRevision(`${overlay.is_enabled ? 'Muted' : 'Enabled'} overlay`, segments, next);
  };

  const handleDeleteOverlay = async (overlayId: string) => {
    if (!isSampleMode && isAuthenticated) {
      try {
        await apiClient.deleteOverlay(overlayId);
        setOverlays((prev) => prev.filter((o) => o.id !== overlayId));
        return;
      } catch {
        return;
      }
    }
    const next = overlays.filter((o) => o.id !== overlayId);
    setOverlays(next);
    recordLocalRevision('Removed text overlay', segments, next);
  };

  const handleRestoreRevision = (rev: TimelineRevisionResponse) => {
    const snapSegs = rev.snapshot_json.segments ?? [];
    if (snapSegs.length > 0) {
      setSegments((prev) =>
        snapSegs.map((snap, i) => {
          const existing = prev.find((p) => p.id === snap.id);
          return {
            id: snap.id,
            result_id: resultId,
            speaker_id: existing?.speaker_id ?? null,
            segment_index: snap.segment_index ?? i,
            start_sec: snap.start_sec,
            end_sec: snap.end_sec,
            text: snap.text,
            original_text: existing?.original_text ?? snap.text,
            avg_logprob: existing?.avg_logprob ?? null,
            no_speech_prob: existing?.no_speech_prob ?? null,
            compression_ratio: existing?.compression_ratio ?? null,
            is_edited: snap.is_edited,
            words: existing?.words ?? [],
          };
        }),
      );
    }
    setNotice(`Restored revision #${rev.revision_number} (${rev.summary}).`);
  };

  const handleExportTimelineJson = async () => {
    if (!isSampleMode && isAuthenticated && resultId) {
      try {
        const rec = await apiClient.createExport({
          result_id: resultId,
          format: 'timeline_json',
          options_json: { include_overlay_modes: ['sentence', 'word', 'karaoke'] },
        });
        const blobUrl = await apiClient.fetchProtectedBlobUrl(apiClient.getExportDownloadUrl(rec.id));
        const a = document.createElement('a');
        a.href = blobUrl;
        a.download = `${mediaFile?.sanitized_filename ?? 'timeline'}.timeline.json`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(blobUrl);
        setNotice('Exported Editing Timeline JSON v1.0.0 from backend.');
        return;
      } catch (err) {
        setNotice(err instanceof Error ? err.message : 'Timeline export failed.');
        return;
      }
    }
    const built = buildLocalExportContent('timeline_json', {
      filename: mediaFile?.sanitized_filename ?? 'apple_silicon_hinglish_demo.mp4',
      mediaFileId: activeJob.media_file_id,
      sha256Hash: mediaFile?.sha256_hash ?? '',
      durationSec,
      fps: mediaFile?.fps ?? 30,
      audioOffsetSec: mediaFile?.audio_stream_offset_sec ?? 0.12,
      resultId,
      jobId: activeJob.id,
      detectedLanguage: activeJob.language_mode,
      timingGranularity: segments.some((s) => s.words.length > 0) ? 'word' : 'segment',
      segments,
      overlays,
    });
    downloadTextFile(`whisper_studio_${activeJob.id.slice(0, 8)}.timeline.json`, built.content, built.mime);
    setNotice('Downloaded Editing Timeline JSON (Schema 1.0.0).');
  };

  // Active overlays and active word at playhead for live stage preview
  const activeOverlays = overlays.filter(
    (o) => o.is_enabled && currentTime >= o.start_sec && currentTime <= o.end_sec,
  );
  const activeSeg = segments.find((s) => currentTime >= s.start_sec && currentTime <= s.end_sec);
  const activeWord = activeSeg?.words.find((w) => currentTime >= w.start_sec && currentTime <= w.end_sec);

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-100">Non-Destructive Timeline Editor</h1>
          <p className="text-sm text-slate-400">
            Waveform scrub, segment split/merge, real word markers, text overlays, and revision snapshots.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setShowRevisions((v) => !v)}
            className="studio-btn-secondary text-xs"
          >
            <History className="h-3.5 w-3.5 text-sky-400" />
            Revisions ({revisions.length})
          </button>
          <button
            type="button"
            onClick={() => void handleExportTimelineJson()}
            className="studio-btn-primary text-xs"
          >
            <Download className="h-3.5 w-3.5" />
            Export Timeline JSON
          </button>
        </div>
      </div>

      {notice && (
        <div className="flex items-center gap-2 rounded-xl border border-sky-500/30 bg-sky-500/10 px-4 py-2.5 text-xs text-sky-200">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-sky-400" />
          <span>{notice}</span>
        </div>
      )}

      {/* Top Split: Live Caption Preview Stage + Segment Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Preview Stage */}
        <div className="lg:col-span-2 studio-panel p-4 flex flex-col justify-between space-y-3">
          <div className="relative h-56 w-full overflow-hidden rounded-xl border border-[#232A3B] bg-gradient-to-br from-[#0B0F19] via-[#101626] to-[#090B10] flex items-center justify-center">
            {mediaUrl && (
              <video
                ref={mediaRef}
                src={mediaUrl}
                controls={false}
                onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
                onEnded={() => setIsPlaying(false)}
                className={
                  mediaFile?.media_kind === 'video'
                    ? 'h-full w-full object-contain'
                    : 'hidden'
                }
              />
            )}
            <div className="absolute top-3 left-3 flex items-center gap-2 rounded-md bg-black/60 px-2.5 py-1 text-[11px] font-mono text-slate-300 border border-white/10">
              <span>{mediaFile?.sanitized_filename ?? 'Preview Canvas'}</span>
              <span className="text-sky-400">{mediaFile?.fps ? `${mediaFile.fps} fps` : 'Audio'}</span>
            </div>
            <div className="absolute top-3 right-3 rounded-md bg-black/60 px-2.5 py-1 text-xs font-mono text-amber-300 border border-white/10">
              {formatDuration(currentTime)} / {formatDuration(durationSec)}
            </div>

            {/* Custom top overlays */}
            {activeOverlays
              .filter((o) => o.overlay_type === 'custom')
              .map((o) => (
                <div
                  key={o.id}
                  className="absolute top-12 left-4 rounded-md bg-sky-500/20 border border-sky-400/40 px-2.5 py-1 text-xs font-medium text-sky-200"
                >
                  {o.text}
                </div>
              ))}

            {/* Bottom Center Caption / Karaoke Stage */}
            <div className="absolute bottom-5 inset-x-6 flex flex-col items-center gap-2 text-center">
              {activeOverlays
                .filter((o) => o.overlay_type !== 'custom')
                .map((ov) => (
                  <div
                    key={ov.id}
                    className="max-w-xl rounded-lg bg-slate-950/85 border border-white/15 px-4 py-2 text-base font-semibold text-slate-100 shadow-lg"
                  >
                    {ov.overlay_type === 'karaoke' && activeSeg && activeSeg.words.length > 0 ? (
                      <span className="flex flex-wrap justify-center gap-1.5">
                        {activeSeg.words.map((w) => (
                          <span
                            key={w.id}
                            className={
                              activeWord?.id === w.id
                                ? 'text-sky-400 scale-105 transition-transform'
                                : 'text-slate-300'
                            }
                          >
                            {w.word}
                          </span>
                        ))}
                      </span>
                    ) : (
                      ov.text
                    )}
                  </div>
                ))}
              {activeOverlays.filter((o) => o.overlay_type !== 'custom').length === 0 && activeSeg && (
                <div className="max-w-xl rounded-lg bg-slate-950/75 border border-white/10 px-4 py-1.5 text-sm text-slate-300">
                  {activeSeg.text}
                </div>
              )}
            </div>
          </div>

          {/* Transport + Zoom Controls */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={togglePlayback}
                className="studio-btn-primary py-1.5 px-3 text-xs"
              >
                {isPlaying ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                {isPlaying ? 'Pause' : 'Play'}
              </button>
              <button
                type="button"
                onClick={() => seekTo(0)}
                className="studio-btn-secondary py-1.5 px-2.5 text-xs"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                00:00
              </button>
            </div>

            <div className="flex items-center gap-2 text-xs text-slate-400">
              <span>Zoom:</span>
              <button
                type="button"
                onClick={() => setZoom((z) => Math.max(1, z - 0.5))}
                className="rounded border border-[#232A3B] bg-[#171C2B] p-1 hover:text-slate-100"
              >
                <ZoomOut className="h-3.5 w-3.5" />
              </button>
              <span className="font-mono text-slate-200 w-10 text-center">{zoom.toFixed(1)}×</span>
              <button
                type="button"
                onClick={() => setZoom((z) => Math.min(4, z + 0.5))}
                className="rounded border border-[#232A3B] bg-[#171C2B] p-1 hover:text-slate-100"
              >
                <ZoomIn className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>

        {/* Segment Inspector */}
        <div className="studio-panel p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">
              Segment Inspector {selectedSegment ? `#${selectedSegment.segment_index + 1}` : ''}
            </h2>
            {selectedSegment?.is_edited && (
              <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-[10px] font-mono text-indigo-300">
                Modified
              </span>
            )}
          </div>

          {selectedSegment ? (
            <>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Start (s)</label>
                  <input
                    type="number"
                    step={0.01}
                    min={0}
                    value={editStart}
                    onChange={(e) => setEditStart(Number(e.target.value))}
                    className="studio-input w-full font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">End (s)</label>
                  <input
                    type="number"
                    step={0.01}
                    min={0.01}
                    value={editEnd}
                    onChange={(e) => setEditEnd(Number(e.target.value))}
                    className="studio-input w-full font-mono text-xs"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Transcript Text</label>
                <textarea
                  rows={3}
                  value={editText}
                  onChange={(e) => setEditText(e.target.value)}
                  className="studio-input w-full text-xs"
                />
              </div>

              <div className="flex flex-wrap gap-2 pt-1">
                <button type="button" onClick={() => void handleSaveSegment()} className="studio-btn-primary text-xs py-1.5">
                  <Save className="h-3.5 w-3.5" />
                  Save Edit
                </button>
                <button type="button" onClick={handleSplitSegment} className="studio-btn-secondary text-xs py-1.5">
                  <Scissors className="h-3.5 w-3.5 text-amber-300" />
                  Split
                </button>
                <button type="button" onClick={handleMergeWithNext} className="studio-btn-secondary text-xs py-1.5">
                  <GitMerge className="h-3.5 w-3.5 text-emerald-300" />
                  Merge Next
                </button>
              </div>
            </>
          ) : (
            <div className="text-xs text-slate-500 py-8 text-center">Select a segment block below to edit.</div>
          )}
        </div>
      </div>

      {/* Multi-Track NLE Timeline */}
      <div className="studio-panel p-5 space-y-4 overflow-x-auto">
        <div style={{ minWidth: `${Math.round(100 * zoom)}%` }} className="space-y-4">
          {/* Track 1: Waveform */}
          <div>
            <div className="mb-1.5 flex items-center justify-between text-[11px] font-medium text-slate-400">
              <span>TRACK A1 • AUDIO WAVEFORM</span>
              <span className="font-mono">{formatDuration(durationSec)}</span>
            </div>
            <WaveformCanvas
              mediaUrl={mediaUrl}
              durationSec={durationSec}
              currentTime={currentTime}
              zoom={zoom}
              segments={segments}
              onSeek={(t) => seekTo(t)}
            />
          </div>

          {/* Track 2: Segment Blocks */}
          <div>
            <div className="mb-1.5 text-[11px] font-medium text-slate-400">
              TRACK T1 • TRANSCRIPT SEGMENTS ({segments.length})
            </div>
            <div className="relative h-12 rounded-lg border border-[#232A3B] bg-[#090B10] overflow-hidden">
              {segments.map((seg) => {
                const leftPct = (seg.start_sec / durationSec) * 100;
                const widthPct = Math.max(1.5, ((seg.end_sec - seg.start_sec) / durationSec) * 100);
                const selected = seg.id === selectedSegId;
                return (
                  <button
                    key={seg.id}
                    type="button"
                    onClick={() => {
                      setSelectedSegId(seg.id);
                      seekTo(seg.start_sec);
                    }}
                    style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                    className={`absolute top-1.5 bottom-1.5 rounded-md border px-2 text-left text-[11px] truncate transition-colors ${
                      selected
                        ? 'border-sky-400 bg-sky-500/25 text-sky-100 z-10'
                        : 'border-[#2E3852] bg-[#171C2B] text-slate-300 hover:border-sky-400/50'
                    }`}
                    title={`${seg.text} (${seg.start_sec.toFixed(2)}s - ${seg.end_sec.toFixed(2)}s)`}
                  >
                    {seg.text}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Track 3: Real Word Markers */}
          <div>
            <div className="mb-1.5 text-[11px] font-medium text-slate-400">
              TRACK W1 • WORD TIMESTAMPS (NON-FABRICATED)
            </div>
            <div className="relative h-9 rounded-lg border border-[#232A3B] bg-[#090B10] overflow-hidden">
              {segments.every((s) => s.words.length === 0) ? (
                <div className="flex h-full items-center justify-center text-[11px] text-slate-500">
                  Segment-level timing only (word timestamps unavailable for this job)
                </div>
              ) : (
                segments.flatMap((seg) =>
                  seg.words.map((w) => {
                    const leftPct = (w.start_sec / durationSec) * 100;
                    const widthPct = Math.max(0.6, ((w.end_sec - w.start_sec) / durationSec) * 100);
                    const active = currentTime >= w.start_sec && currentTime <= w.end_sec;
                    return (
                      <button
                        key={w.id}
                        type="button"
                        onClick={() => seekTo(w.start_sec)}
                        style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                        className={`absolute top-1 bottom-1 rounded border text-[9px] font-mono truncate px-1 ${
                          active
                            ? 'border-amber-400 bg-amber-400 text-slate-950 font-bold z-10'
                            : 'border-[#2A3348] bg-[#131826] text-slate-400 hover:text-slate-100'
                        }`}
                        title={`${w.word} (${w.start_sec.toFixed(2)}s - ${w.end_sec.toFixed(2)}s)`}
                      >
                        {w.word}
                      </button>
                    );
                  }),
                )
              )}
            </div>
          </div>

          {/* Track 4: Text Overlays */}
          <div>
            <div className="mb-1.5 text-[11px] font-medium text-slate-400">
              TRACK V1 • TEXT & KARAOKE OVERLAYS ({overlays.length})
            </div>
            <div className="relative h-11 rounded-lg border border-[#232A3B] bg-[#090B10] overflow-hidden">
              {overlays.map((ov) => {
                const leftPct = (ov.start_sec / durationSec) * 100;
                const widthPct = Math.max(2, ((ov.end_sec - ov.start_sec) / durationSec) * 100);
                return (
                  <div
                    key={ov.id}
                    style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                    className={`absolute top-1.5 bottom-1.5 rounded-md border px-2 flex items-center text-[11px] truncate ${
                      ov.is_enabled
                        ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200'
                        : 'border-slate-700 bg-slate-900/60 text-slate-500 line-through'
                    }`}
                  >
                    <span className="uppercase font-mono text-[9px] mr-1.5 opacity-75">[{ov.overlay_type}]</span>
                    <span className="truncate">{ov.text}</span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* Bottom Grid: Overlay Track Manager + Revision History */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* Overlay Manager */}
        <div className="studio-panel p-5 space-y-4">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-semibold text-slate-100">Overlay Track Manager</h2>
          </div>

          <form onSubmit={handleCreateOverlay} className="flex flex-wrap gap-2">
            <select
              value={newOverlayType}
              onChange={(e) => setNewOverlayType(e.target.value as OverlayType)}
              className="studio-input text-xs"
            >
              <option value="sentence">Sentence</option>
              <option value="karaoke">Karaoke</option>
              <option value="word">Word</option>
              <option value="custom">Custom</option>
            </select>
            <input
              type="number"
              min={0}
              max={8}
              value={newOverlayTrack}
              onChange={(e) => setNewOverlayTrack(Number(e.target.value))}
              className="studio-input w-16 text-xs font-mono"
              title="Track Index"
            />
            <input
              type="text"
              value={newOverlayText}
              onChange={(e) => setNewOverlayText(e.target.value)}
              placeholder={`Overlay text at ${currentTime.toFixed(2)}s...`}
              className="studio-input flex-1 min-w-[160px] text-xs"
            />
            <button type="submit" className="studio-btn-primary text-xs py-1.5">
              <Plus className="h-3.5 w-3.5" />
              Add
            </button>
          </form>

          <div className="space-y-2 max-h-56 overflow-y-auto">
            {overlays.map((ov) => (
              <div
                key={ov.id}
                className="flex items-center justify-between gap-3 rounded-lg border border-[#232A3B] bg-[#0D1018] px-3 py-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-[#171C2B] px-1.5 py-0.5 font-mono text-[10px] uppercase text-emerald-300">
                      {ov.overlay_type} • T{ov.track_index}
                    </span>
                    <span className="font-mono text-[11px] text-slate-500">
                      {ov.start_sec.toFixed(2)}s → {ov.end_sec.toFixed(2)}s
                    </span>
                  </div>
                  <div className="mt-1 truncate text-slate-200">{ov.text}</div>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={() => void handleToggleOverlay(ov)}
                    className="rounded p-1.5 text-slate-400 hover:bg-[#171C2B] hover:text-slate-100"
                    title={ov.is_enabled ? 'Disable overlay' : 'Enable overlay'}
                  >
                    {ov.is_enabled ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeleteOverlay(ov.id)}
                    className="rounded p-1.5 text-red-400 hover:bg-red-500/15"
                    title="Delete overlay"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Non-Destructive Revision History */}
        {showRevisions && (
          <div className="studio-panel p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <History className="h-4 w-4 text-sky-400" />
                <h2 className="text-sm font-semibold text-slate-100">Non-Destructive Revision History</h2>
              </div>
              <span className="text-[11px] text-slate-500">Originals remain immutable</span>
            </div>

            <div className="space-y-2 max-h-64 overflow-y-auto">
              {revisions.map((rev) => (
                <div
                  key={rev.id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-[#232A3B] bg-[#0D1018] px-3 py-2.5 text-xs"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-semibold text-sky-300">
                        Rev #{rev.revision_number}
                      </span>
                      <span className="text-[11px] text-slate-500">{formatTimestamp(rev.created_at)}</span>
                    </div>
                    <div className="mt-0.5 text-slate-200 truncate">{rev.summary}</div>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleRestoreRevision(rev)}
                    className="studio-btn-secondary py-1 px-2.5 text-xs shrink-0"
                  >
                    <RotateCcw className="h-3 w-3" />
                    Restore
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
