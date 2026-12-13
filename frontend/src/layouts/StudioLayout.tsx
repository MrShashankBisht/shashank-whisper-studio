import React, { useState } from 'react';
import {
  Activity,
  AudioWaveform,
  ChevronLeft,
  ChevronRight,
  Cpu,
  FileAudio2,
  FolderKanban,
  LayoutDashboard,
  ListChecks,
  LogIn,
  LogOut,
  RefreshCw,
  Scissors,
  Settings,
  Sparkles,
} from 'lucide-react';
import { useStudioData } from '../hooks/useStudioData';
import type { AppPageId } from '../types/api';
import { StatusBadge } from '../components/StatusBadge';

interface NavItem {
  id: AppPageId;
  label: string;
  subtitle: string;
  icon: React.FC<{ className?: string }>;
}

const NAV_ITEMS: NavItem[] = [
  { id: 'overview', label: 'Overview', subtitle: 'KPIs & analytics', icon: LayoutDashboard },
  { id: 'files', label: 'File Manager', subtitle: 'SHA-256 registry', icon: FileAudio2 },
  { id: 'requests', label: 'Transcriptions', subtitle: 'Queue & lifecycle', icon: ListChecks },
  { id: 'detail', label: 'Transcript Player', subtitle: 'Word-sync view', icon: AudioWaveform },
  { id: 'timeline', label: 'Timeline Editor', subtitle: 'NLE & overlays', icon: Scissors },
  { id: 'monitoring', label: 'System Monitor', subtitle: 'MLX & hardware', icon: Activity },
  { id: 'settings', label: 'Settings', subtitle: 'Engine & API keys', icon: Settings },
];

export const StudioLayout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const {
    activePage,
    setActivePage,
    user,
    isAuthenticated,
    isSampleMode,
    setSampleMode,
    backendReachable,
    readiness,
    projects,
    activeProjectId,
    setActiveProjectId,
    refreshAll,
    setAuthModalOpen,
    logout,
  } = useStudioData();
  const [collapsed, setCollapsed] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await refreshAll();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="flex h-screen w-full overflow-hidden bg-[#090B10] text-slate-100">
      {/* Sidebar */}
      <aside
        className={`flex flex-col border-r border-[#232A3B] bg-[#0D1018] transition-all duration-200 ${
          collapsed ? 'w-[72px]' : 'w-64'
        }`}
      >
        <div className="flex h-16 items-center justify-between border-b border-[#232A3B] px-4">
          <div className="flex items-center gap-3 overflow-hidden">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-sky-400 to-cyan-600 text-slate-950 shadow-glow">
              <Cpu className="h-5 w-5" />
            </div>
            {!collapsed && (
              <div className="truncate">
                <div className="text-sm font-bold tracking-tight text-slate-100">Whisper Studio</div>
                <div className="text-[11px] font-mono text-sky-400">Apple Silicon MLX</div>
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-[#171C2B] hover:text-slate-100"
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activePage === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActivePage(item.id)}
                className={`group flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left transition-all ${
                  active
                    ? 'bg-sky-500/15 text-sky-300 border border-sky-500/30 shadow-sm'
                    : 'text-slate-400 hover:bg-[#151A28] hover:text-slate-100 border border-transparent'
                }`}
              >
                <Icon
                  className={`h-4.5 w-4.5 shrink-0 ${
                    active ? 'text-sky-400' : 'text-slate-400 group-hover:text-slate-200'
                  }`}
                />
                {!collapsed && (
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-medium leading-tight truncate">{item.label}</div>
                    <div className="text-[11px] text-slate-500 truncate">{item.subtitle}</div>
                  </div>
                )}
              </button>
            );
          })}
        </nav>

        <div className="border-t border-[#232A3B] p-3 space-y-2">
          {!collapsed && (
            <div className="rounded-xl bg-[#111520] border border-[#232A3B] p-3">
              <div className="flex items-center justify-between text-xs">
                <span className="text-slate-400">API Readiness</span>
                <StatusBadge status={backendReachable ? readiness.status : 'offline'} />
              </div>
              <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
                <span>Workers Online</span>
                <span className="font-mono text-slate-200">
                  {backendReachable ? readiness.checks.workers.online : 'Unavailable'}
                </span>
              </div>
            </div>
          )}

          {isAuthenticated && user ? (
            <button
              type="button"
              onClick={logout}
              className="flex w-full items-center justify-center gap-2 rounded-lg border border-[#232A3B] bg-[#111520] px-3 py-2 text-xs font-medium text-slate-300 hover:bg-[#171C2B]"
            >
              <LogOut className="h-3.5 w-3.5" />
              {!collapsed && <span className="truncate">{user.username} • Sign out</span>}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setAuthModalOpen(true)}
              className="studio-btn-primary w-full text-xs py-2"
            >
              <LogIn className="h-3.5 w-3.5" />
              {!collapsed && <span>Connect API</span>}
            </button>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex flex-1 flex-col min-w-0 overflow-hidden">
        {/* Top Bar */}
        <header className="flex h-16 shrink-0 items-center justify-between border-b border-[#232A3B] bg-[#0D1018]/90 px-6 backdrop-blur">
          <div className="flex items-center gap-4 min-w-0">
            <div className="flex items-center gap-2 text-xs text-slate-400">
              <FolderKanban className="h-4 w-4 text-sky-400 shrink-0" />
              <select
                value={activeProjectId ?? ''}
                onChange={(e) => setActiveProjectId(e.target.value || null)}
                className="bg-[#111520] border border-[#232A3B] rounded-lg px-2.5 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-sky-400"
              >
                <option value="">All Projects ({projects.length})</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>

            {isSampleMode && (
              <div className="hidden md:inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-3 py-1 text-xs text-amber-300">
                <Sparkles className="h-3.5 w-3.5" />
                <span>Sample Workspace (Phase 2/4 Verified Artifacts)</span>
                {isAuthenticated && (
                  <button
                    type="button"
                    onClick={() => setSampleMode(false)}
                    className="ml-1 underline hover:text-amber-200"
                  >
                    Switch to Live
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2.5">
            {isAuthenticated && !isSampleMode && (
              <button
                type="button"
                onClick={() => setSampleMode(true)}
                className="studio-btn-secondary text-xs py-1.5 px-2.5"
              >
                View Sample
              </button>
            )}
            <button
              type="button"
              onClick={() => void handleRefresh()}
              className="studio-btn-secondary text-xs py-1.5 px-3"
              title="Refresh workspace and system telemetry"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
              <span className="hidden sm:inline">Refresh</span>
            </button>
          </div>
        </header>

        {/* Active Page Viewport */}
        <main className="flex-1 overflow-y-auto p-6">{children}</main>
      </div>
    </div>
  );
};
