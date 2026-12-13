import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiClient, setStoredTokens } from '../services/api';

describe('apiClient', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    localStorage.clear();
  });

  it('sends Bearer JWT header when access token is stored', async () => {
    setStoredTokens({ accessToken: 'jwt-access-1', refreshToken: 'jwt-refresh-1' });
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ id: 'u1', username: 'shashank' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    const me = await apiClient.getMe();
    expect(me.username).toBe('shashank');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const init = fetchMock.mock.calls[0]?.[1];
    expect((init?.headers as Record<string, string>)['Authorization']).toBe('Bearer jwt-access-1');
  });

  it('automatically refreshes expired access token on 401 and retries request', async () => {
    setStoredTokens({ accessToken: 'expired-jwt', refreshToken: 'valid-refresh' });
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'Token expired' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            access_token: 'fresh-jwt',
            refresh_token: 'fresh-refresh',
            token_type: 'bearer',
            expires_in_sec: 3600,
            user: { id: 'u1', email: 'a@b.com', username: 'u', role: 'user', is_active: true, created_at: '2026-12-13T00:00:00Z' },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ id: 'u1', username: 'refreshed_user' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      );

    const me = await apiClient.getMe();
    expect(me.username).toBe('refreshed_user');
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const retryInit = fetchMock.mock.calls[2]?.[1];
    expect((retryInit?.headers as Record<string, string>)['Authorization']).toBe('Bearer fresh-jwt');
  });

  it('includes Idempotency-Key on createTranscription and supports retryTranscription', async () => {
    setStoredTokens({ apiKey: 'ws_live_testkey' });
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
    expect(createHeaders['X-API-Key']).toBe('ws_live_testkey');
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
