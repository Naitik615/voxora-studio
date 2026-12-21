import React, { useEffect, useRef, useState } from 'react';
import { api, apiUrl } from '../api';

type PlannedShot = {
  label: string;
  instruction: string;
  azimuth_deg: number;
  elevation_deg: number;
  distance: 'macro' | 'normal';
};

type CapturePlan = {
  category: string;
  lighting_tip: string;
  recommended_mode: string;
  shots: PlannedShot[];
};

function frameStats(data: Uint8ClampedArray, prev: Uint8ClampedArray | null, w: number, h: number) {
  let lapSum = 0;
  let diffSum = 0;
  let count = 0;
  for (let y = 1; y < h - 1; y += 2) {
    for (let x = 1; x < w - 1; x += 2) {
      const idx = (y * w + x) * 4;
      const c = data[idx];
      lapSum += Math.abs(4 * c - data[idx - 4] - data[idx + 4] - data[idx - w * 4] - data[idx + w * 4]);
      if (prev) diffSum += Math.abs(c - prev[idx]);
      count++;
    }
  }
  return {
    sharpness: count ? lapSum / count : 0,
    motion: prev && count ? diffSum / count : 99,
  };
}

export function CaptureHud({ token, onExit }: { token: string; onExit?: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [productName, setProductName] = useState('Product');
  const [started, setStarted] = useState(false);
  const [planning, setPlanning] = useState(false);
  const [snapping, setSnapping] = useState(false);
  const [autoSnap, setAutoSnap] = useState(false);
  const [plan, setPlan] = useState<CapturePlan | null>(null);
  const [shotIndex, setShotIndex] = useState(0);
  const [arrowHint, setArrowHint] = useState('Tap Start Camera to begin');
  const [uploaded, setUploaded] = useState(0);
  const [done, setDone] = useState(false);

  const busyRef = useRef(false);
  const planRef = useRef<CapturePlan | null>(null);
  const shotIdxRef = useRef(0);
  const prevFrameRef = useRef<Uint8ClampedArray | null>(null);
  const sawMotionRef = useRef(false);
  const steadyTicksRef = useRef(0);

  useEffect(() => {
    api<{ product_name: string }>(`/capture/${token}`)
      .then((s) => setProductName(s.product_name))
      .catch(() => setArrowHint('Capture link expired or invalid.'));
  }, [token]);

  async function startCamera() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setStarted(true);
      setArrowHint('1. Center the Front view on a plain background');
    } catch {
      setArrowHint('Camera permission denied or HTTPS required.');
    }
  }

  async function captureFrameBlob(): Promise<Blob | null> {
    if (!videoRef.current || !canvasRef.current) return null;
    const v = videoRef.current;
    const c = canvasRef.current;
    c.width = v.videoWidth || 720;
    c.height = v.videoHeight || 720;
    const ctx = c.getContext('2d');
    if (!ctx) return null;
    ctx.drawImage(v, 0, 0, c.width, c.height);
    return new Promise<Blob | null>((res) => c.toBlob(res, 'image/jpeg', 0.92));
  }

  async function captureInitialAndPlan() {
    if (busyRef.current || planRef.current) return;
    busyRef.current = true;
    setPlanning(true);
    setArrowHint('Analyzing product to pick best angles…');
    try {
      const blob = await captureFrameBlob();
      if (!blob) return;
      const form = new FormData();
      form.append('file', blob, 'front.jpg');
      const res = await fetch(apiUrl(`/capture/${token}/plan`), { method: 'POST', body: form });
      if (!res.ok) throw new Error('Plan failed');
      const data = (await res.json()) as { plan: CapturePlan };
      setUploaded(1);
      planRef.current = data.plan;
      setPlan(data.plan);
      shotIdxRef.current = 0;
      setShotIndex(0);
      sawMotionRef.current = false;
      steadyTicksRef.current = 0;
      setArrowHint(data.plan.shots[0]?.instruction || 'Rotate product for next angle');
    } catch {
      setArrowHint('Could not upload Shot #1 — tap to retry.');
    } finally {
      setPlanning(false);
      busyRef.current = false;
    }
  }

  async function finishNow() {
    await fetch(apiUrl(`/capture/${token}/complete`), { method: 'POST' }).catch(() => {});
    setDone(true);
    setArrowHint('✓ All shots uploaded! Close this tab and build your 3D model on your computer.');
  }

  async function snapCurrentPlannedShot() {
    const activePlan = planRef.current;
    const idx = shotIdxRef.current;
    if (!activePlan || idx >= activePlan.shots.length || busyRef.current) return;
    busyRef.current = true;
    setSnapping(true);
    try {
      const shot = activePlan.shots[idx];
      const blob = await captureFrameBlob();
      if (!blob) return;

      const nextIdx = idx + 1;
      shotIdxRef.current = nextIdx;
      setShotIndex(nextIdx);
      sawMotionRef.current = false;
      steadyTicksRef.current = 0;
      if (nextIdx < activePlan.shots.length) {
        setArrowHint(activePlan.shots[nextIdx].instruction);
      }

      const form = new FormData();
      form.append('file', blob, `${shot.label}.jpg`);
      form.append('angle', shot.label);
      form.append('azimuth_deg', String(Math.round(shot.azimuth_deg)));
      form.append('elevation_deg', String(Math.round(shot.elevation_deg)));
      const res = await fetch(apiUrl(`/capture/${token}/photos`), { method: 'POST', body: form });
      if (res.ok) setUploaded((u) => u + 1);

      if (nextIdx >= activePlan.shots.length) {
        await finishNow();
      }
    } finally {
      setSnapping(false);
      busyRef.current = false;
    }
  }

  useEffect(() => {
    if (!started || done || !plan || !autoSnap) return;
    const probe = document.createElement('canvas');
    probe.width = 120;
    probe.height = 90;
    const pctx = probe.getContext('2d');

    const timer = setInterval(async () => {
      if (!videoRef.current || !pctx || busyRef.current) return;
      const activePlan = planRef.current;
      const idx = shotIdxRef.current;
      if (!activePlan || idx >= activePlan.shots.length) return;

      pctx.drawImage(videoRef.current, 0, 0, 120, 90);
      const curr = new Uint8ClampedArray(pctx.getImageData(0, 0, 120, 90).data);
      const { sharpness, motion } = frameStats(curr, prevFrameRef.current, 120, 90);
      prevFrameRef.current = curr;

      if (motion > 7) {
        sawMotionRef.current = true;
        steadyTicksRef.current = 0;
        return;
      }
      if (sawMotionRef.current && motion < 3.5 && sharpness >= 5.5) {
        steadyTicksRef.current += 1;
        if (steadyTicksRef.current >= 3) {
          await snapCurrentPlannedShot();
        }
      } else {
        steadyTicksRef.current = 0;
      }
    }, 350);

    return () => clearInterval(timer);
  }, [started, done, plan, autoSnap]);

  const totalSteps = (plan?.shots.length || 4) + 1;
  const currentLabel = !plan ? 'front' : plan.shots[shotIndex]?.label || 'done';

  return (
    <div className="capture-shell">
      <video ref={videoRef} className="capture-video" playsInline muted />
      <canvas ref={canvasRef} style={{ display: 'none' }} />
      <div className="capture-hud">
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <strong>{productName} · Shot {Math.min(uploaded + (done ? 0 : 1), totalSteps)} of {totalSteps}</strong>
            <div style={{ display: 'flex', gap: 6 }}>
              {plan && !done && (
                <button className="secondary" onClick={() => setAutoSnap((v) => !v)} style={{ padding: '5px 10px', fontSize: 12 }}>
                  Auto: {autoSnap ? 'ON' : 'OFF'}
                </button>
              )}
              {onExit && (
                <button className="secondary" onClick={onExit} style={{ padding: '5px 10px', fontSize: 12 }}>
                  Close
                </button>
              )}
            </div>
          </div>

          {plan && (
            <>
              <div className="sector-ring">
                <div className="sector-dot done" title="front" />
                {plan.shots.map((s, i) => (
                  <div key={s.label + i} className={`sector-dot ${i < shotIndex ? 'done' : ''}`} title={s.label} />
                ))}
              </div>
              <div style={{ textAlign: 'center', fontSize: 12, color: '#e2e8f0' }}>
                {plan.category.replaceAll('_', ' ')} · Next: <strong>{currentLabel}</strong> · {plan.lighting_tip}
              </div>
            </>
          )}
        </div>

        <div className="capture-reticle">
          {done ? '✓ Scan complete! Close this tab and continue on your computer.' : arrowHint}
        </div>

        <div style={{ display: 'flex', gap: 10, justifyContent: 'center', flexWrap: 'wrap' }}>
          {!started ? (
            <button className="primary" onClick={startCamera}>
              Start Camera
            </button>
          ) : !plan ? (
            <button className="primary" disabled={planning} onClick={captureInitialAndPlan}>
              {planning ? 'Analyzing Front Shot…' : 'Capture Shot 1 (Front)'}
            </button>
          ) : !done ? (
            <>
              <button className="primary" disabled={snapping} onClick={snapCurrentPlannedShot}>
                {snapping ? 'Saving…' : `Capture ${currentLabel}`}
              </button>
              <button className="secondary" disabled={snapping} onClick={finishNow}>
                Finish ({uploaded})
              </button>
            </>
          ) : (
            <div style={{ textAlign: 'center', fontSize: 13, color: '#e2e8f0' }}>
              <strong>{uploaded} photos uploaded to studio</strong>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
