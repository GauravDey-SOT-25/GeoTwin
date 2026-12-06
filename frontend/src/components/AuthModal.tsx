import { useState, type FormEvent } from 'react';
import { Lock, LogIn, Shield, UserPlus } from 'lucide-react';

import { api } from '../api/client';
import type { UserInfo } from '../types/geospatial';

interface AuthModalProps {
  onAuthenticated: (user: UserInfo, token: string) => void;
  sessionNotice?: string | null;
}

const DEV_DEMO_PASSWORD = import.meta.env.DEV
  ? ((import.meta.env.VITE_DEV_DEMO_PASSWORD as string | undefined) || 'GeoTwin!Local2026')
  : '';

export function AuthModal({ onAuthenticated, sessionNotice }: AuthModalProps) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [organization, setOrganization] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res =
        mode === 'login'
          ? await api.login(email.trim(), password)
          : await api.register({
              email: email.trim(),
              password,
              full_name: fullName.trim() || email.split('@')[0],
              organization: organization.trim() || undefined,
            });
      onAuthenticated(res.user, res.access_token);
    } catch (err: any) {
      setError(err.message || 'Authentication failed');
    } finally {
      setBusy(false);
    }
  }

  async function handleDevQuickSignIn(devEmail: string) {
    if (!import.meta.env.DEV || !DEV_DEMO_PASSWORD) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.login(devEmail, DEV_DEMO_PASSWORD);
      onAuthenticated(res.user, res.access_token);
    } catch (err: any) {
      setError(err.message || 'Quick sign-in failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 9999,
        background: 'radial-gradient(circle at top, #0f172a 0%, #020617 75%)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 20,
      }}
    >
      <div
        className="card"
        style={{
          width: '100%',
          maxWidth: 420,
          padding: 24,
          background: 'rgba(15, 23, 42, 0.96)',
          border: '1px solid rgba(56, 189, 248, 0.25)',
          boxShadow: '0 24px 64px rgba(0,0,0,0.65)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 14 }}>
          <div
            style={{
              width: 36,
              height: 36,
              borderRadius: 10,
              background: 'rgba(56, 189, 248, 0.16)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#38bdf8',
            }}
          >
            <Shield size={18} />
          </div>
          <div>
            <div style={{ fontSize: 16, fontWeight: 700, color: '#f8fafc' }}>
              GeoTwin 3D Geospatial Platform
            </div>
            <div style={{ fontSize: 11, color: '#94a3b8' }}>
              Authenticated Workspace &amp; Role-Based Access Control
            </div>
          </div>
        </div>

        {sessionNotice && (
          <div
            style={{
              marginBottom: 12,
              padding: '8px 10px',
              borderRadius: 6,
              background: 'rgba(245, 158, 11, 0.14)',
              border: '1px solid rgba(245, 158, 11, 0.35)',
              color: '#fcd34d',
              fontSize: 12,
            }}
          >
            {sessionNotice}
          </div>
        )}

        <div className="field-row" style={{ marginBottom: 14 }}>
          <button
            type="button"
            className={`btn ${mode === 'login' ? 'btn-primary' : ''}`}
            style={{ flex: 1 }}
            onClick={() => {
              setMode('login');
              setError(null);
            }}
          >
            <LogIn size={13} /> Sign In
          </button>
          <button
            type="button"
            className={`btn ${mode === 'register' ? 'btn-primary' : ''}`}
            style={{ flex: 1 }}
            onClick={() => {
              setMode('register');
              setError(null);
            }}
          >
            <UserPlus size={13} /> Register
          </button>
        </div>

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {mode === 'register' && (
            <>
              <input
                className="input"
                type="text"
                placeholder="Full Name"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                required
              />
              <input
                className="input"
                type="text"
                placeholder="Organization (optional)"
                value={organization}
                onChange={(e) => setOrganization(e.target.value)}
              />
            </>
          )}
          <input
            className="input"
            type="email"
            placeholder="Email address"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
          <input
            className="input"
            type="password"
            placeholder={mode === 'register' ? 'Password (min 8 chars)' : 'Password'}
            minLength={mode === 'register' ? 8 : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />

          {error && (
            <div style={{ fontSize: 12, color: '#fda4af', padding: '6px 8px', background: 'rgba(244, 63, 94, 0.14)', borderRadius: 6 }}>
              {error}
            </div>
          )}

          <button type="submit" className="btn btn-primary" disabled={busy} style={{ width: '100%' }}>
            <Lock size={13} /> {busy ? 'Authenticating...' : mode === 'login' ? 'Sign In to Workspace' : 'Create Analyst Account'}
          </button>
        </form>

        {import.meta.env.DEV && (
          <div style={{ marginTop: 16, paddingTop: 12, borderTop: '1px solid rgba(148, 163, 184, 0.2)' }}>
            <div style={{ fontSize: 11, color: '#94a3b8', marginBottom: 8 }}>
              Local Development Accounts (dev-only)
            </div>
            <div className="field-row">
              <button
                type="button"
                className="btn"
                style={{ flex: 1, fontSize: 11 }}
                disabled={busy}
                onClick={() => handleDevQuickSignIn('analyst@geotwin.local')}
              >
                Dev Analyst
              </button>
              <button
                type="button"
                className="btn"
                style={{ flex: 1, fontSize: 11 }}
                disabled={busy}
                onClick={() => handleDevQuickSignIn('admin@geotwin.local')}
              >
                Dev Admin
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
