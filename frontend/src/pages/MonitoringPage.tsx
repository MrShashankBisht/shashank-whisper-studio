import React from 'react';
import {
  Activity,
  AlertCircle,
  Cpu,
  Database,
  HardDrive,
  MemoryStick,
  RefreshCw,
  Server,
  Thermometer,
} from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { useStudioData } from '../hooks/useStudioData';
import { formatTimestamp, truncateMiddle } from '../utils/format';

export const MonitoringPage: React.FC = () => {
  const { readiness, systemMetrics, backendReachable, jobs, refreshTelemetry } = useStudioData();

  const host = systemMetrics.host;
  const storage = systemMetrics.storage;
  const workers = systemMetrics.workers;

  const activeQueueCount = jobs.filter((j) =>
    ['uploaded', 'validated', 'queued', 'processing', 'aligning'].includes(j.status),
  ).length;

  const renderMetricValue = (val: number | 'Unavailable' | null | undefined, suffix = '') => {
    if (val === 'Unavailable' || val === null || val === undefined) {
      return <span className="font-mono text-amber-300">Unavailable</span>;
    }
    return <span className="font-mono text-slate-100">{`${val}${suffix}`}</span>;
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-100">System & MLX Monitoring</h1>
          <p className="text-sm text-slate-400">
            Real measured telemetry from <code className="text-sky-300">/api/v1/health/system</code>. Unmeasurable hardware stats report{' '}
            <span className="font-mono text-amber-300">"Unavailable"</span>.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refreshTelemetry()}
          className="studio-btn-secondary text-xs"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Poll Telemetry
        </button>
      </div>

      {!backendReachable && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-amber-400" />
          <div>
            <strong>FastAPI Backend Offline:</strong> Live host metrics are unavailable until the API server (:8000) and Docker Compose services (PostgreSQL :5433, Redis :6379) are started. No hardware metrics are fabricated.
          </div>
        </div>
      )}

      {/* Dependency Readiness Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="studio-panel p-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Database className="h-5 w-5 text-sky-400" />
            <div>
              <div className="text-xs font-semibold text-slate-200">PostgreSQL 16</div>
              <div className="text-[11px] font-mono text-slate-500">Host Port 5433</div>
            </div>
          </div>
          <StatusBadge status={readiness.checks.postgres.status} />
        </div>

        <div className="studio-panel p-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Server className="h-5 w-5 text-red-400" />
            <div>
              <div className="text-xs font-semibold text-slate-200">Redis 7 Broker</div>
              <div className="text-[11px] font-mono text-slate-500">Host Port 6379</div>
            </div>
          </div>
          <StatusBadge status={readiness.checks.redis.status} />
        </div>

        <div className="studio-panel p-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <HardDrive className="h-5 w-5 text-emerald-400" />
            <div>
              <div className="text-xs font-semibold text-slate-200">Media Storage</div>
              <div className="text-[11px] font-mono text-slate-500 truncate max-w-[130px]">
                {storage.path}
              </div>
            </div>
          </div>
          <StatusBadge status={readiness.checks.storage.status} />
        </div>

        <div className="studio-panel p-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Activity className="h-5 w-5 text-amber-400" />
            <div>
              <div className="text-xs font-semibold text-slate-200">Queue Depth</div>
              <div className="text-[11px] font-mono text-slate-500">Celery Solo Pool</div>
            </div>
          </div>
          <span className="font-mono text-lg font-bold text-slate-100">{activeQueueCount}</span>
        </div>
      </div>

      {/* Host Hardware & Honest Unavailable Telemetry */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="studio-panel p-5 space-y-4">
          <div className="flex items-center gap-2">
            <Cpu className="h-4 w-4 text-sky-400" />
            <h2 className="text-sm font-semibold text-slate-100">Compute & Apple Metal GPU</h2>
          </div>
          <div className="space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-[#1E2536] pb-2">
              <span className="text-slate-400">Host CPU Utilization</span>
              {renderMetricValue(host.cpu_percent, '%')}
            </div>
            <div className="flex items-center justify-between border-b border-[#1E2536] pb-2">
              <span className="text-slate-400">Logical CPU Cores</span>
              {renderMetricValue(host.cpu_count_logical)}
            </div>
            <div className="flex items-center justify-between border-b border-[#1E2536] pb-2">
              <span className="text-slate-400">Metal GPU Utilization</span>
              {renderMetricValue(host.gpu_utilization_percent, '%')}
            </div>
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-slate-400">
                <Thermometer className="h-3.5 w-3.5 text-slate-500" />
                GPU Temperature
              </span>
              {renderMetricValue(host.gpu_temperature_c, ' °C')}
            </div>
          </div>
        </div>

        <div className="studio-panel p-5 space-y-4">
          <div className="flex items-center gap-2">
            <MemoryStick className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-semibold text-slate-100">Unified Memory (16 GB Constraint)</h2>
          </div>
          <div className="space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-[#1E2536] pb-2">
              <span className="text-slate-400">Total Unified RAM</span>
              {renderMetricValue(host.memory_total_mb, ' MB')}
            </div>
            <div className="flex items-center justify-between border-b border-[#1E2536] pb-2">
              <span className="text-slate-400">Available RAM</span>
              {renderMetricValue(host.memory_available_mb, ' MB')}
            </div>
            <div className="flex items-center justify-between border-b border-[#1E2536] pb-2">
              <span className="text-slate-400">Memory Used</span>
              {renderMetricValue(host.memory_used_percent, '%')}
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-400">FastAPI Process RSS (PID {systemMetrics.api_process.pid})</span>
              {renderMetricValue(systemMetrics.api_process.rss_mb, ' MB')}
            </div>
          </div>
        </div>

        <div className="studio-panel p-5 space-y-4">
          <div className="flex items-center gap-2">
            <HardDrive className="h-4 w-4 text-indigo-400" />
            <h2 className="text-sm font-semibold text-slate-100">Disk & Storage Telemetry</h2>
          </div>
          <div className="space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-[#1E2536] pb-2">
              <span className="text-slate-400">Storage Root</span>
              <span className="font-mono text-slate-300 truncate max-w-[160px]">{storage.path}</span>
            </div>
            <div className="flex items-center justify-between border-b border-[#1E2536] pb-2">
              <span className="text-slate-400">Total Volume</span>
              {renderMetricValue(storage.total_gb, ' GB')}
            </div>
            <div className="flex items-center justify-between border-b border-[#1E2536] pb-2">
              <span className="text-slate-400">Used Space</span>
              {renderMetricValue(storage.used_gb, ' GB')}
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-400">Free Headroom</span>
              {renderMetricValue(storage.free_gb, ' GB')}
            </div>
          </div>
        </div>
      </div>

      {/* Native MLX Workers Table */}
      <div className="studio-panel overflow-hidden">
        <div className="flex items-center justify-between border-b border-[#232A3B] px-5 py-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">Native MLX Whisper Workers</h2>
            <p className="text-xs text-slate-400">
              Enforces single-model residency (`--pool=solo --concurrency=1`) on Apple M5 Unified RAM.
            </p>
          </div>
          <span className="font-mono text-xs text-slate-400">
            Last poll: {formatTimestamp(systemMetrics.timestamp)}
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#0D1018] text-slate-400 uppercase tracking-wider text-[10px]">
              <tr>
                <th className="px-5 py-3">Worker Name</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Pool / Concurrency</th>
                <th className="px-4 py-3">Loaded Model</th>
                <th className="px-4 py-3">Device</th>
                <th className="px-4 py-3">RSS / CPU</th>
                <th className="px-4 py-3">Current Job</th>
                <th className="px-5 py-3">Last Heartbeat</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1E2536]">
              {workers.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-5 py-10 text-center text-slate-500">
                    No active Celery MLX worker heartbeats reported (Status: <span className="font-mono text-amber-300">Unavailable</span>).
                  </td>
                </tr>
              ) : (
                workers.map((w) => (
                  <tr key={w.worker_name} className="hover:bg-[#151A28]/70">
                    <td className="px-5 py-3 font-mono text-slate-200">{w.worker_name}</td>
                    <td className="px-4 py-3">
                      <StatusBadge status={w.status} />
                    </td>
                    <td className="px-4 py-3 font-mono text-slate-300">
                      {w.pool_type} (concurrency={w.concurrency})
                    </td>
                    <td className="px-4 py-3 font-mono text-sky-300">
                      {w.loaded_model_id ?? 'Not loaded yet'}
                    </td>
                    <td className="px-4 py-3 uppercase font-mono text-emerald-300">{w.device}</td>
                    <td className="px-4 py-3 font-mono text-slate-300">
                      {w.rss_mb !== null ? `${w.rss_mb.toFixed(1)} MB` : 'Unavailable'} /{' '}
                      {w.cpu_percent !== null ? `${w.cpu_percent.toFixed(1)}%` : 'Unavailable'}
                    </td>
                    <td className="px-4 py-3 font-mono text-slate-400">
                      {w.current_job_id ? truncateMiddle(w.current_job_id, 8, 4) : 'Idle'}
                    </td>
                    <td className="px-5 py-3 text-slate-400">{formatTimestamp(w.last_heartbeat_at)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
