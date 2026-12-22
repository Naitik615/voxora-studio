import React, { useState } from 'react';
import { api, apiUrl, jsonReq } from '../api';
import type { Photo } from '../types';

type Point = { x: number; y: number; label: 0 | 1 };

export function JewelryMaskEditor({ productId, photo, onSaved, onClose }: {
  productId: string; photo: Photo; onSaved: () => Promise<void>; onClose: () => void;
}) {
  const [points, setPoints] = useState<Point[]>([]);
  const [label, setLabel] = useState<0 | 1>(1);
  const [revision, setRevision] = useState(photo.mask_revision || '');
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState('');
  const path = `/products/${productId}/photos/${photo.id}`;

  async function generate() {
    setBusy(true); setError('');
    try {
      const result = await api<{ revision: string }>(`${path}/mask`, jsonReq({ points }));
      setRevision(result.revision); setDirty(false);
      await onSaved();
    } catch (e) { setError(e instanceof Error ? e.message : 'Mask generation failed'); }
    finally { setBusy(false); }
  }
  async function approve() {
    setBusy(true); setError('');
    try {
      await api(`${path}/mask`, jsonReq({ revision }, 'PUT'));
      await onSaved(); onClose();
    } catch (e) { setError(e instanceof Error ? e.message : 'Approval failed'); }
    finally { setBusy(false); }
  }
  return <section className="card" aria-label="Jewelry mask review">
    <h4>Keep only the jewelry</h4>
    <p>Tap the jewelry to keep it. Switch to Exclude and tap any hand, holder, or background included by mistake. Keep chain openings and thin hooks visible.</p>
    <div className="controls">
      <button disabled={busy} aria-pressed={label === 1} onClick={() => setLabel(1)}>Keep (+)</button>
      <button disabled={busy} aria-pressed={label === 0} onClick={() => setLabel(0)}>Exclude (−)</button>
      <button disabled={busy || !points.length} onClick={() => { setPoints(points.slice(0, -1)); setDirty(true); }}>Undo point</button>
    </div>
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16, alignItems: 'flex-start' }}>
      <div style={{ position: 'relative', width: 'min(100%, 420px)' }}>
        <img src={apiUrl(path)} alt="Tap to mark jewelry or background" style={{ display: 'block', width: '100%', height: 'auto', cursor: 'crosshair' }} onClick={(event) => {
          if (busy || points.length >= 64) return;
          const rect = event.currentTarget.getBoundingClientRect();
          setPoints([...points, { x: (event.clientX - rect.left) / rect.width, y: (event.clientY - rect.top) / rect.height, label }]);
          setDirty(true);
        }} />
        {points.map((point, index) => <span key={index} style={{ position: 'absolute', left: `${point.x * 100}%`, top: `${point.y * 100}%`, transform: 'translate(-50%, -50%)', pointerEvents: 'none', color: 'white', background: point.label ? '#087f5b' : '#c92a2a', border: '1px solid white', borderRadius: '50%', width: 18, height: 18, textAlign: 'center', lineHeight: '16px' }}>{point.label ? '+' : '−'}</span>)}
      </div>
      {revision && <div style={{ width: 'min(100%, 420px)' }}>
        <img src={apiUrl(`${path}/mask?v=${encodeURIComponent(revision)}`)} alt="Mask: white is kept, black is excluded" style={{ width: '100%', height: 'auto' }} />
        <p>White = kept. Black = excluded. Check every thin part and opening before approving.</p>
      </div>}
    </div>
    <div className="controls">
      <button disabled={busy || !points.some(p => p.label === 1)} onClick={generate}>{busy ? 'Working…' : 'Generate mask'}</button>
      <button disabled={busy || !revision || dirty} onClick={approve}>Approve this mask</button>
      <button disabled={busy} onClick={onClose}>Close</button>
    </div>
    {error && <p role="alert">{error}</p>}
  </section>;
}
