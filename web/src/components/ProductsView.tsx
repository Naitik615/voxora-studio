import React, { useCallback, useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { api, apiUrl, jsonReq } from '../api';
import type { Photo, Product, ProductSlots } from '../types';
import { ModelViewer } from './ModelViewer';

function ProductCard({
  product,
  onRefresh,
  onOpenCapture,
}: {
  product: Product;
  onRefresh: () => Promise<void>;
  onOpenCapture: (token: string) => void;
}) {
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [qrDataUrl, setQrDataUrl] = useState('');
  const [captureLink, setCaptureLink] = useState('');
  const [captureToken, setCaptureToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');

  async function loadDetails() {
    const p = await api<Photo[]>(`/products/${product.id}/photos`).catch(() => []);
    setPhotos(p);
  }

  useEffect(() => {
    void loadDetails();
  }, [product.id]);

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

  async function confirmProduct() {
    await api(`/products/${product.id}/confirm`, jsonReq({ accepts_approximation: true }));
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
          {product.status !== 'model_ready' && !product.confirmed && (
            <button className="text-btn" onClick={deleteProduct} title="Delete product">
              Delete
            </button>
          )}
        </div>
      </div>
      <p>{product.description}</p>
      <small className="hint">{photos.length} photos captured</small>

      <div className="controls">
        <button className="primary" disabled={busy} onClick={startPhoneCapture}>
          Scan Product (Camera / QR)
        </button>
      </div>

      {qrDataUrl && (
        <div className="qr-box">
          <img src={qrDataUrl} alt="Scan with phone camera" />
          <div>
            <strong>Scan this QR on your phone</strong>
            <p style={{ fontSize: 12, margin: '4px 0' }}>
              Follow the on-screen camera directions to capture every angle of your product.
            </p>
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
              <button className="text-btn" onClick={async () => {
                try {
                  await api(`/products/${product.id}/photos/${p.id}`, { method: 'DELETE' });
                  await loadDetails(); await onRefresh();
                } catch (error) { setMsg(error instanceof Error ? error.message : 'Could not remove photo'); }
              }}>Remove photo</button>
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
        {product.status === 'model_requested' ? (
          <>
            <strong>Building your 3D model…</strong>
            <p style={{ marginBottom: 0 }}>
              We are crafting your 3D model for the best result. This process takes a little time — we&apos;ll notify you by email as soon as your 3D model is ready to check out.
            </p>
          </>
        ) : (
          <>
            <strong>{product.status === 'model_ready' || product.confirmed ? '3D Model Ready' : 'Create your 3D model'}</strong>
            <p>
              {product.status === 'model_ready' || product.confirmed
                ? 'Inspect your 3D model below. If you uploaded new photos, you can request an updated 3D model.'
                : 'Upload your product photos above, then request your 3D model. Our studio team will craft it for the best result and notify you when it is ready.'}
            </p>
            <button
              className="primary"
              disabled={busy || !photos.length}
              onClick={async () => {
                setBusy(true);
                setMsg('');
                try {
                  await api(`/products/${product.id}/model/request`, { method: 'POST' });
                  setMsg('3D model requested! We will email you as soon as it is ready.');
                  await onRefresh();
                } catch (e) {
                  setMsg(e instanceof Error ? e.message : 'Could not request 3D model');
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? 'Submitting…' : product.status === 'model_ready' || product.confirmed ? 'Request Updated 3D Model' : 'Request 3D Model'}
            </button>
          </>
        )}
      </div>

      {(product.status === 'model_ready' || product.confirmed) && (
        <div>
          <div style={{ margin: '12px 0' }}>
            <ModelViewer productId={product.id} />
          </div>
          {!product.confirmed && (
            <div className="controls">
              <button className="primary" onClick={() => confirmProduct().catch(error => setMsg(error.message))}>
                Confirm &amp; Save
              </button>
            </div>
          )}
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
  const [showUnlock, setShowUnlock] = useState(false);
  const [slots, setSlots] = useState<ProductSlots | null>(null);
  const [upiQr, setUpiQr] = useState('');
  const [upiId, setUpiId] = useState('');
  const [utr, setUtr] = useState('');
  const [unlockBusy, setUnlockBusy] = useState(false);
  const [unlockErr, setUnlockErr] = useState('');
  const [createErr, setCreateErr] = useState('');

  const loadSlots = useCallback(async () => {
    try {
      const s = await api<ProductSlots>('/products/slots');
      setSlots(s);
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    void loadSlots();
  }, [loadSlots, products.length]);

  const atLimit = slots ? slots.available_slots <= 0 : false;

  async function openUnlockModal() {
    setUnlockErr('');
    setUtr('');
    setShowUnlock(true);
    try {
      const info = await api<ProductSlots & { upi_id: string; upi_uri: string }>('/products/slots/upi-info');
      setSlots(info);
      setUpiId(info.upi_id);
      setUpiQr(await QRCode.toDataURL(info.upi_uri, { width: 170, margin: 1 }));
    } catch {
      setUpiQr('');
      setUpiId('');
    }
  }

  async function submitSlotUpi() {
    if (!utr.trim() || unlockBusy) return;
    setUnlockBusy(true);
    setUnlockErr('');
    try {
      const s = await api<ProductSlots>('/products/slots/upi-submit', jsonReq({ utr }));
      setSlots(s);
      setUtr('');
    } catch (e) {
      setUnlockErr(e instanceof Error ? e.message : 'Could not submit UTR');
    } finally {
      setUnlockBusy(false);
    }
  }

  async function unlockWithTestPay() {
    setUnlockBusy(true);
    setUnlockErr('');
    try {
      const s = await api<ProductSlots>('/products/slots/test-pay', { method: 'POST' });
      setSlots(s);
      setShowUnlock(false);
      await onRefresh();
      setShowNew(true);
    } catch (e) {
      setUnlockErr(e instanceof Error ? e.message : 'Could not unlock slot');
    } finally {
      setUnlockBusy(false);
    }
  }

  async function unlockWithRazorpay() {
    setUnlockBusy(true);
    setUnlockErr('');
    try {
      const checkout = await api<{ key: string; order_id: string; amount: number; currency: string }>(
        '/products/slots/checkout',
        { method: 'POST' },
      );
      if (!document.querySelector('script[data-razorpay]')) {
        await new Promise<void>((resolve, reject) => {
          const s = document.createElement('script');
          s.src = 'https://checkout.razorpay.com/v1/checkout.js';
          s.dataset.razorpay = '1';
          s.onload = () => resolve();
          s.onerror = () => reject(new Error('Could not load Razorpay checkout.'));
          document.head.appendChild(s);
        });
      }
      const Razorpay = (window as unknown as { Razorpay: new (opts: unknown) => { open: () => void } }).Razorpay;
      new Razorpay({
        key: checkout.key,
        order_id: checkout.order_id,
        amount: checkout.amount,
        currency: checkout.currency,
        name: 'Voxora',
        description: 'Unlock 1 Extra Product Slot',
        handler: async (proof: { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string }) => {
          try {
            const s = await api<ProductSlots>('/products/slots/verify-payment', jsonReq(proof));
            setSlots(s);
            setShowUnlock(false);
            await onRefresh();
            setShowNew(true);
          } catch (err) {
            setUnlockErr(err instanceof Error ? err.message : 'Payment verification failed');
          }
        },
      }).open();
    } catch (e) {
      setUnlockErr(e instanceof Error ? e.message : 'Could not start Razorpay checkout');
    } finally {
      setUnlockBusy(false);
    }
  }

  async function create() {
    if (!name.trim() || busy) return;
    setBusy(true);
    setCreateErr('');
    try {
      await api('/products', jsonReq({ name, description }));
      setName('');
      setDescription('');
      setShowNew(false);
      await loadSlots();
      await onRefresh();
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Could not save product';
      setCreateErr(msg);
      if (msg.toLowerCase().includes('slot')) {
        await loadSlots();
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <div className="section-bar">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <h2>Saved Products</h2>
          {slots && (
            <span className="tier-pill">
              {slots.used_slots} / {slots.product_slots} {slots.product_slots === 1 ? 'slot' : 'slots'} used
            </span>
          )}
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {atLimit && (
            <button
              className="secondary"
              onClick={() => {
                void openUnlockModal();
              }}
            >
              Unlock Slot · ₹{slots?.slot_price_inr ?? 50}
            </button>
          )}
          <button
            className="primary"
            onClick={() => {
              if (atLimit) {
                void openUnlockModal();
                return;
              }
              setCreateErr('');
              setShowNew(true);
            }}
          >
            + New Product
          </button>
        </div>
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

      {showUnlock && (
        <div
          className="sheet-backdrop"
          onClick={() => !unlockBusy && setShowUnlock(false)}
          onKeyDown={(e) => {
            if (e.key === 'Escape' && !unlockBusy) setShowUnlock(false);
          }}
        >
          <div className="sheet-card" role="dialog" aria-modal="true" aria-label="Unlock Product Slot" onClick={(e) => e.stopPropagation()}>
            <div className="sheet-head">
              <h2>Unlock Extra Product Slot</h2>
              <button type="button" className="text-btn" disabled={unlockBusy} onClick={() => setShowUnlock(false)} aria-label="Close">
                ✕
              </button>
            </div>
            <p style={{ marginTop: 0 }}>
              Every account includes <strong>3 free product slots</strong>. You currently have{' '}
              <strong>{slots?.used_slots ?? products.length}</strong> of <strong>{slots?.product_slots ?? 3}</strong> slots used.
            </p>
            <p className="hint" style={{ marginTop: 0 }}>
              Unlock 1 additional product slot for <strong>₹{slots?.slot_price_inr ?? 50}</strong> to add another product.
            </p>
            {slots?.pending_utr ? (
              <div className="profile" style={{ margin: '12px 0' }}>
                <strong>Payment submitted · Verification pending</strong>
                <p style={{ margin: '6px 0 0' }}>
                  UTR: <code>{slots.pending_utr}</code>. An admin will verify and unlock your extra slot shortly.
                </p>
              </div>
            ) : (
              upiQr && (
                <div style={{ display: 'flex', gap: 16, alignItems: 'center', flexWrap: 'wrap', margin: '12px 0', padding: 12, borderRadius: 12, background: '#f8fafc', border: '1px solid var(--border)' }}>
                  <img src={upiQr} alt="Scan UPI QR to pay ₹50" style={{ width: 150, height: 150, borderRadius: 8 }} />
                  <div style={{ flex: 1, minWidth: 190 }}>
                    <strong>Scan &amp; Pay ₹{slots?.slot_price_inr ?? 50} via UPI (0% fee)</strong>
                    <div className="hint" style={{ marginTop: 4 }}>UPI ID: <code>{upiId}</code></div>
                    <label style={{ marginTop: 10 }}>
                      Enter 12-digit UTR / Transaction ID
                      <input
                        disabled={unlockBusy}
                        value={utr}
                        onChange={(e) => setUtr(e.target.value)}
                        placeholder="e.g. 402312345678"
                      />
                    </label>
                    <button
                      className="primary"
                      style={{ marginTop: 8 }}
                      disabled={unlockBusy || utr.trim().length < 6}
                      onClick={() => void submitSlotUpi()}
                    >
                      {unlockBusy ? 'Submitting…' : 'Submit UTR for Approval'}
                    </button>
                  </div>
                </div>
              )
            )}
            {unlockErr && <p className="inline-error" role="alert">{unlockErr}</p>}
            <div className="controls" style={{ justifyContent: 'flex-end', marginBottom: 0 }}>
              <button type="button" className="secondary" disabled={unlockBusy} onClick={() => setShowUnlock(false)}>
                Close
              </button>
              {slots?.test_mode ? (
                <button className="secondary" disabled={unlockBusy} onClick={unlockWithTestPay}>
                  {unlockBusy ? 'Unlocking…' : `Simulate ₹${slots?.slot_price_inr ?? 50} (Test)`}
                </button>
              ) : (
                !upiQr && !slots?.pending_utr && (
                  <button className="primary" disabled={unlockBusy} onClick={unlockWithRazorpay}>
                    {unlockBusy ? 'Opening Checkout…' : `Pay ₹${slots?.slot_price_inr ?? 50} with Razorpay`}
                  </button>
                )
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
