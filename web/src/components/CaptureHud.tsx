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

const MAX_SHOTS = 24;
const VIEW_KEYS = ['front', 'right', 'back', 'left', 'top'] as const;

type CoverageResult = {
  total_frames: number;
  coverage_pct: number;
  covered_views: string[];
  missing_views: string[];
  ready: boolean;
  instruction: string;
};

export function CaptureHud({ token, onExit }: { token: string; onExit?: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [productName, setProductName] = useState('Product');
  const [cameraReady, setCameraReady] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [uploaded, setUploaded] = useState(0);
  const [coveragePct, setCoveragePct] = useState(0);
  const [coveredViews, setCoveredViews] = useState<string[]>([]);
  const [analyzing, setAnalyzing] = useState(false);
  const [done, setDone] = useState(false);
  const [hint, setHint] = useState('Place item on a plain matte table in even light, then tap Start Camera');

  const orientRef = useRef<{ alpha: number; beta: number; hasGyro: boolean }>({ alpha: 0, beta: 45, hasGyro: false });
  const baseAlphaRef = useRef<number | null>(null);
  const lastSnapOrientRef = useRef<{ alpha: number; beta: number } | null>(null);
  const lastSnapTimeRef = useRef<number>(0);
  const busySnapRef = useRef(false);
  const analyzingRef = useRef(false);
  const lastAnalyzedCountRef = useRef(0);
  const uploadedRef = useRef(0);
  const doneRef = useRef(false);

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
      setHint('Point straight at the product, then tap Start Dynamic Sweep');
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
    if (doneRef.current) return;
    doneRef.current = true;
    setScanning(false);
    await fetch(apiUrl(`/capture/${token}/complete`), { method: 'POST' }).catch(() => {});
    setCoveragePct(100);
    setDone(true);
    setHint('✓ Scan complete! Close this tab and click Build 3D Model on your computer.');
  }

  async function snapFrame(az: number, el: number, label: string) {
    if (!videoRef.current || !canvasRef.current || busySnapRef.current || doneRef.current) return;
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
        if (uploadedRef.current >= MAX_SHOTS) {
          await finishScan();
        }
      }
    } finally {
      busySnapRef.current = false;
    }
  }

  // Continuous sharp frame capture loop (250ms tick)
  useEffect(() => {
    if (!scanning || done) return;
    const probe = document.createElement('canvas');
    probe.width = 120;
    probe.height = 90;
    const pctx = probe.getContext('2d');

    const timer = setInterval(async () => {
      if (!videoRef.current || !pctx || busySnapRef.current || doneRef.current) return;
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
        now - lastSnapTimeRef.current >= 1300;

      if (!movedEnough) return;

      if (baseAlphaRef.current === null) {
        baseAlphaRef.current = cur.alpha;
      }
      lastSnapOrientRef.current = { alpha: cur.alpha, beta: cur.beta };
      lastSnapTimeRef.current = now;

      const count = uploadedRef.current;
      const relAz = cur.hasGyro
        ? (cur.alpha - (baseAlphaRef.current ?? cur.alpha) + 360) % 360
        : (count * 24) % 360;
      const relEl = cur.hasGyro
        ? Math.max(5, Math.min(85, Math.round(90 - Math.max(0, Math.min(85, cur.beta)))))
        : count >= 14
          ? 70
          : 22;

      const isTop = relEl >= 55 || count >= 16;
      const label = count === 0 ? 'front' : isTop ? 'top' : `orbit_${Math.round(relAz / 15) * 15 % 360}`;
      await snapFrame(relAz, relEl, label);
    }, 250);

    return () => clearInterval(timer);
  }, [scanning, done, token]);

  // Dynamic 2.5s periodic coverage analysis loop
  useEffect(() => {
    if (!scanning || done) return;
    const analyzer = setInterval(async () => {
      if (doneRef.current || analyzingRef.current) return;
      if (uploadedRef.current < 2 || uploadedRef.current <= lastAnalyzedCountRef.current) return;

      analyzingRef.current = true;
      lastAnalyzedCountRef.current = uploadedRef.current;
      setAnalyzing(true);
      try {
        const res = await fetch(apiUrl(`/capture/${token}/analyze-coverage`), { method: 'POST' });
        if (res.ok && !doneRef.current) {
          const data: CoverageResult = await res.json();
          setCoveragePct(data.coverage_pct);
          setCoveredViews(data.covered_views || []);
          if (data.instruction) setHint(data.instruction);
          if (data.ready && uploadedRef.current >= 12) {
            await finishScan();
          }
        }
      } catch {
        // Keep scanning smoothly if a single analysis check drops
      } finally {
        analyzingRef.current = false;
        setAnalyzing(false);
      }
    }, 2500);

    return () => clearInterval(analyzer);
  }, [scanning, done, token]);

  const progressWidth = done ? 100 : Math.max(coveragePct, Math.min(95, (uploaded / 20) * 100));

  return (
    <div className="capture-shell">
      <video ref={videoRef} className="capture-video" playsInline muted />
      <canvas ref={canvasRef} style={{ display: 'none' }} />
      <div className="capture-hud">
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <strong>
              {productName} · {uploaded} frames · {done ? 100 : coveragePct}% covered
            </strong>
            {onExit && (
              <button className="secondary" onClick={onExit} style={{ padding: '5px 10px', fontSize: 12 }}>
                Close
              </button>
            )}
          </div>

          <div className="progress-wrap" style={{ marginTop: 10 }}>
            <div className="progress-bar" style={{ width: `${progressWidth}%` }} />
          </div>

          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 10, alignItems: 'center' }}>
            {VIEW_KEYS.map((v) => {
              const ok = coveredViews.includes(v);
              return (
                <span
                  key={v}
                  style={{
                    padding: '3px 9px',
                    borderRadius: 999,
                    fontSize: 11,
                    fontWeight: 600,
                    textTransform: 'capitalize',
                    background: ok ? 'rgba(16, 185, 129, 0.25)' : 'rgba(15, 23, 42, 0.55)',
                    border: ok ? '1px solid #34d399' : '1px solid rgba(148, 163, 184, 0.35)',
                    color: ok ? '#a7f3d0' : '#94a3b8',
                  }}
                >
                  {ok ? `✓ ${v}` : v}
                </span>
              );
            })}
            {analyzing && (
              <span style={{ fontSize: 11, color: '#fbbf24', marginLeft: 'auto' }}>Analysing angles…</span>
            )}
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
                baseAlphaRef.current = null;
                lastSnapOrientRef.current = null;
                lastSnapTimeRef.current = 0;
                lastAnalyzedCountRef.current = 0;
                doneRef.current = false;
                setScanning(true);
                setHint('→ Move camera slowly around the product — checking angles every 2.5s');
              }}
            >
              Start Dynamic Sweep
            </button>
          ) : !done ? (
            <button className="secondary" disabled={uploaded < 8} onClick={finishScan}>
              {uploaded < 8 ? `Keep sweeping (${uploaded}/8 min)` : `Finish Scan (${uploaded} frames)`}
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
