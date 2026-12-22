import React, { useEffect, useRef, useState } from 'react';
import QRCode from 'qrcode';
import { api, apiUrl } from '../api';
import { ModelViewer } from './ModelViewer';

type ChatMsg = { role: 'user' | 'assistant'; content: string };

type BuilderState = {
  history: ChatMsg[];
  spec: {
    category?: string;
    metal_color?: string;
    center_stone?: { present?: boolean; shape?: string; color?: string; size_mm?: number };
    halo_count?: number;
    side_stone_count?: number;
    materials_summary?: string;
    parts?: unknown[];
  };
  requested_shot: string;
  progress_pct: number;
  has_model: boolean;
};

export function ProductBuilder({
  productId,
  productName,
  onModelUpdated,
  onOpenCapture,
}: {
  productId: string;
  productName: string;
  onModelUpdated: () => void;
  onOpenCapture: (token: string) => void;
}) {
  const [state, setState] = useState<BuilderState | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [qrUrl, setQrUrl] = useState('');
  const [showQr, setShowQr] = useState(true);
  const [captureToken, setCaptureToken] = useState('');
  const [modelVer, setModelVer] = useState(1);
  const [err, setErr] = useState('');
  const lastHistLenRef = useRef<number>(-1);
  const chatEndRef = useRef<HTMLDivElement>(null);

  async function fetchState() {
    const data = await api<BuilderState>(`/products/${productId}/builder`);
    const changed = lastHistLenRef.current !== -1 && data.history.length !== lastHistLenRef.current;
    lastHistLenRef.current = data.history.length;
    setState(data);
    if (changed && data.has_model) {
      setModelVer((v) => v + 1);
      onModelUpdated();
    }
  }

  useEffect(() => {
    lastHistLenRef.current = -1;
    void fetchState();
  }, [productId]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [state?.history.length]);

  useEffect(() => {
    if (!captureToken) return;
    const t = setInterval(() => {
      if (!busy) void fetchState();
    }, 2500);
    return () => clearInterval(t);
  }, [captureToken, productId, busy]);

  async function startQr() {
    const res = await api<{ token: string; capture_path: string }>(`/products/${productId}/capture-session`, {
      method: 'POST',
    });
    const full = `${window.location.origin}${res.capture_path}`;
    setCaptureToken(res.token);
    setQrUrl(await QRCode.toDataURL(full, { width: 150, margin: 1 }));
    setShowQr(true);
  }

  async function sendTurn(file?: File | null, forceShot?: string) {
    setBusy(true);
    setErr('');
    try {
      const form = new FormData();
      if (message.trim()) form.append('message', message.trim());
      if (forceShot !== undefined) form.append('request_shot', forceShot);
      if (file) form.append('file', file);

      const res = await fetch(apiUrl(`/products/${productId}/builder/turn`), {
        method: 'POST',
        credentials: 'include',
        body: form,
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || 'Builder update failed');
      }
      const next: BuilderState = await res.json();
      lastHistLenRef.current = next.history.length;
      setState(next);
      setMessage('');
      if (next.has_model) {
        setModelVer((v) => v + 1);
        onModelUpdated();
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Failed to update 3D builder');
    } finally {
      setBusy(false);
    }
  }

  if (!state) return <div className="hint">Loading live 3D builder…</div>;

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))',
        gap: 18,
        marginTop: 14,
        padding: 16,
        borderRadius: 14,
        background: '#f8fafc',
        border: '1px solid #e2e8f0',
      }}
    >
      {/* LEFT PANEL: Conversational AI + Phone QR Sync */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <strong>AI 3D Studio</strong>
            {busy && <span style={{ fontSize: 12, color: '#b45309', fontWeight: 600 }}>Thinking…</span>}
          </div>
          <span className="tier-pill">{state.progress_pct}%</span>
        </div>

        <div className="progress-wrap">
          <div className="progress-bar" style={{ width: `${state.progress_pct}%` }} />
        </div>

        <div
          style={{
            height: 310,
            overflowY: 'auto',
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
            padding: 12,
            background: '#ffffff',
            borderRadius: 10,
            border: '1px solid #e2e8f0',
          }}
        >
          {state.history.map((m, i) => {
            const isUser = m.role === 'user';
            const display = m.content === '[Sent a new product photo]' ? '📷 Photo sent' : m.content;
            return (
              <div
                key={i}
                style={{
                  alignSelf: isUser ? 'flex-end' : 'flex-start',
                  maxWidth: '86%',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: isUser ? 'flex-end' : 'flex-start',
                  gap: 2,
                }}
              >
                <span style={{ fontSize: 10, fontWeight: 700, color: '#94a3b8', textTransform: 'uppercase', letterSpacing: 0.5 }}>
                  {isUser ? 'You' : 'Voxora AI'}
                </span>
                <div
                  style={{
                    background: isUser ? '#0f172a' : '#f1f5f9',
                    color: isUser ? '#ffffff' : '#0f172a',
                    padding: '8px 12px',
                    borderRadius: isUser ? '12px 12px 2px 12px' : '12px 12px 12px 2px',
                    fontSize: 13,
                    lineHeight: 1.45,
                  }}
                >
                  {display}
                </div>
              </div>
            );
          })}
          <div ref={chatEndRef} />
        </div>

        {state.requested_shot && (
          <div
            style={{
              fontSize: 12,
              padding: '7px 10px',
              borderRadius: 8,
              background: '#fffbeb',
              border: '1px solid #fde68a',
              color: '#92400e',
            }}
          >
            <strong>Next requested shot:</strong> {state.requested_shot}
          </div>
        )}

        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <input
            value={message}
            disabled={busy}
            onChange={(e) => setMessage(e.target.value)}
            placeholder="Chat with AI (e.g. 'make the pearls bigger' or 'request side photo')"
            style={{ flex: 1, marginTop: 0 }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && message.trim() && !busy) void sendTurn(null);
            }}
          />
          <button className="primary" type="button" disabled={busy || !message.trim()} onClick={() => void sendTurn(null)}>
            Send
          </button>
        </div>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <button className="secondary" type="button" onClick={qrUrl ? () => setShowQr((s) => !s) : startQr}>
            {qrUrl ? (showQr ? 'Hide Phone QR' : 'Show Phone QR') : 'Connect Phone Camera (QR)'}
          </button>
          <label className="upload" style={{ margin: 0 }}>
            {busy ? 'Uploading…' : '+ Send Photo'}
            <input
              type="file"
              accept="image/jpeg,image/png"
              disabled={busy}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void sendTurn(f);
                e.target.value = '';
              }}
            />
          </label>
          {captureToken && (
            <button
              className="secondary"
              type="button"
              disabled={busy}
              onClick={() => void sendTurn(null, state.requested_shot || 'Close-up of the next detail or side angle')}
            >
              Wake Phone Camera
            </button>
          )}
        </div>

        {qrUrl && showQr && (
          <div className="qr-box" style={{ marginTop: 2 }}>
            <img src={qrUrl} alt="Phone camera QR" />
            <div>
              <strong>Phone Camera Synced</strong>
              <p style={{ fontSize: 12, margin: '4px 0', color: '#475569' }}>
                {state.requested_shot ? `Camera active: ${state.requested_shot}` : 'Phone is resting (Waiting for next shot)'}
              </p>
              <button className="secondary" type="button" onClick={() => onOpenCapture(captureToken)}>
                Open Camera Here
              </button>
            </div>
          </div>
        )}

        {err && <small style={{ color: '#dc2626' }}>{err}</small>}
      </div>

      {/* RIGHT PANEL: Real-Time 3D Preview */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        <strong>Live 3D Preview</strong>
        {state.has_model ? (
          <ModelViewer productId={productId} refreshKey={modelVer} />
        ) : (
          <div
            style={{
              height: 310,
              borderRadius: 10,
              background: '#e2e8f0',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#475569',
              fontSize: 13,
              textAlign: 'center',
              padding: 16,
            }}
          >
            Send Photo #1 via Phone QR or "+ Send Photo" — your 3D model will appear here and update live.
          </div>
        )}
        <div style={{ fontSize: 12, color: '#475569', display: 'flex', gap: 12, flexWrap: 'wrap' }}>
          <span>Type: <strong>{state.spec?.category || '—'}</strong></span>
          {Array.isArray(state.spec?.parts) && state.spec.parts.length > 0 && (
            <span>3D Parts: <strong>{state.spec.parts.length}</strong></span>
          )}
          {state.spec?.materials_summary && (
            <span>Materials: <strong>{state.spec.materials_summary}</strong></span>
          )}
        </div>
      </div>
    </div>
  );
}
