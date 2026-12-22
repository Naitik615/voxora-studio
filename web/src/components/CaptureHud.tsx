import React, { useEffect, useRef, useState } from 'react';
import { api, apiUrl } from '../api';

function computeSharpness(data: Uint8ClampedArray, w: number, h: number): number {
  // Measure center region so a plain matte background doesn't drag sharpness below threshold.
  const x0 = Math.floor(w * 0.2);
  const x1 = Math.ceil(w * 0.8);
  const y0 = Math.floor(h * 0.2);
  const y1 = Math.ceil(h * 0.8);
  let lapSum = 0;
  let count = 0;
  for (let y = Math.max(1, y0); y < Math.min(h - 1, y1); y += 2) {
    for (let x = Math.max(1, x0); x < Math.min(w - 1, x1); x += 2) {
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

const MAX_SHOTS = 80;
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
  const [hint, setHint] = useState('Fix the jewelry on a matte support in soft light. Keep hands out of view, then start the camera.');

  const orientRef = useRef<{ alpha: number; beta: number; hasGyro: boolean }>({ alpha: 0, beta: 45, hasGyro: false });
  const streamRef = useRef<MediaStream | null>(null);
  const finishingRef = useRef(false);
  useEffect(() => () => { streamRef.current?.getTracks().forEach(track => track.stop()); }, []);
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
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
        audio: false,
      });
      streamRef.current?.getTracks().forEach(track => track.stop());
      streamRef.current = stream;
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
    if (doneRef.current || finishingRef.current || busySnapRef.current) return;
    finishingRef.current = true;
    setScanning(false);
    try {
      await api(`/capture/${token}/complete`, { method: 'POST' });
      doneRef.current = true;
      setDone(true);
      streamRef.current?.getTracks().forEach(track => track.stop());
      setHint('Photos saved. Review jewelry masks on your computer, then build and inspect the model.');
    } catch (error) {
      setHint(error instanceof Error ? error.message : 'Could not finish. Try again.');
    } finally { finishingRef.current = false; }
  }

  async function snapFrame(label: string) {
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
      // Device orientation is not a calibrated camera pose; do not invent angles.
      const res = await fetch(apiUrl(`/capture/${token}/photos`), { method: 'POST', body: form });
      if (res.ok) {
        uploadedRef.current += 1;
        setUploaded(uploadedRef.current);
        if (uploadedRef.current >= MAX_SHOTS) {
          setScanning(false);
          setHint('80-photo limit reached. Finish and review this scan on your computer.');
        }
      } else {
        const error = await res.json().catch(() => ({}));
        setHint(error.detail || 'Upload failed. Hold steady and try again.');
      }
    } catch {
      setHint('Upload interrupted. Check your connection.');
    } finally {
      busySnapRef.current = false;
    }
  }

  // Continuous sharp frame capture loop (250ms tick)
  useEffect(() => {
    if (!scanning || done || uploadedRef.current >= MAX_SHOTS) return;
    const probe = document.createElement('canvas');
    probe.width = 120;
    probe.height = 90;
    const pctx = probe.getContext('2d');

    const timer = setInterval(async () => {
      if (!videoRef.current || !pctx || busySnapRef.current || doneRef.current || finishingRef.current || uploadedRef.current >= MAX_SHOTS) return;
      const now = Date.now();
      if (now - lastSnapTimeRef.current < 550) return;

      pctx.drawImage(videoRef.current, 0, 0, 120, 90);
      const sharp = computeSharpness(pctx.getImageData(0, 0, 120, 90).data, 120, 90);
      if (sharp < 2.2) {
        setHint('Hold steady or improve lighting — frame too soft…');
        return;
      }

      const cur = orientRef.current;
      const prev = lastSnapOrientRef.current;
      const movedEnough =
        !prev ||
        (cur.hasGyro
          ? angleDelta(cur.alpha, prev.alpha) >= 12 ||
            Math.abs(cur.beta - prev.beta) >= 10 ||
            now - lastSnapTimeRef.current >= 2200
          : now - lastSnapTimeRef.current >= 1400);

      if (!movedEnough) return;

      lastSnapOrientRef.current = { alpha: cur.alpha, beta: cur.beta };
      lastSnapTimeRef.current = now;
      await snapFrame('other');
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
          // Vision guidance never automatically ends or certifies a scan.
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

  const progressWidth = Math.min(95, Math.max(0, coveragePct));

  return (
    <div className="capture-shell">
      <video ref={videoRef} className="capture-video" playsInline muted />
      <canvas ref={canvasRef} style={{ display: 'none' }} />
      <div className="capture-hud">
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <strong>
              {productName} · {uploaded} photos · {done ? 'Saved for review' : 'AI view estimate'}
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
              disabled={uploaded >= MAX_SHOTS}
              className="primary"
              onClick={() => {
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
            <>
              <button
                className="primary"
                disabled={uploaded >= MAX_SHOTS}
                onClick={() => {
                  lastSnapTimeRef.current = Date.now();
                  void snapFrame('other');
                }}
              >
                Snap Photo
              </button>
              <button className="secondary" disabled={uploaded < 12} onClick={finishScan}>
                {uploaded < 12 ? `Keep sweeping (${uploaded}/12 min)` : `Finish Scan (${uploaded} frames)`}
              </button>
            </>
          ) : (
            <div style={{ textAlign: 'center', fontSize: 13, color: '#e2e8f0' }}>
              <strong>{uploaded} frames uploaded to studio</strong>
            </div>
          )}
          {!scanning && !done && uploaded >= 12 && <button className="secondary" onClick={finishScan}>Finish and review {uploaded} photos</button>}
        </div>
      </div>
    </div>
  );
}
