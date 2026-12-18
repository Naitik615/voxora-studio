import React, { useState } from 'react';
import { api, jsonReq } from '../api';
import type { Me } from '../types';

export function AuthView({
  onAuth,
  initialRegister = false,
  onBack,
}: {
  onAuth: (me: Me) => void;
  initialRegister?: boolean;
  onBack?: () => void;
}) {
  const [loginMode, setLoginMode] = useState(!initialRegister);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const me = await api<Me>(loginMode ? '/auth/login' : '/auth/register', jsonReq({ email, password }));
      setPassword('');
      onAuth(me);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-wrap card">
      <img src="/voxora-logo.jpg" alt="Voxora" className="auth-logo" />
      <p className="eyebrow">AI Product Ad Studio</p>
      <h1>{loginMode ? 'Sign in to Voxora' : 'Create your studio'}</h1>
      <p>Turn real product scans into truth-grounded 3D models and commercial ad videos.</p>
      <form onSubmit={submit}>
        <label>
          Work Email
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@brand.com" required />
        </label>
        <label>
          Password
          <input type="password" minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Minimum 8 characters" required />
        </label>
        {error && <p style={{ color: '#dc2626', fontSize: 13 }}>{error}</p>}
        <button className="primary" style={{ width: '100%' }} disabled={busy}>
          {busy ? 'Please wait…' : loginMode ? 'Sign in' : 'Create account'}
        </button>
      </form>
      <button className="text-btn" onClick={() => setLoginMode(!loginMode)} style={{ marginTop: 12 }}>
        {loginMode ? 'New to Voxora? Create an account' : 'Already have an account? Sign in'}
      </button>
      {onBack && (
        <div>
          <button className="text-btn" onClick={onBack} style={{ marginTop: 4, fontSize: 13 }}>
            ← Back to overview
          </button>
        </div>
      )}
    </div>
  );
}
