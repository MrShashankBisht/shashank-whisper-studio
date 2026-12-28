import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiClient, setSimpleUserInfo } from '../services/api';

describe('apiClient', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    localStorage.clear();
  });

  it('sends simple user headers when simple user info is stored', async () => {
    setSimpleUserInfo({
      userId: '11111111-1111-1111-1111-111111111111',
      username: 'shashank',
      email: 'shashank@example.com',
    });
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ id: '11111111-1111-1111-1111-111111111111', username: 'shashank' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    const me = await apiClient.getMe();
    expect(me.username).toBe('shashank');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const init = fetchMock.mock.calls[0]?.[1];
    const headers = init?.headers as Record<string, string>;
    expect(headers['X-User-Id']).toBe('11111111-1111-1111-1111-111111111111');
    expect(headers['X-User-Name']).toBe('shashank');
    expect(headers['X-User-Email']).toBe('shashank@example.com');
  });

  it('works without any user headers (defaults to backend local user)', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ id: '00000000-0000-0000-0000-000000000001', username: 'default' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    const me = await apiClient.getMe();
    expect(me.username).toBe('default');
    const headers = fetchMock.mock.calls[0]?.[1]?.headers as Record<string, string>;
    expect(headers['Authorization']).toBeUndefined();
    expect(headers['X-API-Key']).toBeUndefined();
  });

  it('includes Idempotency-Key on createTranscription and supports retryTranscription', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
      new Response(JSON.stringify({ id: 'job-1', status: 'queued' }), {
        status: 201,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    const job = await apiClient.createTranscription({
      media_file_id: 'file-1',
      idempotency_key: 'idem-abc-123',
    });
    expect(job.id).toBe('job-1');
    const createHeaders = fetchMock.mock.calls[0]?.[1]?.headers as Record<string, string>;
    expect(createHeaders['Idempotency-Key']).toBe('idem-abc-123');

    await apiClient.retryTranscription('job-1');
    expect(fetchMock.mock.calls[1]?.[0]).toContain('/transcriptions/job-1/retry');
  });

  it('throws ApiError with parsed backend detail on HTTP errors', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Unsupported media extension .exe' }), {
        status: 400,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    await expect(apiClient.getMe()).rejects.toEqual(
      expect.objectContaining<Partial<ApiError>>({
        status: 400,
        detail: 'Unsupported media extension .exe',
      }),
    );
  });
});
