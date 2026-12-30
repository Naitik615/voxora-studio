import React, { useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { api, apiUrl, jsonReq } from '../api';
import type { JobStatus, Photo, Product, ProductProfile } from '../types';
import { ProceduralModelForm, type ProceduralParameters } from './ProceduralModelForm';
import { ModelViewer } from './ModelViewer';
import { JewelryMaskEditor } from './JewelryMaskEditor';
import { ProductBuilder } from './ProductBuilder';

function ProductCard({
  product,
  onRefresh,
  onOpenCapture,
}: {
  product: Product;
  onRefresh: () => Promise<void>;
  onOpenCapture: (token: string) => void;
}) {
  const [maskPhotoId, setMaskPhotoId] = useState<string | null>(null);
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [angle, setAngle] = useState('front');
  const [profile, setProfile] = useState<ProductProfile | null>(null);
  const [qrDataUrl, setQrDataUrl] = useState('');
  const [captureLink, setCaptureLink] = useState('');
  const [captureToken, setCaptureToken] = useState('');
  const [editPrompt, setEditPrompt] = useState('');
  const [modelJob, setModelJob] = useState<JobStatus>({ state: product.status === 'model_ready' || product.confirmed ? 'done' : 'none' });
  const [modelVersion, setModelVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [modelDetails, setModelDetails] = useState<{ method?: string; sandbox?: boolean; front_overlap?: number; usage?: { estimate_inr?: number | null }; estimated_dimensions?: string[]; limitations?: string[]; specification?: ProceduralParameters }>({});
  const [acceptsApproximation, setAcceptsApproximation] = useState(false);

  async function loadDetails() {
    const p = await api<Photo[]>(`/products/${product.id}/photos`).catch(() => []);
    setPhotos(p);
    const prof = await api<ProductProfile>(`/products/${product.id}/profile`).catch(() => null);
    setProfile(prof);
    setModelDetails(await api<typeof modelDetails>(`/products/${product.id}/model/details`).catch(() => ({})));
  }

  useEffect(() => {
    loadDetails();
  }, [product.id]);

  useEffect(() => {
    if (!['queued', 'running'].includes(modelJob.state)) return;
    const t = setInterval(async () => {
      const st = await api<JobStatus>(`/products/${product.id}/model/status`).catch(() => null);
      if (st) {
        setModelJob(st);
        if (st.state === 'done') {
          setModelVersion((v) => v + 1);
          setAcceptsApproximation(false);
          await loadDetails();
          await onRefresh();
        }
      }
    }, 1500);
    return () => clearInterval(t);
  }, [modelJob.state, product.id]);

  useEffect(() => {
    if (!captureToken) return;
    const t = setInterval(async () => {
      const st = await api<{ status: string; captured_count: number }>(`/capture/${captureToken}`).catch(() => null);
      if (!st) return;
      if (st.captured_count > photos.length) {
        await loadDetails();
        await onRefresh();
      }
      if (st.status === 'completed') {
        setCaptureToken('');
        setQrDataUrl('');
        setMsg(`Phone capture complete (${st.captured_count} angles uploaded).`);
      }
    }, 2000);
    return () => clearInterval(t);
  }, [captureToken, photos.length]);

  async function uploadFiles(files: FileList | null) {
    if (!files) return;
    setBusy(true);
    setMsg('');
    try {
      for (const file of Array.from(files)) {
        const lower = file.name.toLowerCase();
        const detected = (['front', 'back', 'left', 'right', 'top'] as const).find((a) => lower.includes(a));
        const form = new FormData();
        form.append('file', file);
        form.append('angle', detected || angle);
        await api(`/products/${product.id}/photos`, { method: 'POST', body: form });
      }
      await loadDetails();
      await onRefresh();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Upload failed');
    } finally {
      setBusy(false);
    }
  }

  async function changePhotoAngle(photoId: string, newAngle: string) {
    await api(`/products/${product.id}/photos/${photoId}/angle`, jsonReq({ angle: newAngle }, 'PUT'));
    await loadDetails();
  }

  async function startPhoneCapture() {
    setMsg('');
    try {
      const res = await api<{ token: string; capture_path: string }>(`/products/${product.id}/capture-session`, { method: 'POST' });
      const fullUrl = `${window.location.origin}${res.capture_path}`;
      setCaptureToken(res.token);
      setCaptureLink(fullUrl);
      setQrDataUrl(await QRCode.toDataURL(fullUrl, { width: 150, margin: 1 }));
      if (/Mobi|Android|iPhone/i.test(navigator.userAgent)) {
        onOpenCapture(res.token);
      }
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Could not start capture session');
    }
  }

  async function analyze() {
    setBusy(true);
    setMsg('');
    try {
      setProfile(await api<ProductProfile>(`/products/${product.id}/analyze`, { method: 'POST' }));
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Analysis failed');
    } finally {
      setBusy(false);
    }
  }

  async function buildModel(mode: 'scan' | 'isolated') {
    setBusy(true);
    setMsg('');
    try {
      const res = await api<JobStatus>(`/products/${product.id}/model?mode=${mode}`, { method: 'POST' });
      setModelJob(res);
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Model build failed');
    } finally {
      setBusy(false);
    }
  }

  async function applyAiEdit() {
    if (!editPrompt.trim()) return;
    setBusy(true);
    setMsg('');
    try {
      await api(`/products/${product.id}/model/edit`, jsonReq({ instruction: editPrompt }));
      setEditPrompt('');
      setModelVersion((v) => v + 1);
      setMsg('3D model updated.');
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Edit failed');
    } finally {
      setBusy(false);
    }
  }

  async function confirmProduct() {
    await api(`/products/${product.id}/confirm`, jsonReq({ accepts_approximation: acceptsApproximation }));
    await onRefresh();
    setMsg('Product confirmed and saved!');
  }

  async function deleteProduct() {
    if (!window.confirm(`Delete "${product.name}"?`)) return;
    await api(`/products/${product.id}`, { method: 'DELETE' });
    await onRefresh();
  }

  return (
    <div className="card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h3>{product.name}</h3>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <span className="tier-pill">{product.confirmed ? 'Confirmed' : product.status.replaceAll('_', ' ')}</span>
          <button className="text-btn" onClick={deleteProduct} title="Delete product">
            Delete
          </button>
        </div>
      </div>
      <p>{product.description}</p>
      <small className="hint">{photos.length} photos captured</small>

      <div className="controls">
        <select value={angle} onChange={(e) => setAngle(e.target.value)}>
          <option value="front">front</option>
          <option value="back">back</option>
          <option value="left">left</option>
          <option value="right">right</option>
          <option value="top">top</option>
          <option value="other">other</option>
        </select>
        <label className="upload">
          + Upload Photo
          <input type="file" accept="image/jpeg,image/png" multiple onChange={(e) => uploadFiles(e.target.files)} />
        </label>
        <button className="secondary" onClick={startPhoneCapture}>
          Guided Live Camera (QR)
        </button>
      </div>

      {qrDataUrl && (
        <div className="qr-box">
          <img src={qrDataUrl} alt="Scan with phone camera" />
          <div>
            <strong>Scan on phone for Level 2 360° Capture</strong>
            <p style={{ fontSize: 12, margin: '4px 0' }}>{captureLink}</p>
            <button className="secondary" onClick={() => onOpenCapture(captureLink.split('/capture/')[1])}>
              Open Camera Here
            </button>
          </div>
        </div>
      )}

      {photos.length > 0 && (
        <div className="photos">
          {photos.map((p) => (
            <div className="photo-item" key={p.id}>
              <img src={apiUrl(`/products/${product.id}/photos/${p.id}`)} alt={p.angle} />
              <button className="text-btn" disabled={['queued', 'running'].includes(modelJob.state)} onClick={async () => {
                try {
                  await api(`/products/${product.id}/photos/${p.id}`, { method: 'DELETE' });
                  if (maskPhotoId === p.id) setMaskPhotoId(null);
                  await loadDetails(); await onRefresh();
                } catch (error) { setMsg(error instanceof Error ? error.message : 'Could not remove photo'); }
              }}>Remove photo</button>
              <button className="secondary" onClick={() => setMaskPhotoId(p.id)}>
                {p.mask_approved ? '✓ Mask approved' : 'Review jewelry mask'}
              </button>
              <select
                value={p.angle}
                onChange={(e) => changePhotoAngle(p.id, e.target.value).catch((err) => setMsg(err.message))}
              >
                <option value="front">front</option>
                <option value="right">right</option>
                <option value="back">back</option>
                <option value="left">left</option>
                <option value="top">top</option>
                <option value="other">other</option>
                {!['front', 'right', 'back', 'left', 'top', 'other'].includes(p.angle) && (
                  <option value={p.angle}>{p.angle}</option>
                )}
              </select>
            </div>
          ))}
        </div>
      )}

      <div className="profile">
        <strong>Build a 3D draft from photos</strong>
        <p>Use 1–12 photos of the same piece or matching pair. Include a clear front view and a side view if possible.</p>
        <p>Velona receives resized photos and draft views for up to four paid calls. The Mac runs temporary geometry code in isolation. A successful build replaces the current preview.</p>
        <button className="primary" disabled={busy || !photos.length || photos.length > 12 || ['queued', 'running'].includes(modelJob.state)} onClick={() => buildModel('isolated')}>
          {['queued','running'].includes(modelJob.state) ? 'Building model…' : 'Build with Gemini Pro'}
        </button>
      </div>
      <details>
      <summary>Guided model builder</summary>
      <ProductBuilder
        productId={product.id}
        productName={product.name}
        onOpenCapture={onOpenCapture}
        onModelUpdated={() => {
          setModelJob({ state: 'done' });
          setModelVersion((v) => v + 1);
          void loadDetails();
        }}
      />

      </details>
      <details style={{ marginTop: 12 }}>
        <summary style={{ cursor: 'pointer', fontSize: 13, color: '#475569', fontWeight: 600 }}>
          Advanced: Multi-Photo RealityKit Scan &amp; Template Form
        </summary>
        <div style={{ marginTop: 10 }}>
      <ProceduralModelForm saved={modelDetails.method === 'procedural' ? modelDetails.specification : undefined} productId={product.id} disabled={photos.length === 0 || busy || ['queued', 'running'].includes(modelJob.state)} onBuilt={setModelJob} />
      {maskPhotoId && photos.find(p => p.id === maskPhotoId) && <JewelryMaskEditor
        key={maskPhotoId} productId={product.id} photo={photos.find(p => p.id === maskPhotoId)!}
        onSaved={loadDetails} onClose={() => setMaskPhotoId(null)} />}
      <div className="controls">
        <button className="secondary" disabled={busy || photos.length === 0} onClick={analyze}>
          Analyze with AI
        </button>
        <button className="primary" disabled={busy || photos.length < 12 || photos.length > 80 || ['queued', 'running'].includes(modelJob.state)} onClick={() => buildModel('scan')}>
          {['queued', 'running'].includes(modelJob.state) ? 'Auto-masking & Building 3D…' : 'Build 3D Model'}
        </button>
      </div>
      {photos.length < 12 && (
        <small className="hint">
          Use 12–80 overlapping photos, ideally 40–80 for a detailed scan. Keep the jewelry fixed on a matte support and approve every photo mask. More photos do not guarantee a complete model.
        </small>
      )}

      <small className="hint">{photos.filter(p => p.mask_approved).length}/{photos.length} manually approved — any unmasked photos are auto-segmented by SAM 2.1 during 3D build.</small>
        </div>
      </details>
      {modelJob.state === 'done' && Array.isArray((modelJob.result?.preflight as { warnings?: unknown[] } | undefined)?.warnings) &&
        ((modelJob.result?.preflight as { warnings: string[] }).warnings).map((warning, i) => <p className="hint" key={i}>{warning}</p>)}
      {modelJob.state === 'failed' && <p style={{ color: '#c62828' }}>{modelJob.error}</p>}

      {profile && (
        <div className="profile">
          <strong>Grounded AI Profile</strong>
          <p>Shape: {profile.shape}</p>
          <p>Colours: {profile.colors}</p>
          <p>Materials: {profile.materials}</p>
          <p>Label: {profile.label_text}</p>
          <p>Uncertain: {profile.uncertain_details}</p>
        </div>
      )}

      {(modelJob.state === 'done' || product.status === 'model_ready' || product.confirmed) && (
        <div>
          {modelDetails.method === 'procedural' && <div className="profile">
            <strong>{modelDetails.sandbox ? 'Photo-based procedural draft' : 'Assisted procedural model'}</strong>
            {modelDetails.front_overlap != null && <p>Front outline overlap {Math.round(100 * modelDetails.front_overlap)}%</p>}
            {modelDetails.usage?.estimate_inr != null && <p>Estimated AI cost ₹{modelDetails.usage.estimate_inr.toFixed(2)}</p>}
            <p>Estimated dimensions: {modelDetails.estimated_dimensions?.join(', ') || 'None; dimensions are user-reported measurements.'}</p>
            {modelDetails.limitations?.map(text => <p key={text}>{text}</p>)}
            {modelDetails.specification && <details><summary>Saved model parameters</summary><pre style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify(modelDetails.specification, null, 2)}</pre></details>}
            <label><input type="checkbox" checked={acceptsApproximation} onChange={e => setAcceptsApproximation(e.target.checked)} /> I compared this model with my photos and accept the stated approximations.</label>
          </div>}
          <div className="controls">
            <input
              value={editPrompt}
              onChange={(e) => setEditPrompt(e.target.value)}
              placeholder="Ask AI for small 3D fix (e.g. make it slimmer or taller)..."
              style={{ flex: 1, marginTop: 0 }}
            />
            <button className="secondary" disabled={busy || !editPrompt.trim() || modelDetails.method === 'procedural'} onClick={applyAiEdit}>
              AI Fix
            </button>
            {!product.confirmed && (
              <button className="primary" disabled={modelDetails.method === 'procedural' && !acceptsApproximation} onClick={() => confirmProduct().catch(error => setMsg(error.message))}>
                Confirm & Save
              </button>
            )}
          </div>
        </div>
      )}
      {msg && <small className="hint">{msg}</small>}
    </div>
  );
}

export function ProductsView({
  products,
  onRefresh,
  onOpenCapture,
}: {
  products: Product[];
  onRefresh: () => Promise<void>;
  onOpenCapture: (token: string) => void;
}) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [createErr, setCreateErr] = useState('');

  async function create() {
    if (!name.trim() || busy) return;
    setBusy(true);
    setCreateErr('');
    try {
      await api('/products', jsonReq({ name, description }));
      setName('');
      setDescription('');
      setShowNew(false);
      await onRefresh();
    } catch (e) {
      setCreateErr(e instanceof Error ? e.message : 'Could not save product');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <div className="section-bar">
        <h2>Saved Products</h2>
        <button className="primary" onClick={() => { setCreateErr(''); setShowNew(true); }}>
          + New Product
        </button>
      </div>
      {products.length ? (
        products.map((p) => <ProductCard key={p.id} product={p} onRefresh={onRefresh} onOpenCapture={onOpenCapture} />)
      ) : (
        <div className="card">
          <p style={{ margin: 0 }}>No products yet. Click <strong>+ New Product</strong> to add your first item.</p>
        </div>
      )}

      {showNew && (
        <div
          className="sheet-backdrop"
          onClick={() => !busy && setShowNew(false)}
          onKeyDown={(e) => {
            if (e.key === 'Escape' && !busy) setShowNew(false);
          }}
        >
          <div className="sheet-card" role="dialog" aria-modal="true" aria-label="New Product" onClick={(e) => e.stopPropagation()}>
            <div className="sheet-head">
              <h2>New Product</h2>
              <button type="button" className="text-btn" disabled={busy} onClick={() => setShowNew(false)} aria-label="Close">
                ✕
              </button>
            </div>
            {createErr && <p className="inline-error" role="alert">{createErr}</p>}
            <label>
              Name
              <input
                autoFocus
                disabled={busy}
                value={name}
                onChange={(e) => setName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && name.trim() && !busy) {
                    e.preventDefault();
                    void create();
                  }
                }}
                placeholder="e.g. Amber Botanical Shampoo"
              />
            </label>
            <label>
              Product Details
              <textarea
                disabled={busy}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Shape, materials, label text, and details that must stay accurate"
              />
            </label>
            <div className="controls" style={{ justifyContent: 'flex-end', marginBottom: 0 }}>
              <button type="button" className="secondary" disabled={busy} onClick={() => setShowNew(false)}>
                Cancel
              </button>
              <button className="primary" disabled={busy || !name.trim()} onClick={create}>
                {busy ? 'Saving…' : 'Save Product'}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
