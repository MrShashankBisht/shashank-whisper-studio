import React, { useEffect, useState } from 'react';
import { Save, User } from 'lucide-react';
import { useStudioData } from '../hooks/useStudioData';
import { DEFAULT_STUDIO_SETTINGS } from '../services/api';
import type { LanguageMode, SimpleUserInfo, StudioSettings } from '../types/api';

const ALLOWED_MODELS = [
  'mlx-community/whisper-large-v3-turbo',
  'mlx-community/whisper-large-v3',
  'mlx-community/whisper-medium',
  'mlx-community/whisper-small',
];

export const SettingsPage: React.FC = () => {
  const { settings, updateSettings, simpleUser, updateSimpleUser } = useStudioData();
  const [draft, setDraft] = useState<StudioSettings>(settings);
  const [savedBanner, setSavedBanner] = useState(false);

  const [userDraft, setUserDraft] = useState<SimpleUserInfo>(simpleUser);
  const [userSavedBanner, setUserSavedBanner] = useState(false);

  useEffect(() => {
    setDraft(settings);
  }, [settings]);

  useEffect(() => {
    setUserDraft(simpleUser);
  }, [simpleUser]);

  const handleSaveSettings = (e: React.FormEvent) => {
    e.preventDefault();
    updateSettings(draft);
    setSavedBanner(true);
    window.setTimeout(() => setSavedBanner(false), 2500);
  };

  const handleSaveUserInfo = async (e: React.FormEvent) => {
    e.preventDefault();
    await updateSimpleUser(userDraft);
    setUserSavedBanner(true);
    window.setTimeout(() => setUserSavedBanner(false), 2500);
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

      {/* Simple User Info (Auth-Free) */}
      <form onSubmit={(e) => void handleSaveUserInfo(e)} className="studio-panel p-5 space-y-4">
        <div className="flex items-center gap-2">
          <User className="h-4 w-4 text-sky-400" />
          <div>
            <h2 className="text-sm font-semibold text-slate-100">Simple User Info (Optional)</h2>
            <p className="text-xs text-slate-400">
              Sent as X-User-Id, X-User-Name, and X-User-Email headers. Leave blank to use the default local user.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1">User ID</label>
            <input
              type="text"
              value={userDraft.userId ?? ''}
              onChange={(e) => setUserDraft({ ...userDraft, userId: e.target.value })}
              placeholder="Optional UUID or string"
              className="studio-input w-full font-mono text-xs"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1">Username</label>
            <input
              type="text"
              value={userDraft.username ?? ''}
              onChange={(e) => setUserDraft({ ...userDraft, username: e.target.value })}
              placeholder="default"
              className="studio-input w-full text-xs"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1">Email</label>
            <input
              type="email"
              value={userDraft.email ?? ''}
              onChange={(e) => setUserDraft({ ...userDraft, email: e.target.value })}
              placeholder="local@whisper.studio"
              className="studio-input w-full text-xs"
            />
          </div>
        </div>

        <div className="flex items-center justify-end gap-3">
          {userSavedBanner && (
            <span className="text-xs font-medium text-emerald-400">User info updated</span>
          )}
          <button type="submit" className="studio-btn-primary text-xs">
            <Save className="h-3.5 w-3.5" />
            Save User Info
          </button>
        </div>
      </form>
    </div>
  );
};
