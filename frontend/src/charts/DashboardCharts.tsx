import React from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { MediaFileResponse, TranscriptionJobResponse } from '../types/api';

interface DashboardChartsProps {
  files: MediaFileResponse[];
  jobs: TranscriptionJobResponse[];
}

const CHART_COLORS = ['#38BDF8', '#10B981', '#818CF8', '#F59E0B', '#EF4444'];

const tooltipStyle = {
  backgroundColor: '#111520',
  borderColor: '#232A3B',
  borderRadius: '0.75rem',
  color: '#F1F5F9',
  fontSize: '12px',
};

export const DashboardCharts: React.FC<DashboardChartsProps> = ({ files, jobs }) => {
  const fileMap = new Map(files.map((f) => [f.id, f]));

  // Aggregate daily volume & audio hours from real job timestamps
  const dailyMap = new Map<string, { day: string; jobs: number; audioHours: number; rtfSum: number; rtfCount: number }>();
  for (const job of jobs) {
    const day = (job.created_at || '').slice(0, 10) || 'Unknown';
    const entry = dailyMap.get(day) ?? { day, jobs: 0, audioHours: 0, rtfSum: 0, rtfCount: 0 };
    entry.jobs += 1;
    const dur = fileMap.get(job.media_file_id)?.duration_sec ?? 0;
    entry.audioHours += dur / 3600;
    if (job.rtf !== null && job.rtf !== undefined) {
      entry.rtfSum += job.rtf;
      entry.rtfCount += 1;
    }
    dailyMap.set(day, entry);
  }

  const dailyData = Array.from(dailyMap.values())
    .sort((a, b) => a.day.localeCompare(b.day))
    .map((d) => ({
      day: d.day,
      jobs: d.jobs,
      audioMinutes: Number((d.audioHours * 60).toFixed(2)),
      avgRtf: d.rtfCount > 0 ? Number((d.rtfSum / d.rtfCount).toFixed(2)) : 0,
    }));

  // Per-job processing speed trend
  const speedTrend = [...jobs]
    .sort((a, b) => a.created_at.localeCompare(b.created_at))
    .map((j, idx) => ({
      label: `#${idx + 1} (${j.language_mode})`,
      rtf: j.rtf ?? 0,
      procSec: j.processing_duration_sec ?? 0,
    }));

  // Success vs failure rate
  const statusCounts = {
    Completed: jobs.filter((j) => j.status === 'completed').length,
    Active: jobs.filter((j) => ['queued', 'processing', 'aligning', 'uploaded', 'validated'].includes(j.status)).length,
    Failed: jobs.filter((j) => j.status === 'failed').length,
    Cancelled: jobs.filter((j) => j.status === 'cancelled').length,
  };
  const statusData = Object.entries(statusCounts)
    .filter(([, value]) => value > 0)
    .map(([name, value]) => ({ name, value }));

  // Model distribution
  const modelMap = new Map<string, number>();
  for (const j of jobs) {
    const shortName = j.model_id.split('/').pop() || j.model_id;
    modelMap.set(shortName, (modelMap.get(shortName) ?? 0) + 1);
  }
  const modelData = Array.from(modelMap.entries()).map(([model, count]) => ({ model, count }));

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
      {/* 1. Daily Volume */}
      <div className="studio-panel p-5">
        <div className="mb-4">
          <h3 className="text-sm font-semibold text-slate-100">Daily Transcription Volume</h3>
          <p className="text-xs text-slate-400">Jobs submitted per day</p>
        </div>
        <div className="h-60">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={dailyData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1E2536" />
              <XAxis dataKey="day" stroke="#64748B" fontSize={11} />
              <YAxis stroke="#64748B" fontSize={11} allowDecimals={false} />
              <Tooltip contentStyle={tooltipStyle} />
              <Bar dataKey="jobs" name="Jobs" fill="#38BDF8" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* 2. Audio Minutes Processed */}
      <div className="studio-panel p-5">
        <div className="mb-4">
          <h3 className="text-sm font-semibold text-slate-100">Audio Duration Processed (Minutes)</h3>
          <p className="text-xs text-slate-400">Cumulative media length transcribed</p>
        </div>
        <div className="h-60">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={dailyData}>
              <defs>
                <linearGradient id="audioGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#10B981" stopOpacity={0.35} />
                  <stop offset="95%" stopColor="#10B981" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#1E2536" />
              <XAxis dataKey="day" stroke="#64748B" fontSize={11} />
              <YAxis stroke="#64748B" fontSize={11} />
              <Tooltip contentStyle={tooltipStyle} />
              <Area
                type="monotone"
                dataKey="audioMinutes"
                name="Audio (min)"
                stroke="#10B981"
                strokeWidth={2}
                fillOpacity={1}
                fill="url(#audioGrad)"
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* 3. Processing Speed / RTF Trends */}
      <div className="studio-panel p-5">
        <div className="mb-4">
          <h3 className="text-sm font-semibold text-slate-100">Processing Speed Trend (RTF ×)</h3>
          <p className="text-xs text-slate-400">Measured Audio Duration / Processing Time</p>
        </div>
        <div className="h-60">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={speedTrend}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1E2536" />
              <XAxis dataKey="label" stroke="#64748B" fontSize={11} />
              <YAxis stroke="#64748B" fontSize={11} />
              <Tooltip contentStyle={tooltipStyle} />
              <Line
                type="monotone"
                dataKey="rtf"
                name="RTF (x)"
                stroke="#38BDF8"
                strokeWidth={2.5}
                dot={{ r: 4, fill: '#38BDF8' }}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* 4 & 5. Success/Failure Rate + Model Distribution */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
        <div className="studio-panel p-5">
          <div className="mb-2">
            <h3 className="text-sm font-semibold text-slate-100">Success / Failure Rate</h3>
            <p className="text-xs text-slate-400">Job outcomes breakdown</p>
          </div>
          <div className="h-52">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={statusData.length ? statusData : [{ name: 'No Jobs', value: 1 }]}
                  dataKey="value"
                  nameKey="name"
                  cx="50%"
                  cy="50%"
                  innerRadius={44}
                  outerRadius={70}
                  paddingAngle={3}
                >
                  {(statusData.length ? statusData : [{ name: 'No Jobs', value: 1 }]).map((entry, idx) => (
                    <Cell
                      key={entry.name}
                      fill={
                        entry.name === 'Completed'
                          ? '#10B981'
                          : entry.name === 'Failed'
                            ? '#EF4444'
                            : entry.name === 'Active'
                              ? '#38BDF8'
                              : CHART_COLORS[idx % CHART_COLORS.length]
                      }
                    />
                  ))}
                </Pie>
                <Tooltip contentStyle={tooltipStyle} />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="flex flex-wrap gap-2 justify-center text-[11px] text-slate-400">
            {statusData.map((s) => (
              <span key={s.name} className="rounded bg-[#171C2B] px-2 py-0.5">
                {s.name}: <strong className="text-slate-200">{s.value}</strong>
              </span>
            ))}
          </div>
        </div>

        <div className="studio-panel p-5">
          <div className="mb-2">
            <h3 className="text-sm font-semibold text-slate-100">Model Distribution</h3>
            <p className="text-xs text-slate-400">Jobs by MLX Whisper model</p>
          </div>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={modelData} layout="vertical" margin={{ left: 10 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E2536" />
                <XAxis type="number" stroke="#64748B" fontSize={11} allowDecimals={false} />
                <YAxis dataKey="model" type="category" stroke="#94A3B8" fontSize={10} width={110} />
                <Tooltip contentStyle={tooltipStyle} />
                <Bar dataKey="count" name="Jobs" fill="#818CF8" radius={[0, 6, 6, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </div>
  );
};
