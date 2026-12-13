import React, { useEffect, useState } from 'react';
import {
  Check,
  Copy,
  KeyRound,
  Plus,
  Save,
  Shield,
  Trash2,
} from 'lucide-react';
import { useStudioData } from '../hooks/useStudioData';
import { apiClient, DEFAULT_STUDIO_SETTINGS } from '../services/api';
import type { ApiKeyCreatedResponse, ApiKeyResponse, LanguageMode, StudioSettings } from '../types/api';
import { formatTimestamp } from '../utils/format';

const ALLOWED_MODELS = [
  'mlx-community/whisper-large-v3-turbo',
  'mlx-community/whisper-large-v3',
  'mlx-community/whisper-medium',
  'mlx-community/whisper-small',
];

export const SettingsPage: React.FC = () => {
  const { settings, updateSettings, isSampleMode, isAuthenticated, setAuthModalOpen } = useStudioData();
  const [draft, setDraft] = useState<StudioSettings>(settings);
  const [savedBanner, setSavedBanner] = useState(false);

  const [apiKeys, setApiKeys] = useState<ApiKeyResponse[]>([]);
  const [newKeyName, setNewKeyName] = useState('');
  const [newKeyExpiry, setNewKeyExpiry] = useState<number>(90);
  const [createdSecret, setCreatedSecret] = useState<ApiKeyCreatedResponse | null>(null);
  const [copiedSecret, setCopiedSecret] = useState(false);
  const [keyError, setKeyError] = useState<string | null>(null);

  useEffect(() => {
    setDraft(settings);
  }, [settings]);

  useEffect(() => {
    if (isSampleMode || !isAuthenticated) {
      setApiKeys([]);
      return;
    }
    void apiClient.listApiKeys().then(setApiKeys).catch(() => setApiKeys([]));
  }, [isSampleMode, isAuthenticated]);

  const handleSaveSettings = (e: React.FormEvent) => {
    e.preventDefault();
    updateSettings(draft);
    setSavedBanner(true);
    window.setTimeout(() => setSavedBanner(false), 2500);
  };

  const handleCreateKey = async (e: React.FormEvent) => {
    e.preventDefault();
    setKeyError(null);
    if (isSampleMode || !isAuthenticated) {
      setAuthModalOpen(true);
      setKeyError('Sign in to the backend API to issue HMAC-hashed API keys.');
      return;
    }
    if (!newKeyName.trim()) return;
    try {
      const created = await apiClient.createApiKey({
        name: newKeyName.trim(),
        scopes: ['read', 'write'],
        expires_in_days: newKeyExpiry > 0 ? newKeyExpiry : undefined,
      });
      setCreatedSecret(created);
      setNewKeyName('');
      const refreshed = await apiClient.listApiKeys();
      setApiKeys(refreshed);
    } catch (err) {
      setKeyError(err instanceof Error ? err.message : 'Failed to create API key.');
    }
  };

  const handleRevokeKey = async (keyId: string) => {
    if (isSampleMode || !isAuthenticated) return;
    try {
      await apiClient.revokeApiKey(keyId);
      setApiKeys((prev) => prev.filter((k) => k.id !== keyId));
    } catch (err) {
      setKeyError(err instanceof Error ? err.message : 'Failed to revoke key.');
    }
  };

  const copySecret = async (val: string) => {
    try {
      await navigator.clipboard.writeText(val);
      setCopiedSecret(true);
      window.setTimeout(() => setCopiedSecret(false), 1500);
    } catch {
      // ignore
    }
  };

  return (
    <div className="space-y-6 max-w-5xl">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-slate-100">Studio Settings & API Keys</h1>
        <p className="text-sm text-slate-400">
          Configure default MLX Whisper models, queue/worker safety limits, retention policy, logging level, and API keys.
        </p>
      </div>

      <form onSubmit={handleSaveSettings} className="space-y-6">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          {/* Model & Language Defaults */}
          <div className="studio-panel p-5 space-y-4">
            <h2 className="text-sm font-semibold text-slate-100">Model & Language Defaults</h2>

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">Default MLX Whisper Model</label>
              <select
                value={draft.defaultModel}
                onChange={(e) => setDraft({ ...draft, defaultModel: e.target.value })}
                className="studio-input w-full font-mono text-xs"
              >
                {ALLOWED_MODELS.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">Default Language Mode</label>
              <select
                value={draft.defaultLanguage}
                onChange={(e) => setDraft({ ...draft, defaultLanguage: e.target.value as LanguageMode })}
                className="studio-input w-full"
              >
                <option value="auto">Auto-Detect</option>
                <option value="en">English (en)</option>
                <option value="hi">Hindi (hi)</option>
                <option value="hinglish">Hinglish (Mixed HI/EN)</option>
              </select>
            </div>

            <div className="space-y-2 pt-1 text-xs">
              <label className="flex items-center justify-between rounded-lg border border-[#232A3B] bg-[#0D1018] p-3 cursor-pointer">
                <span>Enable Word-Level Timestamps (`word_timestamps=True`)</span>
                <input
                  type="checkbox"
                  checked={draft.wordTimestampsEnabled}
                  onChange={(e) => setDraft({ ...draft, wordTimestampsEnabled: e.target.checked })}
                  className="accent-sky-400"
                />
              </label>
              <label className="flex items-center justify-between rounded-lg border border-[#232A3B] bg-[#0D1018] p-3 cursor-pointer">
                <span>Enable WebRTC VAD Silence Filtering</span>
                <input
                  type="checkbox"
                  checked={draft.vadEnabled}
                  onChange={(e) => setDraft({ ...draft, vadEnabled: e.target.checked })}
                  className="accent-sky-400"
                />
              </label>
              <label className="flex items-center justify-between rounded-lg border border-[#232A3B] bg-[#0D1018] p-3 cursor-pointer">
                <span>Condition on Previous Text (anti-hallucination off by default)</span>
                <input
                  type="checkbox"
                  checked={draft.conditionOnPreviousText}
                  onChange={(e) => setDraft({ ...draft, conditionOnPreviousText: e.target.checked })}
                  className="accent-sky-400"
                />
              </label>
            </div>
          </div>

          {/* Inference, Queue, Storage, Retention & Logging */}
          <div className="studio-panel p-5 space-y-4">
            <h2 className="text-sm font-semibold text-slate-100">Queue, Storage, Retention & Logging</h2>

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">Backend API Base URL</label>
              <input
                type="text"
                value={draft.apiBaseUrl}
                onChange={(e) => setDraft({ ...draft, apiBaseUrl: e.target.value })}
                className="studio-input w-full font-mono text-xs"
              />
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Celery Pool</label>
                <input
                  type="text"
                  value={draft.celeryWorkerPool}
                  onChange={(e) => setDraft({ ...draft, celeryWorkerPool: e.target.value })}
                  className="studio-input w-full font-mono text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Concurrency</label>
                <input
                  type="number"
                  min={1}
                  max={4}
                  value={draft.celeryConcurrency}
                  onChange={(e) => setDraft({ ...draft, celeryConcurrency: Number(e.target.value) })}
                  className="studio-input w-full font-mono text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Stale Timeout (s)</label>
                <input
                  type="number"
                  min={60}
                  value={draft.staleJobTimeoutSec}
                  onChange={(e) => setDraft({ ...draft, staleJobTimeoutSec: Number(e.target.value) })}
                  className="studio-input w-full font-mono text-xs"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Max Upload (MB)</label>
                <input
                  type="number"
                  min={16}
                  value={draft.maxUploadSizeMb}
                  onChange={(e) => setDraft({ ...draft, maxUploadSizeMb: Number(e.target.value) })}
                  className="studio-input w-full font-mono text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Temp Retention (Hours)
                </label>
                <input
                  type="number"
                  min={1}
                  value={draft.tempRetentionHours}
                  onChange={(e) => setDraft({ ...draft, tempRetentionHours: Number(e.target.value) })}
                  className="studio-input w-full font-mono text-xs"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Storage Root Path</label>
                <input
                  type="text"
                  value={draft.storageRoot}
                  onChange={(e) => setDraft({ ...draft, storageRoot: e.target.value })}
                  className="studio-input w-full font-mono text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Logging Level</label>
                <select
                  value={draft.logLevel}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      logLevel: e.target.value as StudioSettings['logLevel'],
                    })
                  }
                  className="studio-input w-full font-mono text-xs"
                >
                  <option value="DEBUG">DEBUG</option>
                  <option value="INFO">INFO</option>
                  <option value="WARNING">WARNING</option>
                  <option value="ERROR">ERROR</option>
                </select>
              </div>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-between">
          <button
            type="button"
            onClick={() => setDraft(DEFAULT_STUDIO_SETTINGS)}
            className="studio-btn-secondary text-xs"
          >
            Reset Defaults
          </button>
          <div className="flex items-center gap-3">
            {savedBanner && (
              <span className="text-xs font-medium text-emerald-400">Settings saved locally</span>
            )}
            <button type="submit" className="studio-btn-primary text-xs">
              <Save className="h-3.5 w-3.5" />
              Save Configuration
            </button>
          </div>
        </div>
      </form>

      {/* API Key Management */}
      <div className="studio-panel p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-sky-400" />
            <div>
              <h2 className="text-sm font-semibold text-slate-100">API Key Management (`ws_live_...`)</h2>
              <p className="text-xs text-slate-400">
                Issue HMAC-hashed API keys for CLI scripts, mobile clients, or automation integrations.
              </p>
            </div>
          </div>
          {!isAuthenticated && (
            <button
              type="button"
              onClick={() => setAuthModalOpen(true)}
              className="studio-btn-secondary text-xs"
            >
              <Shield className="h-3.5 w-3.5 text-sky-400" />
              Sign In to Manage Keys
            </button>
          )}
        </div>

        {keyError && (
          <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">
            {keyError}
          </div>
        )}

        {createdSecret && (
          <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-4 space-y-2">
            <div className="text-xs font-semibold text-emerald-300">
              API Key Created — Copy Now (shown only once):
            </div>
            <div className="flex items-center justify-between gap-2 rounded-lg bg-[#090B10] border border-[#232A3B] px-3 py-2">
              <code className="font-mono text-xs text-slate-100 break-all">{createdSecret.raw_key}</code>
              <button
                type="button"
                onClick={() => void copySecret(createdSecret.raw_key)}
                className="studio-btn-secondary py-1 px-2 text-xs shrink-0"
              >
                {copiedSecret ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                {copiedSecret ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        )}

        <form onSubmit={handleCreateKey} className="flex flex-wrap gap-3">
          <input
            type="text"
            value={newKeyName}
            onChange={(e) => setNewKeyName(e.target.value)}
            placeholder="Key label (e.g., macos-cli-automation)"
            className="studio-input flex-1 min-w-[220px] text-xs"
          />
          <input
            type="number"
            min={1}
            max={3650}
            value={newKeyExpiry}
            onChange={(e) => setNewKeyExpiry(Number(e.target.value))}
            className="studio-input w-28 font-mono text-xs"
            title="Expires in days"
          />
          <button type="submit" className="studio-btn-primary text-xs">
            <Plus className="h-3.5 w-3.5" />
            Issue API Key
          </button>
        </form>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#0D1018] text-slate-400 uppercase tracking-wider text-[10px]">
              <tr>
                <th className="px-4 py-2.5">Name</th>
                <th className="px-4 py-2.5">Prefix</th>
                <th className="px-4 py-2.5">Scopes</th>
                <th className="px-4 py-2.5">Created</th>
                <th className="px-4 py-2.5">Expires</th>
                <th className="px-4 py-2.5 text-right">Revoke</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#1E2536]">
              {apiKeys.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-slate-500">
                    {isAuthenticated ? 'No active API keys issued yet.' : 'Connect and authenticate to view API keys.'}
                  </td>
                </tr>
              ) : (
                apiKeys.map((k) => (
                  <tr key={k.id}>
                    <td className="px-4 py-2.5 font-medium text-slate-200">{k.name}</td>
                    <td className="px-4 py-2.5 font-mono text-sky-300">{k.key_prefix}•••</td>
                    <td className="px-4 py-2.5 font-mono text-slate-400">{k.scopes.join(', ')}</td>
                    <td className="px-4 py-2.5 text-slate-400">{formatTimestamp(k.created_at)}</td>
                    <td className="px-4 py-2.5 text-slate-400">{formatTimestamp(k.expires_at)}</td>
                    <td className="px-4 py-2.5 text-right">
                      <button
                        type="button"
                        onClick={() => void handleRevokeKey(k.id)}
                        className="rounded p-1.5 text-red-400 hover:bg-red-500/15"
                        title="Revoke key"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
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
