import React from 'react';
import {
  Activity,
  Clock,
  Cpu,
  FileAudio2,
  Gauge,
  HardDrive,
  Layers,
  ListChecks,
  MemoryStick,
  Zap,
} from 'lucide-react';
import { DashboardCharts } from '../charts/DashboardCharts';
import { StatusBadge } from '../components/StatusBadge';
import { useStudioData } from '../hooks/useStudioData';
import { formatDuration, formatShortDuration } from '../utils/format';

export const OverviewPage: React.FC = () => {
  const {
    files,
    jobs,
    activeProjectId,
    systemMetrics,
    backendReachable,
    openJobDetail,
    setActivePage,
  } = useStudioData();

  const scopedFiles = activeProjectId ? files.filter((f) => f.project_id === activeProjectId) : files;
  const scopedJobs = activeProjectId ? jobs.filter((j) => j.project_id === activeProjectId) : jobs;

  const totalAudioSec = scopedFiles.reduce((acc, f) => acc + (f.duration_sec ?? 0), 0);
  const totalAudioHours = totalAudioSec / 3600;
  const rtfJobs = scopedJobs.filter((j) => j.rtf !== null && j.rtf !== undefined);
  const avgRtf =
    rtfJobs.length > 0
      ? rtfJobs.reduce((acc, j) => acc + (j.rtf ?? 0), 0) / rtfJobs.length
      : null;
  const queuedCount = scopedJobs.filter((j) =>
    ['queued', 'processing', 'aligning', 'uploaded', 'validated'].includes(j.status),
  ).length;

  const onlineWorker = systemMetrics.workers[0];
  const loadedModel =
    onlineWorker?.loaded_model_id ??
    scopedJobs.find((j) => j.status === 'completed')?.model_id ??
    'mlx-community/whisper-large-v3-turbo';

  const ramDisplay =
    typeof systemMetrics.host.memory_used_percent === 'number'
      ? `${systemMetrics.host.memory_used_percent.toFixed(1)}%`
      : 'Unavailable';
  const cpuDisplay =
    typeof systemMetrics.host.cpu_percent === 'number'
      ? `${systemMetrics.host.cpu_percent.toFixed(1)}%`
      : 'Unavailable';
  const diskDisplay =
    typeof systemMetrics.storage.free_gb === 'number'
      ? `${systemMetrics.storage.free_gb.toFixed(1)} GB free`
      : 'Unavailable';

  const kpis = [
    {
      label: 'Registered Files',
      value: String(scopedFiles.length),
      sub: `${scopedFiles.filter((f) => f.media_kind === 'video').length} video • ${scopedFiles.filter((f) => f.media_kind === 'audio').length} audio`,
      icon: FileAudio2,
      accent: 'text-sky-400 bg-sky-500/15',
    },
    {
      label: 'Transcription Jobs',
      value: String(scopedJobs.length),
      sub: `${scopedJobs.filter((j) => j.status === 'completed').length} completed • ${scopedJobs.filter((j) => j.status === 'failed').length} failed`,
      icon: ListChecks,
      accent: 'text-emerald-400 bg-emerald-500/15',
    },
    {
      label: 'Audio Hours',
      value: `${totalAudioHours.toFixed(3)} h`,
      sub: `${formatShortDuration(totalAudioSec)} total media`,
      icon: Clock,
      accent: 'text-indigo-400 bg-indigo-500/15',
    },
    {
      label: 'Avg Speed (RTF)',
      value: avgRtf !== null ? `${avgRtf.toFixed(2)}×` : 'Unavailable',
      sub: avgRtf !== null ? 'Real-time factor (measured)' : 'No completed jobs yet',
      icon: Zap,
      accent: 'text-amber-400 bg-amber-500/15',
    },
    {
      label: 'Active Queue',
      value: String(queuedCount),
      sub: 'Single-worker solo pool',
      icon: Layers,
      accent: 'text-cyan-400 bg-cyan-500/15',
    },
    {
      label: 'Loaded MLX Model',
      value: loadedModel.split('/').pop() || loadedModel,
      sub: onlineWorker ? `Worker: ${onlineWorker.status}` : backendReachable ? 'Idle / Cold' : 'Offline',
      icon: Cpu,
      accent: 'text-sky-400 bg-sky-500/15',
    },
    {
      label: 'Host RAM / CPU',
      value: `${ramDisplay} / ${cpuDisplay}`,
      sub: backendReachable ? 'Live psutil telemetry' : 'Unavailable (API offline)',
      icon: MemoryStick,
      accent: 'text-emerald-400 bg-emerald-500/15',
    },
    {
      label: 'Storage Headroom',
      value: diskDisplay,
      sub: systemMetrics.storage.path,
      icon: HardDrive,
      accent: 'text-purple-400 bg-purple-500/15',
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-100">Overview Dashboard</h1>
          <p className="text-sm text-slate-400">
            Apple Silicon MLX Whisper throughput, SHA-256 media registry, and live worker health.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setActivePage('files')}
            className="studio-btn-secondary text-xs"
          >
            Upload Media
          </button>
          <button
            type="button"
            onClick={() => setActivePage('requests')}
            className="studio-btn-primary text-xs"
          >
            New Transcription
          </button>
        </div>
      </div>

      {/* KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {kpis.map((kpi) => {
          const Icon = kpi.icon;
          return (
            <div key={kpi.label} className="studio-panel p-4 flex flex-col justify-between">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="text-xs font-medium text-slate-400">{kpi.label}</div>
                  <div className="mt-1.5 text-lg font-bold text-slate-100 truncate">{kpi.value}</div>
                </div>
                <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${kpi.accent}`}>
                  <Icon className="h-4.5 w-4.5" />
                </div>
              </div>
              <div className="mt-3 text-[11px] text-slate-500 truncate">{kpi.sub}</div>
            </div>
          );
        })}
      </div>

      {/* Recharts Visualizations */}
      <DashboardCharts files={scopedFiles} jobs={scopedJobs} />

      {/* Recent Jobs Table */}
      <div className="studio-panel overflow-hidden">
        <div className="flex items-center justify-between border-b border-[#232A3B] px-5 py-4">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-sky-400" />
            <h2 className="text-sm font-semibold text-slate-100">Recent Transcription Jobs</h2>
          </div>
          <button
            type="button"
            onClick={() => setActivePage('requests')}
            className="text-xs font-medium text-sky-400 hover:text-sky-300"
          >
            View all jobs →
          </button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#0D1018] text-slate-400 uppercase tracking-wider text-[10px]">
              <tr>
                <th className="px-5 py-3">Media File</th>
                <th className="px-4 py-3">Model</th>
                <th className="px-4 py-3">Language</th>
                <th className="px-4 py-3">Duration</th>
                <th className="px-4 py-3">Speed</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1E2536]">
              {scopedJobs.slice(0, 6).map((job) => {
                const file = scopedFiles.find((f) => f.id === job.media_file_id);
                return (
                  <tr key={job.id} className="hover:bg-[#151A28]/70 transition-colors">
                    <td className="px-5 py-3 font-medium text-slate-200">
                      {file?.sanitized_filename ?? job.media_file_id.slice(0, 8)}
                    </td>
                    <td className="px-4 py-3 font-mono text-slate-400">
                      {job.model_id.split('/').pop()}
                    </td>
                    <td className="px-4 py-3 uppercase text-slate-300">{job.language_mode}</td>
                    <td className="px-4 py-3 font-mono text-slate-300">
                      {formatDuration(file?.duration_sec)}
                    </td>
                    <td className="px-4 py-3 font-mono text-sky-300">
                      {job.rtf ? `${job.rtf.toFixed(2)}×` : '—'}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={job.status} />
                    </td>
                    <td className="px-5 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => openJobDetail(job.id)}
                        className="inline-flex items-center gap-1 rounded-md bg-[#171C2B] hover:bg-sky-500/20 border border-[#2A3348] px-2.5 py-1 text-xs font-medium text-sky-300"
                      >
                        <Gauge className="h-3 w-3" />
                        Inspect
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
