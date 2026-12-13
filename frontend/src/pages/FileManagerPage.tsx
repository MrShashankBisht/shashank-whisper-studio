import React, { useMemo, useRef, useState } from 'react';
import {
  Check,
  Copy,
  Download,
  FileAudio2,
  FileVideo2,
  Play,
  Search,
  ShieldCheck,
  Trash2,
  UploadCloud,
  Wand2,
} from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { useStudioData } from '../hooks/useStudioData';
import { apiClient } from '../services/api';
import type { FileIntegrityRecordResponse, MediaFileResponse } from '../types/api';
import { formatBytes, formatDuration, formatTimestamp, truncateMiddle } from '../utils/format';

export const FileManagerPage: React.FC = () => {
  const {
    files,
    projects,
    activeProjectId,
    isSampleMode,
    isAuthenticated,
    refreshAll,
    openCreateJobForFile,
    setAuthModalOpen,
  } = useStudioData();

  const [search, setSearch] = useState('');
  const [kindFilter, setKindFilter] = useState<'all' | 'audio' | 'video'>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [page, setPage] = useState(1);
  const pageSize = 8;

  const [uploading, setUploading] = useState(false);
  const [uploadBanner, setUploadBanner] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [extractingId, setExtractingId] = useState<string | null>(null);
  const [integrityResults, setIntegrityResults] = useState<Record<string, FileIntegrityRecordResponse>>({});
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const filtered = useMemo(() => {
    return files.filter((f) => {
      if (activeProjectId && f.project_id !== activeProjectId) return false;
      if (kindFilter !== 'all' && f.media_kind !== kindFilter) return false;
      if (statusFilter !== 'all' && f.status !== statusFilter) return false;
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        const hit =
          f.id.toLowerCase().includes(q) ||
          f.original_filename.toLowerCase().includes(q) ||
          f.sanitized_filename.toLowerCase().includes(q) ||
          f.sha256_hash.toLowerCase().includes(q);
        if (!hit) return false;
      }
      return true;
    });
  }, [files, activeProjectId, kindFilter, statusFilter, search]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pageItems = filtered.slice((safePage - 1) * pageSize, safePage * pageSize);

  const handleCopy = async (id: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(null), 1500);
    } catch {
      // ignore clipboard denial
    }
  };

  const handleUpload = async (selectedFile: File) => {
    setActionError(null);
    setUploadBanner(null);
    if (isSampleMode || !isAuthenticated) {
      setAuthModalOpen(true);
      setActionError('Connect and authenticate with the FastAPI backend to upload files.');
      return;
    }
    setUploading(true);
    try {
      const res = await apiClient.uploadFile(selectedFile, activeProjectId || projects[0]?.id);
      setUploadBanner(
        res.is_duplicate
          ? `Uploaded ${res.media_file.sanitized_filename} (SHA-256 matched existing file ${truncateMiddle(res.duplicate_of_id ?? '')}).`
          : `Registered ${res.media_file.sanitized_filename} (${truncateMiddle(res.media_file.sha256_hash)}).`,
      );
      await refreshAll();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      setUploading(false);
    }
  };

  const handleVerifyIntegrity = async (file: MediaFileResponse) => {
    setActionError(null);
    if (isSampleMode || !isAuthenticated) {
      setIntegrityResults((prev) => ({
        ...prev,
        [file.id]: {
          id: `sample-check-${file.id}`,
          media_file_id: file.id,
          checked_by_id: null,
          sha256_expected: file.sha256_hash,
          sha256_actual: file.sha256_hash,
          size_expected: file.size_bytes,
          size_actual: file.size_bytes,
          verification_status: 'matched',
          details: 'Sample baseline digest verified.',
          checked_at: new Date().toISOString(),
        },
      }));
      return;
    }

    setVerifyingId(file.id);
    try {
      const record = await apiClient.verifyFileIntegrity(file.id);
      setIntegrityResults((prev) => ({ ...prev, [file.id]: record }));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Integrity verification failed.');
    } finally {
      setVerifyingId(null);
    }
  };

  const handleExtractAudio = async (file: MediaFileResponse) => {
    setActionError(null);
    if (isSampleMode || !isAuthenticated) {
      setAuthModalOpen(true);
      setActionError('Connect to the backend API to run FFmpeg 16 kHz mono WAV extraction.');
      return;
    }
    setExtractingId(file.id);
    try {
      await apiClient.extractFileAudio(file.id);
      await refreshAll();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Audio extraction failed.');
    } finally {
      setExtractingId(null);
    }
  };

  const handleDownload = async (file: MediaFileResponse) => {
    setActionError(null);
    if (isSampleMode || !isAuthenticated) {
      setActionError('Original binary download requires an active backend connection.');
      return;
    }
    try {
      const blobUrl = await apiClient.fetchProtectedBlobUrl(apiClient.getFileDownloadUrl(file.id));
      const a = document.createElement('a');
      a.href = blobUrl;
      a.download = file.sanitized_filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(blobUrl);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Download failed.');
    }
  };

  const handleDelete = async (file: MediaFileResponse) => {
    setActionError(null);
    if (isSampleMode || !isAuthenticated) {
      setAuthModalOpen(true);
      return;
    }
    try {
      await apiClient.deleteFile(file.id);
      await refreshAll();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Delete failed.');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-100">File Manager & SHA-256 Registry</h1>
          <p className="text-sm text-slate-400">
            Immutable media uploads with streaming SHA-256 digests, UUID identity, and FFprobe metadata.
          </p>
        </div>

        <div>
          <input
            ref={fileInputRef}
            type="file"
            accept=".mp3,.wav,.m4a,.flac,.ogg,.aac,.mp4,.mov,.mkv,.webm"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleUpload(f);
              e.target.value = '';
            }}
          />
          <button
            type="button"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            className="studio-btn-primary text-xs"
          >
            <UploadCloud className="h-4 w-4" />
            {uploading ? 'Streaming Upload & Hashing...' : 'Upload Media File'}
          </button>
        </div>
      </div>

      {uploadBanner && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-300">
          {uploadBanner}
        </div>
      )}
      {actionError && (
        <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-xs text-red-300">
          {actionError}
        </div>
      )}

      {/* Search & Filter Toolbar */}
      <div className="studio-panel p-4 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[240px]">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search by filename, UUID, or SHA-256..."
            className="studio-input w-full pl-9"
          />
        </div>
        <select
          value={kindFilter}
          onChange={(e) => {
            setKindFilter(e.target.value as 'all' | 'audio' | 'video');
            setPage(1);
          }}
          className="studio-input text-xs"
        >
          <option value="all">All Kinds</option>
          <option value="audio">Audio Only</option>
          <option value="video">Video</option>
        </select>
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="studio-input text-xs"
        >
          <option value="all">All Statuses</option>
          <option value="verified">Verified</option>
          <option value="uploaded">Uploaded</option>
          <option value="validated">Validated</option>
        </select>
      </div>

      {/* Files Table */}
      <div className="studio-panel overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#0D1018] text-slate-400 uppercase tracking-wider text-[10px]">
              <tr>
                <th className="px-4 py-3">File & UUID</th>
                <th className="px-4 py-3">SHA-256 Digest</th>
                <th className="px-4 py-3">Size</th>
                <th className="px-4 py-3">Duration / Stream</th>
                <th className="px-4 py-3">Status / Integrity</th>
                <th className="px-4 py-3">Registered</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1E2536]">
              {pageItems.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-5 py-10 text-center text-slate-500">
                    No media files match the current filter.
                  </td>
                </tr>
              ) : (
                pageItems.map((file) => {
                  const check = integrityResults[file.id];
                  return (
                    <tr key={file.id} className="hover:bg-[#151A28]/70 transition-colors">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#171C2B] text-sky-400">
                            {file.media_kind === 'video' ? (
                              <FileVideo2 className="h-4 w-4" />
                            ) : (
                              <FileAudio2 className="h-4 w-4" />
                            )}
                          </div>
                          <div>
                            <div className="font-medium text-slate-100">{file.sanitized_filename}</div>
                            <button
                              type="button"
                              onClick={() => void handleCopy(`uuid-${file.id}`, file.id)}
                              className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-500 hover:text-slate-300"
                              title={file.id}
                            >
                              {truncateMiddle(file.id, 8, 4)}
                              {copiedId === `uuid-${file.id}` ? (
                                <Check className="h-3 w-3 text-emerald-400" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <button
                          type="button"
                          onClick={() => void handleCopy(`sha-${file.id}`, file.sha256_hash)}
                          className="inline-flex items-center gap-1.5 rounded bg-[#0D1018] border border-[#232A3B] px-2 py-1 font-mono text-[11px] text-slate-300 hover:border-sky-500/40"
                          title={file.sha256_hash}
                        >
                          {truncateMiddle(file.sha256_hash, 10, 8)}
                          {copiedId === `sha-${file.id}` ? (
                            <Check className="h-3 w-3 text-emerald-400" />
                          ) : (
                            <Copy className="h-3 w-3 text-slate-500" />
                          )}
                        </button>
                      </td>
                      <td className="px-4 py-3 font-mono text-slate-300">{formatBytes(file.size_bytes)}</td>
                      <td className="px-4 py-3">
                        <div className="font-mono text-slate-200">{formatDuration(file.duration_sec)}</div>
                        <div className="text-[11px] text-slate-500">
                          {file.sample_rate ? `${file.sample_rate} Hz` : '—'}
                          {file.fps ? ` • ${file.fps} fps` : ''}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-col gap-1 items-start">
                          <StatusBadge status={file.status} />
                          {check && (
                            <span className="text-[10px] font-mono text-emerald-300">
                              Integrity: {check.verification_status}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-slate-400">{formatTimestamp(file.created_at)}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            disabled={verifyingId === file.id}
                            onClick={() => void handleVerifyIntegrity(file)}
                            className="rounded-lg border border-[#232A3B] bg-[#171C2B] p-1.5 text-emerald-300 hover:bg-emerald-500/15"
                            title="Verify SHA-256 integrity on disk"
                          >
                            <ShieldCheck className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={extractingId === file.id}
                            onClick={() => void handleExtractAudio(file)}
                            className="rounded-lg border border-[#232A3B] bg-[#171C2B] p-1.5 text-indigo-300 hover:bg-indigo-500/15"
                            title="Extract 16 kHz mono WAV"
                          >
                            <Wand2 className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => openCreateJobForFile(file.id)}
                            className="rounded-lg border border-[#232A3B] bg-[#171C2B] p-1.5 text-sky-300 hover:bg-sky-500/15"
                            title="Create transcription job"
                          >
                            <Play className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDownload(file)}
                            className="rounded-lg border border-[#232A3B] bg-[#171C2B] p-1.5 text-slate-300 hover:bg-[#1D2436]"
                            title="Download original media"
                          >
                            <Download className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDelete(file)}
                            className="rounded-lg border border-[#232A3B] bg-[#171C2B] p-1.5 text-red-400 hover:bg-red-500/15"
                            title="Soft-delete media record"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="flex items-center justify-between border-t border-[#232A3B] px-5 py-3 text-xs text-slate-400">
          <span>
            Showing {pageItems.length} of {filtered.length} files (Page {safePage} / {totalPages})
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="studio-btn-secondary py-1 px-2.5 text-xs"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={safePage >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="studio-btn-secondary py-1 px-2.5 text-xs"
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
