import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  AudioWaveform,
  Plus,
  RotateCcw,
  Scissors,
  Search,
  StopCircle,
  X,
} from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { useStudioData } from '../hooks/useStudioData';
import { apiClient } from '../services/api';
import type { LanguageMode } from '../types/api';
import { formatShortDuration, formatTimestamp, truncateMiddle } from '../utils/format';

const ALLOWED_MODELS = [
  'mlx-community/whisper-large-v3-turbo',
  'mlx-community/whisper-large-v3',
  'mlx-community/whisper-medium',
  'mlx-community/whisper-small',
];

export const RequestsPage: React.FC = () => {
  const {
    files,
    jobs,
    activeProjectId,
    isSampleMode,
    isAuthenticated,
    settings,
    refreshAll,
    openJobDetail,
    openTimelineEditor,
    pendingJobFileId,
    clearPendingJobFileId,
    setAuthModalOpen,
  } = useStudioData();

  const [statusFilter, setStatusFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [selectedFileId, setSelectedFileId] = useState(files[0]?.id ?? '');
  const [modelId, setModelId] = useState(settings.defaultModel);
  const [languageMode, setLanguageMode] = useState<LanguageMode>(settings.defaultLanguage);
  const [initialPrompt, setInitialPrompt] = useState('');
  const [wordTimestamps, setWordTimestamps] = useState(settings.wordTimestampsEnabled);
  const [vadEnabled, setVadEnabled] = useState(settings.vadEnabled);
  const [condPrev, setCondPrev] = useState(settings.conditionOnPreviousText);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [liveProgress, setLiveProgress] = useState<Record<string, { stage: string; pct: number; status: string }>>({});

  useEffect(() => {
    if (!pendingJobFileId) return;
    setSelectedFileId(pendingJobFileId);
    setModalOpen(true);
    clearPendingJobFileId();
  }, [pendingJobFileId, clearPendingJobFileId]);

  // Subscribe to SSE updates for any active non-terminal jobs when connected
  useEffect(() => {
    if (isSampleMode || !isAuthenticated) return;
    const active = jobs.filter((j) =>
      ['uploaded', 'validated', 'queued', 'processing', 'aligning'].includes(j.status),
    );
    const unsubs = active.map((job) =>
      apiClient.subscribeJobEvents(job.id, (evt) => {
        setLiveProgress((prev) => ({
          ...prev,
          [job.id]: { stage: evt.stage, pct: evt.progress_pct, status: evt.status },
        }));
        if (['completed', 'failed', 'cancelled'].includes(evt.status)) {
          void refreshAll();
        }
      }),
    );
    return () => {
      for (const unsub of unsubs) unsub();
    };
  }, [jobs, isSampleMode, isAuthenticated, refreshAll]);

  const fileMap = useMemo(() => new Map(files.map((f) => [f.id, f])), [files]);

  const filtered = useMemo(() => {
    return jobs.filter((j) => {
      if (activeProjectId && j.project_id !== activeProjectId) return false;
      if (statusFilter !== 'all' && j.status !== statusFilter) return false;
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        const file = fileMap.get(j.media_file_id);
        const match =
          j.id.toLowerCase().includes(q) ||
          j.model_id.toLowerCase().includes(q) ||
          j.language_mode.toLowerCase().includes(q) ||
          (file?.sanitized_filename.toLowerCase().includes(q) ?? false);
        if (!match) return false;
      }
      return true;
    });
  }, [jobs, activeProjectId, statusFilter, search, fileMap]);

  const handleSubmitJob = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (isSampleMode || !isAuthenticated) {
      setAuthModalOpen(true);
      setErrorMsg('Connect to the FastAPI backend to submit new transcription jobs.');
      return;
    }
    if (!selectedFileId) {
      setErrorMsg('Select a registered media file first.');
      return;
    }
    setSubmitting(true);
    try {
      await apiClient.createTranscription({
        media_file_id: selectedFileId,
        model_id: modelId,
        language_mode: languageMode,
        initial_prompt: initialPrompt.trim() || undefined,
        word_timestamps_enabled: wordTimestamps,
        vad_enabled: vadEnabled,
        condition_on_previous_text: condPrev,
      });
      setModalOpen(false);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to enqueue job.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = async (jobId: string) => {
    setErrorMsg(null);
    if (isSampleMode || !isAuthenticated) return;
    try {
      await apiClient.cancelTranscription(jobId);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not cancel job.');
    }
  };

  const handleRetry = async (jobId: string) => {
    setErrorMsg(null);
    if (isSampleMode || !isAuthenticated) return;
    try {
      await apiClient.retryTranscription(jobId);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not retry job.');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-100">Transcription Requests</h1>
          <p className="text-sm text-slate-400">
            Durable PostgreSQL job queue (`uploaded → queued → processing → aligning → completed`) on single MLX worker.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setSelectedFileId(files[0]?.id ?? '');
            setModalOpen(true);
          }}
          className="studio-btn-primary text-xs"
        >
          <Plus className="h-4 w-4" />
          New Transcription Job
        </button>
      </div>

      {errorMsg && (
        <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-xs text-red-300">
          {errorMsg}
        </div>
      )}

      {/* Toolbar */}
      <div className="studio-panel p-4 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[240px]">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by Job ID, filename, model, or language..."
            className="studio-input w-full pl-9"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="studio-input text-xs"
        >
          <option value="all">All Statuses</option>
          <option value="queued">Queued</option>
          <option value="processing">Processing</option>
          <option value="aligning">Aligning</option>
          <option value="completed">Completed</option>
          <option value="failed">Failed</option>
          <option value="cancelled">Cancelled</option>
        </select>
      </div>

      {/* Jobs Table */}
      <div className="studio-panel overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#0D1018] text-slate-400 uppercase tracking-wider text-[10px]">
              <tr>
                <th className="px-4 py-3">Job ID</th>
                <th className="px-4 py-3">Media File</th>
                <th className="px-4 py-3">Model & Lang</th>
                <th className="px-4 py-3">Queue Wait</th>
                <th className="px-4 py-3">Processing / RTF</th>
                <th className="px-4 py-3">Status & Progress</th>
                <th className="px-4 py-3">Errors</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1E2536]">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-5 py-10 text-center text-slate-500">
                    No transcription jobs found.
                  </td>
                </tr>
              ) : (
                filtered.map((job) => {
                  const file = fileMap.get(job.media_file_id);
                  const live = liveProgress[job.id];
                  const effectiveStatus = live?.status ?? job.status;
                  const effectivePct = live?.pct ?? job.progress_pct;
                  const effectiveStage = live?.stage ?? job.stage;
                  const canCancel = ['uploaded', 'validated', 'queued', 'processing', 'aligning'].includes(
                    effectiveStatus,
                  );
                  return (
                    <tr key={job.id} className="hover:bg-[#151A28]/70 transition-colors">
                      <td className="px-4 py-3">
                        <div className="font-mono text-slate-200" title={job.id}>
                          {truncateMiddle(job.id, 8, 4)}
                        </div>
                        <div className="text-[11px] text-slate-500">{formatTimestamp(job.created_at)}</div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-medium text-slate-100">
                          {file?.sanitized_filename ?? truncateMiddle(job.media_file_id)}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {job.worker_name ?? 'Waiting for worker'}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-mono text-slate-300">{job.model_id.split('/').pop()}</div>
                        <div className="text-[11px] uppercase text-sky-400">{job.language_mode}</div>
                      </td>
                      <td className="px-4 py-3 font-mono text-slate-300">
                        {formatShortDuration(job.queue_wait_sec)}
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-mono text-slate-200">
                          {formatShortDuration(job.processing_duration_sec)}
                        </div>
                        <div className="font-mono text-[11px] text-emerald-400">
                          {job.rtf ? `${job.rtf.toFixed(2)}× RTF` : '—'}
                        </div>
                      </td>
                      <td className="px-4 py-3 min-w-[160px]">
                        <div className="flex items-center gap-2">
                          <StatusBadge status={effectiveStatus} />
                          <span className="font-mono text-[11px] text-slate-400">
                            {Math.round(effectivePct)}%
                          </span>
                        </div>
                        <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#1E2536]">
                          <div
                            className={`h-full transition-all ${
                              effectiveStatus === 'failed'
                                ? 'bg-red-500'
                                : effectiveStatus === 'completed'
                                  ? 'bg-emerald-500'
                                  : 'bg-sky-400'
                            }`}
                            style={{ width: `${Math.min(100, Math.max(0, effectivePct))}%` }}
                          />
                        </div>
                        <div className="mt-0.5 text-[10px] text-slate-500">Stage: {effectiveStage}</div>
                      </td>
                      <td className="px-4 py-3 max-w-[200px]">
                        {job.error_message ? (
                          <div className="flex items-start gap-1 text-red-300 text-[11px]">
                            <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                            <span className="line-clamp-2">{job.error_message}</span>
                          </div>
                        ) : (
                          <span className="text-slate-600">None</span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => openJobDetail(job.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-[#232A3B] bg-[#171C2B] px-2.5 py-1.5 text-xs font-medium text-sky-300 hover:bg-sky-500/15"
                          >
                            <AudioWaveform className="h-3.5 w-3.5" />
                            Transcript
                          </button>
                          <button
                            type="button"
                            onClick={() => openTimelineEditor(job.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-[#232A3B] bg-[#171C2B] px-2.5 py-1.5 text-xs font-medium text-indigo-300 hover:bg-indigo-500/15"
                          >
                            <Scissors className="h-3.5 w-3.5" />
                            Timeline
                          </button>
                          {canCancel && (
                            <button
                              type="button"
                              onClick={() => void handleCancel(job.id)}
                              className="rounded-lg border border-red-500/30 bg-red-500/10 p-1.5 text-red-300 hover:bg-red-500/20"
                              title="Cancel job"
                            >
                              <StopCircle className="h-3.5 w-3.5" />
                            </button>
                          )}
                          {(effectiveStatus === 'failed' || effectiveStatus === 'cancelled') && (
                            <button
                              type="button"
                              onClick={() => void handleRetry(job.id)}
                              className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-1.5 text-amber-300 hover:bg-amber-500/20"
                              title="Retry job"
                            >
                              <RotateCcw className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Create Transcription Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="studio-panel-elevated w-full max-w-lg p-6 shadow-panel">
            <div className="flex items-center justify-between border-b border-[#232A3B] pb-4">
              <h2 className="text-base font-semibold text-slate-100">Queue MLX Transcription Job</h2>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-[#232A3B]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleSubmitJob} className="mt-4 space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Registered Media File</label>
                <select
                  value={selectedFileId}
                  onChange={(e) => setSelectedFileId(e.target.value)}
                  className="studio-input w-full"
                >
                  {files.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.sanitized_filename} ({f.media_kind})
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">MLX Model</label>
                  <select
                    value={modelId}
                    onChange={(e) => setModelId(e.target.value)}
                    className="studio-input w-full font-mono text-xs"
                  >
                    {ALLOWED_MODELS.map((m) => (
                      <option key={m} value={m}>
                        {m.split('/').pop()}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Language Mode</label>
                  <select
                    value={languageMode}
                    onChange={(e) => setLanguageMode(e.target.value as LanguageMode)}
                    className="studio-input w-full"
                  >
                    <option value="auto">Auto-Detect</option>
                    <option value="en">English (en)</option>
                    <option value="hi">Hindi (hi)</option>
                    <option value="hinglish">Hinglish (Mixed HI/EN)</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Initial Prompt (Optional Domain/Hinglish Hint)
                </label>
                <textarea
                  rows={2}
                  value={initialPrompt}
                  onChange={(e) => setInitialPrompt(e.target.value)}
                  placeholder="Optional terminology or script guidance..."
                  className="studio-input w-full"
                />
              </div>

              <div className="grid grid-cols-3 gap-2 pt-1 text-xs">
                <label className="flex items-center gap-2 rounded-lg border border-[#232A3B] bg-[#0D1018] p-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={wordTimestamps}
                    onChange={(e) => setWordTimestamps(e.target.checked)}
                    className="accent-sky-400"
                  />
                  <span>Word Timings</span>
                </label>
                <label className="flex items-center gap-2 rounded-lg border border-[#232A3B] bg-[#0D1018] p-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={vadEnabled}
                    onChange={(e) => setVadEnabled(e.target.checked)}
                    className="accent-sky-400"
                  />
                  <span>VAD Trim</span>
                </label>
                <label className="flex items-center gap-2 rounded-lg border border-[#232A3B] bg-[#0D1018] p-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={condPrev}
                    onChange={(e) => setCondPrev(e.target.checked)}
                    className="accent-sky-400"
                  />
                  <span>Cond. Prev</span>
                </label>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setModalOpen(false)} className="studio-btn-secondary">
                  Cancel
                </button>
                <button type="submit" disabled={submitting} className="studio-btn-primary">
                  {submitting ? 'Submitting...' : 'Queue Transcription'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
