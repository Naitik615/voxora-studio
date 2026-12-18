import React, { useState } from 'react';
import { api, jsonReq } from '../api';
import type { Me } from '../types';

export function AuthView({ onAuth }: { onAuth: (me: Me) => void }) {
  const [loginMode, setLoginMode] = useState(true);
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
    <div className="auth card">
      <p className="eyebrow">Welcome to Voxora</p>
      <h1>{loginMode ? 'Sign in' : 'Create account'}</h1>
      <p>Your products, 3D models, storyboards, and ad renders live here.</p>
      <form onSubmit={submit}>
        <label>
          Email
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <label>
          Password
          <input type="password" minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} required />
        </label>
        {error && <p style={{ color: '#c62828' }}>{error}</p>}
        <button className="primary" disabled={busy}>
          {loginMode ? 'Sign in' : 'Create account'}
        </button>
      </form>
      <button className="text-btn" onClick={() => setLoginMode(!loginMode)} style={{ marginTop: 10 }}>
        {loginMode ? 'New here? Create account' : 'Already registered? Sign in'}
      </button>
    </div>
  );
}
