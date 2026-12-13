import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  apiClient,
  ApiError,
  getStoredTokens,
  loadStudioSettings,
  saveStudioSettings,
  setStoredTokens,
} from '../services/api';
import {
  OFFLINE_READINESS,
  SAMPLE_FILES,
  SAMPLE_JOBS,
  SAMPLE_PROJECT,
  UNAVAILABLE_SYSTEM_METRICS,
} from '../services/demoData';
import type {
  AppPageId,
  MediaFileResponse,
  ProjectResponse,
  ReadinessResponse,
  StudioSettings,
  SystemMetricsResponse,
  TranscriptionJobResponse,
  UserResponse,
} from '../types/api';

interface StudioContextValue {
  activePage: AppPageId;
  setActivePage: (page: AppPageId) => void;
  selectedJobId: string | null;
  openJobDetail: (jobId: string) => void;
  openTimelineEditor: (jobId: string) => void;
  pendingJobFileId: string | null;
  clearPendingJobFileId: () => void;
  openCreateJobForFile: (fileId: string) => void;
  user: UserResponse | null;
  isAuthenticated: boolean;
  isSampleMode: boolean;
  setSampleMode: (enabled: boolean) => void;
  backendReachable: boolean;
  readiness: ReadinessResponse;
  systemMetrics: SystemMetricsResponse;
  projects: ProjectResponse[];
  activeProjectId: string | null;
  setActiveProjectId: (id: string | null) => void;
  files: MediaFileResponse[];
  jobs: TranscriptionJobResponse[];
  settings: StudioSettings;
  updateSettings: (next: StudioSettings) => void;
  refreshAll: () => Promise<void>;
  refreshTelemetry: () => Promise<void>;
  login: (usernameOrEmail: string, password: string) => Promise<void>;
  register: (payload: { email: string; username: string; password: string; full_name?: string }) => Promise<void>;
  setApiKeyCredential: (apiKey: string) => Promise<void>;
  logout: () => void;
  authModalOpen: boolean;
  setAuthModalOpen: (open: boolean) => void;
  lastError: string | null;
  clearError: () => void;
}

const StudioContext = createContext<StudioContextValue | null>(null);

function parseRouteState(pathname: string): { page: AppPageId; jobIdFromUrl: string | null } {
  const clean = pathname.replace(/\/+$/, '') || '/';
  if (clean === '/' || clean === '') return { page: 'overview', jobIdFromUrl: null };
  if (clean === '/files') return { page: 'files', jobIdFromUrl: null };
  if (clean === '/requests') return { page: 'requests', jobIdFromUrl: null };
  if (clean === '/monitoring') return { page: 'monitoring', jobIdFromUrl: null };
  if (clean === '/settings') return { page: 'settings', jobIdFromUrl: null };
  if (clean === '/jobs') return { page: 'detail', jobIdFromUrl: null };
  if (clean.startsWith('/jobs/')) {
    return { page: 'detail', jobIdFromUrl: decodeURIComponent(clean.slice('/jobs/'.length)) || null };
  }
  if (clean === '/timeline') return { page: 'timeline', jobIdFromUrl: null };
  if (clean.startsWith('/timeline/')) {
    return { page: 'timeline', jobIdFromUrl: decodeURIComponent(clean.slice('/timeline/'.length)) || null };
  }
  return { page: 'overview', jobIdFromUrl: null };
}

export const StudioProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  const navigate = useNavigate();
  const { page: activePage, jobIdFromUrl } = useMemo(
    () => parseRouteState(location.pathname),
    [location.pathname],
  );
  const [selectedJobId, setSelectedJobId] = useState<string | null>(
    jobIdFromUrl || SAMPLE_JOBS[0].id,
  );
  const [pendingJobFileId, setPendingJobFileId] = useState<string | null>(null);

  useEffect(() => {
    if (jobIdFromUrl) {
      setSelectedJobId(jobIdFromUrl);
    }
  }, [jobIdFromUrl]);

  const [user, setUser] = useState<UserResponse | null>(null);
  const [isSampleMode, setIsSampleMode] = useState<boolean>(true);
  const [backendReachable, setBackendReachable] = useState<boolean>(false);
  const [readiness, setReadiness] = useState<ReadinessResponse>(OFFLINE_READINESS);
  const [systemMetrics, setSystemMetrics] = useState<SystemMetricsResponse>(UNAVAILABLE_SYSTEM_METRICS);

  const [projects, setProjects] = useState<ProjectResponse[]>([SAMPLE_PROJECT]);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [files, setFiles] = useState<MediaFileResponse[]>(SAMPLE_FILES);
  const [jobs, setJobs] = useState<TranscriptionJobResponse[]>(SAMPLE_JOBS);
  const [settings, setSettings] = useState<StudioSettings>(() => loadStudioSettings());
  const [authModalOpen, setAuthModalOpen] = useState<boolean>(false);
  const [lastError, setLastError] = useState<string | null>(null);

  const clearError = useCallback(() => setLastError(null), []);

  const refreshTelemetry = useCallback(async () => {
    try {
      const [readyRes, sysRes] = await Promise.all([
        apiClient.getReadiness(),
        apiClient.getSystemMetrics(),
      ]);
      setBackendReachable(true);
      setReadiness(readyRes);
      setSystemMetrics(sysRes);
    } catch {
      setBackendReachable(false);
      setReadiness(OFFLINE_READINESS);
      setSystemMetrics(UNAVAILABLE_SYSTEM_METRICS);
    }
  }, []);

  const refreshLiveWorkspace = useCallback(async () => {
    const tokens = getStoredTokens();
    if (!tokens.accessToken && !tokens.apiKey) {
      return false;
    }
    try {
      const [meRes, projRes, filesRes, jobsRes] = await Promise.all([
        apiClient.getMe(),
        apiClient.listProjects({ page: 1, page_size: 50 }),
        apiClient.listFiles({ page: 1, page_size: 100 }),
        apiClient.listTranscriptions({ page: 1, page_size: 100 }),
      ]);
      setUser(meRes);
      setProjects(projRes.items);
      setFiles(filesRes.items);
      setJobs(jobsRes.items);
      if (jobsRes.items.length > 0) {
        setSelectedJobId((prev) =>
          prev && jobsRes.items.some((j) => j.id === prev) ? prev : jobsRes.items[0].id,
        );
      }
      setIsSampleMode(false);
      setLastError(null);
      return true;
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setStoredTokens({ accessToken: null, refreshToken: null });
        setUser(null);
      }
      return false;
    }
  }, []);

  const refreshAll = useCallback(async () => {
    await refreshTelemetry();
    const ok = await refreshLiveWorkspace();
    if (!ok && isSampleMode) {
      setProjects([SAMPLE_PROJECT]);
      setFiles(SAMPLE_FILES);
      setJobs(SAMPLE_JOBS);
    }
  }, [refreshTelemetry, refreshLiveWorkspace, isSampleMode]);

  useEffect(() => {
    void refreshAll();
    const timer = window.setInterval(() => {
      void refreshTelemetry();
    }, 10000);
    return () => window.clearInterval(timer);
  }, [refreshAll, refreshTelemetry]);

  const setSampleMode = useCallback(
    (enabled: boolean) => {
      setIsSampleMode(enabled);
      if (enabled) {
        setProjects([SAMPLE_PROJECT]);
        setFiles(SAMPLE_FILES);
        setJobs(SAMPLE_JOBS);
        setSelectedJobId(SAMPLE_JOBS[0].id);
      } else {
        void refreshLiveWorkspace();
      }
    },
    [refreshLiveWorkspace],
  );

  const updateSettings = useCallback((next: StudioSettings) => {
    saveStudioSettings(next);
    setSettings(next);
  }, []);

  const login = useCallback(
    async (usernameOrEmail: string, password: string) => {
      const pair = await apiClient.login(usernameOrEmail, password);
      setStoredTokens({ accessToken: pair.access_token, refreshToken: pair.refresh_token });
      setUser(pair.user);
      setIsSampleMode(false);
      setAuthModalOpen(false);
      await refreshAll();
    },
    [refreshAll],
  );

  const register = useCallback(
    async (payload: { email: string; username: string; password: string; full_name?: string }) => {
      const pair = await apiClient.register(payload);
      setStoredTokens({ accessToken: pair.access_token, refreshToken: pair.refresh_token });
      setUser(pair.user);
      setIsSampleMode(false);
      setAuthModalOpen(false);
      await refreshAll();
    },
    [refreshAll],
  );

  const setApiKeyCredential = useCallback(
    async (apiKey: string) => {
      setStoredTokens({ accessToken: null, refreshToken: null, apiKey: apiKey.trim() || null });
      const ok = await refreshLiveWorkspace();
      if (!ok) {
        throw new Error('Could not authenticate with that API key against the backend.');
      }
      setAuthModalOpen(false);
    },
    [refreshLiveWorkspace],
  );

  const logout = useCallback(() => {
    setStoredTokens({ accessToken: null, refreshToken: null, apiKey: null });
    setUser(null);
    setIsSampleMode(true);
    setProjects([SAMPLE_PROJECT]);
    setFiles(SAMPLE_FILES);
    setJobs(SAMPLE_JOBS);
    setSelectedJobId(SAMPLE_JOBS[0].id);
  }, []);

  const setActivePage = useCallback(
    (page: AppPageId) => {
      switch (page) {
        case 'overview':
          navigate('/');
          break;
        case 'files':
          navigate('/files');
          break;
        case 'requests':
          navigate('/requests');
          break;
        case 'detail':
          navigate(selectedJobId ? `/jobs/${encodeURIComponent(selectedJobId)}` : '/jobs');
          break;
        case 'timeline':
          navigate(selectedJobId ? `/timeline/${encodeURIComponent(selectedJobId)}` : '/timeline');
          break;
        case 'monitoring':
          navigate('/monitoring');
          break;
        case 'settings':
          navigate('/settings');
          break;
        default:
          navigate('/');
      }
    },
    [navigate, selectedJobId],
  );

  const openJobDetail = useCallback(
    (jobId: string) => {
      setSelectedJobId(jobId);
      navigate(`/jobs/${encodeURIComponent(jobId)}`);
    },
    [navigate],
  );

  const openTimelineEditor = useCallback(
    (jobId: string) => {
      setSelectedJobId(jobId);
      navigate(`/timeline/${encodeURIComponent(jobId)}`);
    },
    [navigate],
  );

  const clearPendingJobFileId = useCallback(() => setPendingJobFileId(null), []);

  const openCreateJobForFile = useCallback(
    (fileId: string) => {
      setPendingJobFileId(fileId);
      navigate('/requests');
    },
    [navigate],
  );

  return (
    <StudioContext.Provider
      value={{
        activePage,
        setActivePage,
        selectedJobId,
        openJobDetail,
        openTimelineEditor,
        pendingJobFileId,
        clearPendingJobFileId,
        openCreateJobForFile,
        user,
        isAuthenticated: user !== null,
        isSampleMode,
        setSampleMode,
        backendReachable,
        readiness,
        systemMetrics,
        projects,
        activeProjectId,
        setActiveProjectId,
        files,
        jobs,
        settings,
        updateSettings,
        refreshAll,
        refreshTelemetry,
        login,
        register,
        setApiKeyCredential,
        logout,
        authModalOpen,
        setAuthModalOpen,
        lastError,
        clearError,
      }}
    >
      {children}
    </StudioContext.Provider>
  );
};

export function useStudioData(): StudioContextValue {
  const ctx = useContext(StudioContext);
  if (!ctx) {
    throw new Error('useStudioData must be used inside StudioProvider');
  }
  return ctx;
}
