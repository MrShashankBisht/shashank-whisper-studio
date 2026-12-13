import type {
  ApiKeyCreatedResponse,
  ApiKeyResponse,
  ExportFormat,
  ExportRecordResponse,
  FileIntegrityRecordResponse,
  MediaFileResponse,
  MediaUploadResponse,
  MessageResponse,
  PaginatedResponse,
  ProjectResponse,
  ReadinessResponse,
  StudioSettings,
  SystemMetricsResponse,
  TextOverlayResponse,
  TimelineRevisionResponse,
  TokenPairResponse,
  TranscriptionJobDetailResponse,
  TranscriptionJobResponse,
  TranscriptSegmentResponse,
  UserResponse,
} from '../types/api';

const RAW_BASE_PATH = import.meta.env.VITE_BASE_PATH || '/';
const SCOPE_SUFFIX =
  RAW_BASE_PATH === '/' ? '' : `_${RAW_BASE_PATH.replace(/^\/+|\/+$/g, '').replace(/[^a-zA-Z0-9_-]/g, '_')}`;

const STORAGE_ACCESS_KEY = `ws_access_token${SCOPE_SUFFIX}`;
const STORAGE_REFRESH_KEY = `ws_refresh_token${SCOPE_SUFFIX}`;
const STORAGE_API_KEY = `ws_api_key${SCOPE_SUFFIX}`;
const STORAGE_SETTINGS_KEY = `ws_studio_settings${SCOPE_SUFFIX}`;

const DEFAULT_API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/+$/, '');

export const DEFAULT_STUDIO_SETTINGS: StudioSettings = {
  apiBaseUrl: DEFAULT_API_BASE_URL,
  defaultModel: 'mlx-community/whisper-large-v3-turbo',
  defaultLanguage: 'auto',
  wordTimestampsEnabled: true,
  vadEnabled: true,
  conditionOnPreviousText: false,
  celeryWorkerPool: 'solo',
  celeryConcurrency: 1,
  staleJobTimeoutSec: 1800,
  storageRoot: './storage',
  maxUploadSizeMb: 2048,
  tempRetentionHours: 24,
  logLevel: 'INFO',
};

export function loadStudioSettings(): StudioSettings {
  try {
    const raw = localStorage.getItem(STORAGE_SETTINGS_KEY);
    if (!raw) return DEFAULT_STUDIO_SETTINGS;
    return { ...DEFAULT_STUDIO_SETTINGS, ...(JSON.parse(raw) as Partial<StudioSettings>) };
  } catch {
    return DEFAULT_STUDIO_SETTINGS;
  }
}

export function saveStudioSettings(settings: StudioSettings): void {
  localStorage.setItem(STORAGE_SETTINGS_KEY, JSON.stringify(settings));
}

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

function getBaseUrl(): string {
  const s = loadStudioSettings();
  return (s.apiBaseUrl || DEFAULT_API_BASE_URL).replace(/\/+$/, '');
}

export function getStoredTokens(): {
  accessToken: string | null;
  refreshToken: string | null;
  apiKey: string | null;
} {
  return {
    accessToken: localStorage.getItem(STORAGE_ACCESS_KEY),
    refreshToken: localStorage.getItem(STORAGE_REFRESH_KEY),
    apiKey: localStorage.getItem(STORAGE_API_KEY),
  };
}

export function setStoredTokens(tokens: {
  accessToken?: string | null;
  refreshToken?: string | null;
  apiKey?: string | null;
}): void {
  if (tokens.accessToken !== undefined) {
    if (tokens.accessToken) localStorage.setItem(STORAGE_ACCESS_KEY, tokens.accessToken);
    else localStorage.removeItem(STORAGE_ACCESS_KEY);
  }
  if (tokens.refreshToken !== undefined) {
    if (tokens.refreshToken) localStorage.setItem(STORAGE_REFRESH_KEY, tokens.refreshToken);
    else localStorage.removeItem(STORAGE_REFRESH_KEY);
  }
  if (tokens.apiKey !== undefined) {
    if (tokens.apiKey) localStorage.setItem(STORAGE_API_KEY, tokens.apiKey);
    else localStorage.removeItem(STORAGE_API_KEY);
  }
}

function buildAuthHeaders(extra?: Record<string, string>): Record<string, string> {
  const { accessToken, apiKey } = getStoredTokens();
  const headers: Record<string, string> = { ...extra };
  if (accessToken) {
    headers['Authorization'] = `Bearer ${accessToken}`;
  } else if (apiKey) {
    headers['X-API-Key'] = apiKey;
  }
  return headers;
}

let refreshInFlight: Promise<boolean> | null = null;

async function refreshAccessTokenIfPossible(): Promise<boolean> {
  const { refreshToken } = getStoredTokens();
  if (!refreshToken) return false;

  if (refreshInFlight) {
    return refreshInFlight;
  }

  refreshInFlight = (async () => {
    try {
      const res = await fetch(`${getBaseUrl()}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!res.ok) {
        setStoredTokens({ accessToken: null, refreshToken: null });
        return false;
      }
      const pair = (await res.json()) as TokenPairResponse;
      setStoredTokens({
        accessToken: pair.access_token,
        refreshToken: pair.refresh_token,
      });
      return true;
    } catch {
      return false;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

async function fetchWithAutoRefresh(
  url: string,
  init: RequestInit = {},
  extraHeaders?: Record<string, string>,
  skipAuthRefresh = false,
): Promise<Response> {
  const response = await fetch(url, {
    ...init,
    headers: buildAuthHeaders(extraHeaders),
  });

  if (response.status === 401 && !skipAuthRefresh) {
    const { accessToken, refreshToken } = getStoredTokens();
    if (accessToken && refreshToken) {
      const refreshed = await refreshAccessTokenIfPossible();
      if (refreshed) {
        return fetch(url, {
          ...init,
          headers: buildAuthHeaders(extraHeaders),
        });
      }
    }
  }
  return response;
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const url = `${getBaseUrl()}${path}`;
  const extraHeaders =
    init.body instanceof FormData
      ? (init.headers as Record<string, string> | undefined)
      : { 'Content-Type': 'application/json', ...(init.headers as Record<string, string> | undefined) };

  const isAuthEndpoint =
    path.startsWith('/auth/login') ||
    path.startsWith('/auth/register') ||
    path.startsWith('/auth/refresh');

  const response = await fetchWithAutoRefresh(url, init, extraHeaders, isAuthEndpoint);
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: unknown; message?: string };
      if (typeof payload.detail === 'string') detail = payload.detail;
      else if (payload.detail) detail = JSON.stringify(payload.detail);
      else if (payload.message) detail = payload.message;
    } catch {
      detail = response.statusText || detail;
    }
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const apiClient = {
  // Health & Telemetry
  getLiveness: () => requestJson<{ status: string; service: string; environment: string; timestamp: string }>('/health'),
  getReadiness: async (): Promise<ReadinessResponse> => {
    const url = `${getBaseUrl()}/health/ready`;
    const res = await fetch(url, { headers: buildAuthHeaders() });
    if (!res.ok && res.status !== 503) {
      throw new ApiError(res.status, `Readiness probe failed (${res.status})`);
    }
    return (await res.json()) as ReadinessResponse;
  },
  getSystemMetrics: () => requestJson<SystemMetricsResponse>('/health/system'),

  // Auth & API Keys
  login: (username_or_email: string, password: string) =>
    requestJson<TokenPairResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username_or_email, password }),
    }),
  register: (payload: { email: string; username: string; password: string; full_name?: string }) =>
    requestJson<TokenPairResponse>('/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  refreshToken: (refresh_token: string) =>
    requestJson<TokenPairResponse>('/auth/refresh', {
      method: 'POST',
      body: JSON.stringify({ refresh_token }),
    }),
  getMe: () => requestJson<UserResponse>('/auth/me'),
  listApiKeys: () => requestJson<ApiKeyResponse[]>('/auth/api-keys'),
  createApiKey: (payload: { name: string; scopes: string[]; expires_in_days?: number }) =>
    requestJson<ApiKeyCreatedResponse>('/auth/api-keys', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  revokeApiKey: (keyId: string) =>
    requestJson<MessageResponse>(`/auth/api-keys/${keyId}`, { method: 'DELETE' }),

  // Projects
  listProjects: (params?: { page?: number; page_size?: number; search?: string }) => {
    const q = new URLSearchParams();
    if (params?.page) q.set('page', String(params.page));
    if (params?.page_size) q.set('page_size', String(params.page_size));
    if (params?.search) q.set('search', params.search);
    const qs = q.toString();
    return requestJson<PaginatedResponse<ProjectResponse>>(`/projects${qs ? `?${qs}` : ''}`);
  },
  createProject: (payload: {
    name: string;
    description?: string;
    default_language?: string;
    default_model?: string;
  }) =>
    requestJson<ProjectResponse>('/projects', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Media Files
  listFiles: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    media_kind?: string;
    status?: string;
    sha256?: string;
    search?: string;
  }) => {
    const q = new URLSearchParams();
    if (params?.page) q.set('page', String(params.page));
    if (params?.page_size) q.set('page_size', String(params.page_size));
    if (params?.project_id) q.set('project_id', params.project_id);
    if (params?.media_kind) q.set('media_kind', params.media_kind);
    if (params?.status) q.set('status', params.status);
    if (params?.sha256) q.set('sha256', params.sha256);
    if (params?.search) q.set('search', params.search);
    const qs = q.toString();
    return requestJson<PaginatedResponse<MediaFileResponse>>(`/files${qs ? `?${qs}` : ''}`);
  },
  uploadFile: (file: File, projectId?: string): Promise<MediaUploadResponse> => {
    const form = new FormData();
    form.append('file', file);
    if (projectId) form.append('project_id', projectId);
    return requestJson<MediaUploadResponse>('/files/upload', {
      method: 'POST',
      body: form,
    });
  },
  verifyFileIntegrity: (fileId: string) =>
    requestJson<FileIntegrityRecordResponse>(`/files/${fileId}/verify`, { method: 'POST' }),
  extractFileAudio: (fileId: string, overwrite = false) =>
    requestJson<MediaFileResponse>(`/files/${fileId}/extract-audio?overwrite=${overwrite}`, {
      method: 'POST',
    }),
  deleteFile: (fileId: string) =>
    requestJson<MessageResponse>(`/files/${fileId}`, { method: 'DELETE' }),
  getFileDownloadUrl: (fileId: string) => `${getBaseUrl()}/files/${fileId}/download`,

  // Transcription Jobs
  listTranscriptions: (params?: {
    page?: number;
    page_size?: number;
    project_id?: string;
    media_file_id?: string;
    status?: string;
  }) => {
    const q = new URLSearchParams();
    if (params?.page) q.set('page', String(params.page));
    if (params?.page_size) q.set('page_size', String(params.page_size));
    if (params?.project_id) q.set('project_id', params.project_id);
    if (params?.media_file_id) q.set('media_file_id', params.media_file_id);
    if (params?.status) q.set('status', params.status);
    const qs = q.toString();
    return requestJson<PaginatedResponse<TranscriptionJobResponse>>(`/transcriptions${qs ? `?${qs}` : ''}`);
  },
  createTranscription: (payload: {
    media_file_id: string;
    project_id?: string;
    model_id?: string;
    language_mode?: string;
    initial_prompt?: string;
    word_timestamps_enabled?: boolean;
    vad_enabled?: boolean;
    condition_on_previous_text?: boolean;
    idempotency_key?: string;
  }) => {
    const idempotencyKey = payload.idempotency_key || crypto.randomUUID();
    return requestJson<TranscriptionJobResponse>('/transcriptions', {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey },
      body: JSON.stringify({ ...payload, idempotency_key: idempotencyKey }),
    });
  },
  getTranscriptionDetail: (jobId: string) =>
    requestJson<TranscriptionJobDetailResponse>(`/transcriptions/${jobId}`),
  cancelTranscription: (jobId: string) =>
    requestJson<TranscriptionJobResponse>(`/transcriptions/${jobId}/cancel`, { method: 'POST' }),
  retryTranscription: (jobId: string) =>
    requestJson<TranscriptionJobResponse>(`/transcriptions/${jobId}/retry`, { method: 'POST' }),

  // Segments, Overlays & Revisions
  listSegmentsForResult: (resultId: string, page = 1, pageSize = 200) =>
    requestJson<PaginatedResponse<TranscriptSegmentResponse>>(
      `/segments/by-result/${resultId}?page=${page}&page_size=${pageSize}`,
    ),
  updateSegment: (
    segmentId: string,
    payload: {
      text?: string;
      start_sec?: number;
      end_sec?: number;
      summary?: string;
    },
  ) =>
    requestJson<TranscriptSegmentResponse>(`/segments/${segmentId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  listOverlaysForResult: (resultId: string) =>
    requestJson<TextOverlayResponse[]>(`/segments/overlays/by-result/${resultId}`),
  createOverlay: (payload: {
    result_id: string;
    overlay_type: string;
    text: string;
    start_sec: number;
    end_sec: number;
    track_index?: number;
    is_enabled?: boolean;
    style_json?: Record<string, unknown>;
  }) =>
    requestJson<TextOverlayResponse>('/segments/overlays', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateOverlay: (
    overlayId: string,
    payload: {
      text?: string;
      start_sec?: number;
      end_sec?: number;
      track_index?: number;
      is_enabled?: boolean;
      style_json?: Record<string, unknown>;
    },
  ) =>
    requestJson<TextOverlayResponse>(`/segments/overlays/${overlayId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteOverlay: (overlayId: string) =>
    requestJson<MessageResponse>(`/segments/overlays/${overlayId}`, { method: 'DELETE' }),
  listRevisionsForResult: (resultId: string) =>
    requestJson<TimelineRevisionResponse[]>(`/segments/revisions/by-result/${resultId}`),

  // Exports
  createExport: (payload: {
    result_id: string;
    format: ExportFormat;
    options_json?: Record<string, unknown>;
  }) =>
    requestJson<ExportRecordResponse>('/exports', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listExportsForResult: (resultId: string) =>
    requestJson<ExportRecordResponse[]>(`/exports/by-result/${resultId}`),
  getExportDownloadUrl: (exportId: string) => `${getBaseUrl()}/exports/${exportId}/download`,

  // Authenticated blob download (for audio/video player or exports when using Bearer/API Key)
  fetchProtectedBlobUrl: async (absoluteOrRelativeUrl: string): Promise<string> => {
    const response = await fetchWithAutoRefresh(absoluteOrRelativeUrl);
    if (!response.ok) {
      throw new ApiError(response.status, `Download failed (${response.status})`);
    }
    const blob = await response.blob();
    return URL.createObjectURL(blob);
  },

  // SSE subscription using fetch stream (supports Authorization / X-API-Key headers & auto JWT refresh)
  subscribeJobEvents: (
    jobId: string,
    onEvent: (payload: {
      job_id: string;
      status: string;
      stage: string;
      progress_pct: number;
      message?: string | null;
      error_message?: string | null;
      timestamp: string;
    }) => void,
    onError?: (err: Error) => void,
  ): (() => void) => {
    const controller = new AbortController();
    const url = `${getBaseUrl()}/transcriptions/${jobId}/events`;

    void (async () => {
      try {
        const res = await fetchWithAutoRefresh(
          url,
          { signal: controller.signal },
          { Accept: 'text/event-stream' },
        );
        if (!res.ok || !res.body) {
          throw new Error(`SSE stream failed (${res.status})`);
        }
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split('\n\n');
          buffer = frames.pop() ?? '';
          for (const frame of frames) {
            const dataLines = frame
              .split('\n')
              .filter((line) => line.startsWith('data:'))
              .map((line) => line.slice(5).trim());
            if (dataLines.length > 0) {
              const raw = dataLines.join('\n');
              try {
                onEvent(JSON.parse(raw));
              } catch {
                // ignore malformed keepalive payload
              }
            }
          }
        }
      } catch (err) {
        if (!controller.signal.aborted && onError) {
          onError(err instanceof Error ? err : new Error(String(err)));
        }
      }
    })();

    return () => controller.abort();
  },
};
