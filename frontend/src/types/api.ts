export type JobStatus =
  | 'uploaded'
  | 'validated'
  | 'queued'
  | 'processing'
  | 'aligning'
  | 'completed'
  | 'failed'
  | 'cancelled';

export type ExportFormat = 'json' | 'srt' | 'vtt' | 'txt' | 'csv' | 'timeline_json';
export type LanguageMode = 'auto' | 'en' | 'hi' | 'hinglish';
export type OverlayType = 'sentence' | 'word' | 'karaoke' | 'custom';
export type TimingGranularity = 'word' | 'partial' | 'segment';

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface MessageResponse {
  message: string;
  id?: string | null;
}

export interface UserResponse {
  id: string;
  email: string;
  username: string;
  full_name: string | null;
  role: string;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface TokenPairResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in_sec: number;
  user: UserResponse;
}

export interface ApiKeyResponse {
  id: string;
  name: string;
  key_prefix: string;
  scopes: string[];
  last_used_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface ApiKeyCreatedResponse extends ApiKeyResponse {
  raw_key: string;
}

export interface ProjectResponse {
  id: string;
  owner_id: string;
  name: string;
  description: string | null;
  default_language: string;
  default_model: string;
  settings_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface FileIntegrityRecordResponse {
  id: string;
  media_file_id: string;
  checked_by_id: string | null;
  sha256_expected: string;
  sha256_actual: string | null;
  size_expected: number;
  size_actual: number | null;
  verification_status: string;
  details: string | null;
  checked_at: string;
}

export interface MediaFileResponse {
  id: string;
  project_id: string;
  uploaded_by_id: string;
  duplicate_of_id: string | null;
  original_filename: string;
  sanitized_filename: string;
  storage_path: string;
  extracted_audio_path: string | null;
  mime_type: string;
  file_extension: string;
  media_kind: string;
  size_bytes: number;
  sha256_hash: string;
  duration_sec: number | null;
  sample_rate: number | null;
  channels: number | null;
  fps: number | null;
  audio_stream_offset_sec: number;
  status: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface MediaUploadResponse {
  media_file: MediaFileResponse;
  integrity_record: FileIntegrityRecordResponse;
  is_duplicate: boolean;
  duplicate_of_id: string | null;
}

export interface TranscriptWordResponse {
  id: string;
  segment_id: string;
  word_index: number;
  word: string;
  start_sec: number;
  end_sec: number;
  probability: number | null;
  is_edited: boolean;
}

export interface TranscriptSegmentResponse {
  id: string;
  result_id: string;
  speaker_id: string | null;
  segment_index: number;
  start_sec: number;
  end_sec: number;
  text: string;
  original_text: string;
  avg_logprob: number | null;
  no_speech_prob: number | null;
  compression_ratio: number | null;
  is_edited: boolean;
  words: TranscriptWordResponse[];
}

export interface TranscriptionResultSummaryResponse {
  id: string;
  job_id: string;
  media_file_id: string;
  detected_language: string | null;
  full_text: string;
  word_timestamps_enabled: boolean;
  timing_granularity: TimingGranularity | string;
  vad_segments_json: Array<Record<string, unknown>>;
  metrics_json: Record<string, unknown>;
  created_at: string;
}

export interface TranscriptionJobResponse {
  id: string;
  project_id: string;
  media_file_id: string;
  created_by_id: string;
  model_id: string;
  language_mode: string;
  initial_prompt: string | null;
  word_timestamps_enabled: boolean;
  vad_enabled: boolean;
  condition_on_previous_text: boolean;
  status: JobStatus | string;
  stage: string;
  progress_pct: number;
  celery_task_id: string | null;
  idempotency_key: string | null;
  worker_name: string | null;
  attempt_count: number;
  error_message: string | null;
  queued_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  last_heartbeat_at: string | null;
  queue_wait_sec: number | null;
  processing_duration_sec: number | null;
  rtf: number | null;
  peak_rss_mb: number | null;
  mlx_peak_memory_mb: number | null;
  created_at: string;
  updated_at: string;
}

export interface TranscriptionJobDetailResponse extends TranscriptionJobResponse {
  result: TranscriptionResultSummaryResponse | null;
}

export interface TextOverlayResponse {
  id: string;
  result_id: string;
  project_id: string;
  overlay_type: OverlayType | string;
  text: string;
  start_sec: number;
  end_sec: number;
  track_index: number;
  is_enabled: boolean;
  style_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface TimelineRevisionResponse {
  id: string;
  result_id: string;
  project_id: string;
  created_by_id: string | null;
  parent_revision_id: string | null;
  revision_number: number;
  summary: string;
  snapshot_json: {
    segments?: Array<{
      id: string;
      segment_index: number;
      start_sec: number;
      end_sec: number;
      text: string;
      is_edited: boolean;
    }>;
    overlays?: Array<{
      id: string;
      overlay_type: string;
      text: string;
      start_sec: number;
      end_sec: number;
      track_index: number;
      is_enabled: boolean;
    }>;
  };
  created_at: string;
}

export interface ExportRecordResponse {
  id: string;
  result_id: string;
  project_id: string;
  created_by_id: string | null;
  format: ExportFormat | string;
  schema_version: string;
  storage_path: string;
  file_size_bytes: number;
  sha256_hash: string;
  options_json: Record<string, unknown>;
  created_at: string;
}

export interface WorkerMetricItem {
  worker_name: string;
  status: string;
  pool_type: string;
  concurrency: number;
  loaded_model_id: string | null;
  device: string;
  rss_mb: number | null;
  cpu_percent: number | null;
  current_job_id: string | null;
  last_heartbeat_at: string;
}

export interface SystemMetricsResponse {
  timestamp: string;
  host: {
    cpu_percent: number | 'Unavailable';
    cpu_count_logical: number | 'Unavailable';
    memory_total_mb: number | 'Unavailable';
    memory_available_mb: number | 'Unavailable';
    memory_used_percent: number | 'Unavailable';
    gpu_utilization_percent: number | 'Unavailable';
    gpu_temperature_c: number | 'Unavailable';
  };
  api_process: {
    pid: number | 'Unavailable';
    rss_mb: number | 'Unavailable';
  };
  storage: {
    path: string;
    total_gb: number | 'Unavailable';
    used_gb: number | 'Unavailable';
    free_gb: number | 'Unavailable';
  };
  workers: WorkerMetricItem[];
}

export interface ReadinessResponse {
  status: 'ready' | 'degraded' | string;
  timestamp: string;
  checks: {
    postgres: { status: string; detail?: string };
    redis: { status: string; detail?: string };
    storage: { status: string; root?: string; detail?: string };
    workers: {
      online: number;
      details?: Array<{
        worker_name: string;
        status: string;
        pool_type: string;
        concurrency: number;
        loaded_model_id: string | null;
        last_heartbeat_at: string;
      }>;
      error?: string;
    };
  };
}

export interface StudioSettings {
  apiBaseUrl: string;
  defaultModel: string;
  defaultLanguage: LanguageMode;
  wordTimestampsEnabled: boolean;
  vadEnabled: boolean;
  conditionOnPreviousText: boolean;
  celeryWorkerPool: string;
  celeryConcurrency: number;
  staleJobTimeoutSec: number;
  storageRoot: string;
  maxUploadSizeMb: number;
  tempRetentionHours: number;
  logLevel: 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR';
}

export type AppPageId =
  | 'overview'
  | 'files'
  | 'requests'
  | 'detail'
  | 'timeline'
  | 'monitoring'
  | 'settings';
