import React, { useState } from 'react';
import { api, jsonReq } from '../api';
import type { Me } from '../types';

type AuthResp =
  | Me
  | {
      verification_required: true;
      email: string;
      email_sent: boolean;
      dev_code?: string | null;
    };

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
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [otpStep, setOtpStep] = useState(false);
  const [otpCode, setOtpCode] = useState('');
  const [infoMsg, setInfoMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    setInfoMsg('');
    try {
      const res = await api<AuthResp>(
        loginMode ? '/auth/login' : '/auth/register',
        jsonReq(loginMode ? { email, password } : { full_name: fullName, email, password }),
      );
      if ('verification_required' in res && res.verification_required) {
        setOtpStep(true);
        setInfoMsg(
          res.dev_code
            ? `Test mode (Resend email not configured): your verification code is ${res.dev_code}`
            : `We sent a 6-digit verification code to ${res.email}.`,
        );
        return;
      }
      setPassword('');
      onAuth(res as Me);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed');
    } finally {
      setBusy(false);
    }
  }

  async function verifyOtp(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const me = await api<Me>('/auth/verify-email', jsonReq({ email, code: otpCode }));
      setPassword('');
      onAuth(me);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Verification failed');
    } finally {
      setBusy(false);
    }
  }

  async function resendOtp() {
    setBusy(true);
    setError('');
    try {
      const res = await api<{ email_sent: boolean; dev_code?: string | null }>('/auth/resend-code', jsonReq({ email }));
      setInfoMsg(
        res.dev_code
          ? `Test mode code: ${res.dev_code}`
          : 'A new 6-digit verification code has been sent to your email.',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not resend code');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-wrap card">
      <img src="/voxora-logo.jpg" alt="Voxora" className="auth-logo" />
      <p className="eyebrow">AI Product Ad Studio</p>
      <h1>{otpStep ? 'Verify your email' : loginMode ? 'Sign in to Voxora' : 'Create your studio'}</h1>
      <p>
        {otpStep
          ? `Enter the 6-digit code sent to ${email} to finish creating your account.`
          : 'Turn your real product photos into studio-quality ad videos.'}
      </p>

      {otpStep ? (
        <form onSubmit={verifyOtp}>
          <label>
            6-Digit Verification Code
            <input
              value={otpCode}
              onChange={(e) => setOtpCode(e.target.value)}
              placeholder="123456"
              minLength={6}
              maxLength={6}
              required
            />
          </label>
          {infoMsg && <p style={{ color: '#131b2e', fontSize: 13 }}>{infoMsg}</p>}
          {error && <p style={{ color: '#dc2626', fontSize: 13 }}>{error}</p>}
          <button className="primary" style={{ width: '100%' }} disabled={busy}>
            {busy ? 'Verifying…' : 'Verify & Enter Studio'}
          </button>
          <button type="button" className="text-btn" onClick={resendOtp} disabled={busy} style={{ marginTop: 10 }}>
            Resend verification code
          </button>
        </form>
      ) : (
        <form onSubmit={submit}>
          {!loginMode && (
            <label>
              Full Name
              <input type="text" minLength={2} maxLength={120} value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Your name or store name" required />
            </label>
          )}
          <label>
            Work Email
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@brand.com" required />
          </label>
          <label>
            Password
            <input
              type="password"
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 8 characters"
              required
            />
          </label>
          {error && <p style={{ color: '#dc2626', fontSize: 13 }}>{error}</p>}
          <button className="primary" style={{ width: '100%' }} disabled={busy}>
            {busy ? 'Please wait…' : loginMode ? 'Sign in' : 'Create account'}
          </button>
        </form>
      )}

      {!otpStep && (
        <button className="text-btn" onClick={() => setLoginMode(!loginMode)} style={{ marginTop: 12 }}>
          {loginMode ? 'New to Voxora? Create an account' : 'Already have an account? Sign in'}
        </button>
      )}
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
