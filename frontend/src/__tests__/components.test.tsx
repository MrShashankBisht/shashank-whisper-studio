import '@testing-library/jest-dom/vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { StatusBadge } from '../components/StatusBadge';
import { MonitoringPage } from '../pages/MonitoringPage';
import { RequestsPage } from '../pages/RequestsPage';
import { apiClient, DEFAULT_STUDIO_SETTINGS } from '../services/api';
import {
  OFFLINE_READINESS,
  SAMPLE_FILES,
  SAMPLE_JOBS,
  SAMPLE_PROJECT,
  UNAVAILABLE_SYSTEM_METRICS,
} from '../services/demoData';

const mockUseStudioData = vi.fn();

vi.mock('../hooks/useStudioData', () => ({
  useStudioData: () => mockUseStudioData(),
}));

describe('Whisper Studio UI components', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('StatusBadge renders normalized label', () => {
    render(<StatusBadge status="stale_recovered" />);
    expect(screen.getByText('stale recovered')).toBeInTheDocument();
  });

  it('MonitoringPage explicitly renders Unavailable for unmeasurable GPU metrics instead of fabricating values', () => {
    mockUseStudioData.mockReturnValue({
      readiness: OFFLINE_READINESS,
      systemMetrics: UNAVAILABLE_SYSTEM_METRICS,
      backendReachable: false,
      jobs: SAMPLE_JOBS,
      refreshTelemetry: vi.fn(),
    });

    render(<MonitoringPage />);
    expect(screen.getByText('System & MLX Monitoring')).toBeInTheDocument();
    expect(screen.getAllByText('Unavailable').length).toBeGreaterThanOrEqual(6);
    expect(screen.getByText(/FastAPI Backend Offline/i)).toBeInTheDocument();
  });

  it('RequestsPage renders Retry action for failed/cancelled jobs and Cancel action for queued jobs', async () => {
    const retrySpy = vi.spyOn(apiClient, 'retryTranscription').mockResolvedValue({
      ...SAMPLE_JOBS[0],
      status: 'queued',
    });
    const refreshAll = vi.fn().mockResolvedValue(undefined);

    const mixedJobs = [
      { ...SAMPLE_JOBS[0], id: 'job-failed-1', status: 'failed', stage: 'stale_recovered', error_message: 'Worker restarted' },
      { ...SAMPLE_JOBS[1], id: 'job-queued-1', status: 'queued', stage: 'queued', progress_pct: 0 },
    ];

    mockUseStudioData.mockReturnValue({
      files: SAMPLE_FILES,
      jobs: mixedJobs,
      activeProjectId: SAMPLE_PROJECT.id,
      isSampleMode: false,
      isAuthenticated: true,
      settings: DEFAULT_STUDIO_SETTINGS,
      refreshAll,
      openJobDetail: vi.fn(),
      openTimelineEditor: vi.fn(),
      pendingJobFileId: null,
      clearPendingJobFileId: vi.fn(),
      setAuthModalOpen: vi.fn(),
    });

    vi.spyOn(apiClient, 'subscribeJobEvents').mockReturnValue(() => undefined);

    render(<RequestsPage />);
    const retryBtn = screen.getByTitle('Retry job');
    const cancelBtn = screen.getByTitle('Cancel job');
    expect(retryBtn).toBeInTheDocument();
    expect(cancelBtn).toBeInTheDocument();

    fireEvent.click(retryBtn);
    await waitFor(() => expect(retrySpy).toHaveBeenCalledWith('job-failed-1'));
    expect(refreshAll).toHaveBeenCalled();
  });
});
