import React, { useState } from 'react';
import { KeyRound, Lock, LogIn, UserPlus, X } from 'lucide-react';
import { useStudioData } from '../hooks/useStudioData';

export const AuthModal: React.FC = () => {
  const { authModalOpen, setAuthModalOpen, login, register, setApiKeyCredential, backendReachable } =
    useStudioData();
  const [mode, setMode] = useState<'login' | 'register' | 'apikey'>('login');
  const [usernameOrEmail, setUsernameOrEmail] = useState('');
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!authModalOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      if (mode === 'login') {
        await login(usernameOrEmail, password);
      } else if (mode === 'register') {
        await register({ email, username, password, full_name: fullName || undefined });
      } else {
        await setApiKeyCredential(apiKey);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div className="studio-panel-elevated w-full max-w-md p-6 shadow-panel">
        <div className="flex items-center justify-between border-b border-[#232A3B] pb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-500/15 text-sky-400">
              <Lock className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-100">Connect Whisper Studio</h2>
              <p className="text-xs text-slate-400">
                Backend API:{' '}
                <span className={backendReachable ? 'text-emerald-400' : 'text-amber-400'}>
                  {backendReachable ? 'Reachable (:8000)' : 'Offline (start API in Phase 6)'}
                </span>
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setAuthModalOpen(false)}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-[#232A3B] hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 grid grid-cols-3 gap-1 rounded-lg bg-[#0D1018] p-1 border border-[#232A3B]">
          <button
            type="button"
            onClick={() => setMode('login')}
            className={`rounded-md py-1.5 text-xs font-medium transition-colors ${
              mode === 'login' ? 'bg-sky-500 text-slate-950 font-semibold' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => setMode('register')}
            className={`rounded-md py-1.5 text-xs font-medium transition-colors ${
              mode === 'register'
                ? 'bg-sky-500 text-slate-950 font-semibold'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Register
          </button>
          <button
            type="button"
            onClick={() => setMode('apikey')}
            className={`rounded-md py-1.5 text-xs font-medium transition-colors ${
              mode === 'apikey' ? 'bg-sky-500 text-slate-950 font-semibold' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            API Key
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-3.5">
          {mode === 'login' && (
            <>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Username or Email
                </label>
                <input
                  type="text"
                  required
                  value={usernameOrEmail}
                  onChange={(e) => setUsernameOrEmail(e.target.value)}
                  placeholder="admin@whisper.local"
                  className="studio-input w-full"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Password</label>
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="studio-input w-full"
                />
              </div>
            </>
          )}

          {mode === 'register' && (
            <>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Email</label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="user@example.com"
                  className="studio-input w-full"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Username</label>
                  <input
                    type="text"
                    required
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="shashank"
                    className="studio-input w-full"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Full Name</label>
                  <input
                    type="text"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Optional"
                    className="studio-input w-full"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Password (min 8 chars)
                </label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="studio-input w-full"
                />
              </div>
            </>
          )}

          {mode === 'apikey' && (
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">
                Whisper Studio API Key (`X-API-Key`)
              </label>
              <input
                type="password"
                required
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="ws_live_..."
                className="studio-input w-full font-mono text-xs"
              />
            </div>
          )}

          {error && (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setAuthModalOpen(false)}
              className="studio-btn-secondary"
            >
              Cancel
            </button>
            <button type="submit" disabled={submitting} className="studio-btn-primary">
              {mode === 'login' && <LogIn className="h-4 w-4" />}
              {mode === 'register' && <UserPlus className="h-4 w-4" />}
              {mode === 'apikey' && <KeyRound className="h-4 w-4" />}
              {submitting ? 'Authenticating...' : mode === 'register' ? 'Create Account' : 'Connect'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
