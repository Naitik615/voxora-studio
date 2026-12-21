import React, { useEffect, useRef, useState } from 'react';
import { api, apiUrl } from '../api';

function computeSharpness(data: Uint8ClampedArray, w: number, h: number): number {
  let lapSum = 0;
  let count = 0;
  for (let y = 1; y < h - 1; y += 2) {
    for (let x = 1; x < w - 1; x += 2) {
      const idx = (y * w + x) * 4;
      const c = data[idx];
      lapSum += Math.abs(4 * c - data[idx - 4] - data[idx + 4] - data[idx - w * 4] - data[idx + w * 4]);
      count++;
    }
  }
  return count ? lapSum / count : 0;
}

function angleDelta(a: number, b: number): number {
  return Math.abs((((a - b + 180) % 360) + 360) % 360 - 180);
}

const TARGET_SHOTS = 20;

export function CaptureHud({ token, onExit }: { token: string; onExit?: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [productName, setProductName] = useState('Product');
  const [cameraReady, setCameraReady] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [uploaded, setUploaded] = useState(0);
  const [done, setDone] = useState(false);
  const [hint, setHint] = useState('Place item on a plain matte table in even light, then tap Start Camera');

  const orientRef = useRef<{ alpha: number; beta: number; hasGyro: boolean }>({ alpha: 0, beta: 45, hasGyro: false });
  const lastSnapOrientRef = useRef<{ alpha: number; beta: number } | null>(null);
  const lastSnapTimeRef = useRef<number>(0);
  const busySnapRef = useRef(false);
  const uploadedRef = useRef(0);

  useEffect(() => {
    api<{ product_name: string }>(`/capture/${token}`)
      .then((s) => setProductName(s.product_name))
      .catch(() => setHint('Capture link expired or invalid.'));
  }, [token]);

  async function startCamera() {
    try {
      const devOrient = window.DeviceOrientationEvent as unknown as {
        requestPermission?: () => Promise<'granted' | 'denied'>;
      };
      if (typeof devOrient?.requestPermission === 'function') {
        await devOrient.requestPermission().catch(() => 'denied');
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setCameraReady(true);
      setHint('Point straight at the product, then tap Start Sweep');
    } catch {
      setHint('Camera permission denied or HTTPS required.');
    }
  }

  useEffect(() => {
    if (!cameraReady) return;
    const onOrient = (e: DeviceOrientationEvent) => {
      if (e.alpha != null || e.beta != null) {
        orientRef.current = {
          alpha: e.alpha ?? orientRef.current.alpha,
          beta: e.beta ?? orientRef.current.beta,
          hasGyro: true,
        };
      }
    };
    window.addEventListener('deviceorientation', onOrient);
    return () => window.removeEventListener('deviceorientation', onOrient);
  }, [cameraReady]);

  async function finishScan() {
    setScanning(false);
    await fetch(apiUrl(`/capture/${token}/complete`), { method: 'POST' }).catch(() => {});
    setDone(true);
    setHint('✓ Scan complete! Close this tab and click Build 3D Model on your computer.');
  }

  async function snapFrame(az: number, el: number, label: string) {
    if (!videoRef.current || !canvasRef.current || busySnapRef.current) return;
    busySnapRef.current = true;
    try {
      const v = videoRef.current;
      const c = canvasRef.current;
      c.width = v.videoWidth || 720;
      c.height = v.videoHeight || 720;
      const ctx = c.getContext('2d');
      if (!ctx) return;
      ctx.drawImage(v, 0, 0, c.width, c.height);
      const blob = await new Promise<Blob | null>((res) => c.toBlob(res, 'image/jpeg', 0.9));
      if (!blob) return;

      const form = new FormData();
      form.append('file', blob, `${label}.jpg`);
      form.append('angle', label);
      form.append('azimuth_deg', String(Math.round(az)));
      form.append('elevation_deg', String(Math.round(el)));
      const res = await fetch(apiUrl(`/capture/${token}/photos`), { method: 'POST', body: form });
      if (res.ok) {
        uploadedRef.current += 1;
        setUploaded(uploadedRef.current);
        if (uploadedRef.current >= TARGET_SHOTS) {
          await finishScan();
        }
      }
    } finally {
      busySnapRef.current = false;
    }
  }

  useEffect(() => {
    if (!scanning || done) return;
    const probe = document.createElement('canvas');
    probe.width = 120;
    probe.height = 90;
    const pctx = probe.getContext('2d');

    const timer = setInterval(async () => {
      if (!videoRef.current || !pctx || busySnapRef.current || done) return;
      const now = Date.now();
      if (now - lastSnapTimeRef.current < 550) return;

      pctx.drawImage(videoRef.current, 0, 0, 120, 90);
      const sharp = computeSharpness(pctx.getImageData(0, 0, 120, 90).data, 120, 90);
      if (sharp < 5.5) {
        setHint('Slow down slightly — keeping shots sharp…');
        return;
      }

      const cur = orientRef.current;
      const prev = lastSnapOrientRef.current;
      const movedEnough =
        !prev ||
        !cur.hasGyro ||
        angleDelta(cur.alpha, prev.alpha) >= 14 ||
        Math.abs(cur.beta - prev.beta) >= 12 ||
        now - lastSnapTimeRef.current >= 1400;

      if (!movedEnough) return;

      lastSnapOrientRef.current = { alpha: cur.alpha, beta: cur.beta };
      lastSnapTimeRef.current = now;

      const count = uploadedRef.current;
      const isTopPhase = count >= 14;
      setHint(
        isTopPhase
          ? '↑ Now sweep slowly over the Top of the product'
          : '→ Move camera slowly around the product to the other side',
      );

      const label = count === 0 ? 'front' : isTopPhase ? 'top' : `orbit_${(count * 24) % 360}`;
      await snapFrame((count * 24) % 360, isTopPhase ? 70 : 25, label);
    }, 250);

    return () => clearInterval(timer);
  }, [scanning, done, token]);

  return (
    <div className="capture-shell">
      <video ref={videoRef} className="capture-video" playsInline muted />
      <canvas ref={canvasRef} style={{ display: 'none' }} />
      <div className="capture-hud">
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <strong>{productName} · {uploaded} / {TARGET_SHOTS} frames</strong>
            {onExit && (
              <button className="secondary" onClick={onExit} style={{ padding: '5px 10px', fontSize: 12 }}>
                Close
              </button>
            )}
          </div>
          <div className="progress-wrap" style={{ marginTop: 10 }}>
            <div className="progress-bar" style={{ width: `${Math.min(100, (uploaded / TARGET_SHOTS) * 100)}%` }} />
          </div>
        </div>

        <div className="capture-reticle">{hint}</div>

        <div style={{ display: 'flex', gap: 10, justifyContent: 'center', flexWrap: 'wrap' }}>
          {!cameraReady ? (
            <button className="primary" onClick={startCamera}>
              Start Camera
            </button>
          ) : !scanning && !done ? (
            <button
              className="primary"
              onClick={() => {
                lastSnapOrientRef.current = null;
                lastSnapTimeRef.current = 0;
                setScanning(true);
                setHint('→ Move camera slowly around the product to the other side');
              }}
            >
              Start Continuous Sweep
            </button>
          ) : !done ? (
            <button className="secondary" onClick={finishScan}>
              Finish Scan ({uploaded} frames)
            </button>
          ) : (
            <div style={{ textAlign: 'center', fontSize: 13, color: '#e2e8f0' }}>
              <strong>{uploaded} frames uploaded to studio</strong>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
