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

function computeSharpness(data: Uint8ClampedArray, w: number, h: number): number {
  let sum = 0;
  let count = 0;
  for (let y = 1; y < h - 1; y += 2) {
    for (let x = 1; x < w - 1; x += 2) {
      const idx = (y * w + x) * 4;
      const c = data[idx];
      const lap = Math.abs(4 * c - data[idx - 4] - data[idx + 4] - data[idx - w * 4] - data[idx + w * 4]);
      sum += lap;
      count++;
    }
  }
  return count ? sum / count : 0;
}

function angleDiff(a: number, b: number): number {
  const d = Math.abs(((a - b + 180) % 360 + 360) % 360 - 180);
  return d;
}

export function CaptureHud({ token, onExit }: { token: string; onExit?: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [productName, setProductName] = useState('Product');
  const [started, setStarted] = useState(false);
  const [planning, setPlanning] = useState(false);
  const [plan, setPlan] = useState<CapturePlan | null>(null);
  const [shotIndex, setShotIndex] = useState(0);
  const [arrowHint, setArrowHint] = useState('Tap Start Guided Camera to take Shot #1');
  const [uploaded, setUploaded] = useState(0);
  const [done, setDone] = useState(false);

  const yawRef = useRef<number>(0);
  const baseYawRef = useRef<number | null>(null);
  const betaRef = useRef<number>(45);
  const busySnapRef = useRef(false);
  const planRef = useRef<CapturePlan | null>(null);
  const shotIdxRef = useRef(0);

  useEffect(() => {
    api<{ product_name: string }>(`/capture/${token}`)
      .then((s) => setProductName(s.product_name))
      .catch(() => setArrowHint('Capture link expired or invalid.'));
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
      setStarted(true);
      setArrowHint('Center the product for Shot #1 (Front Hero)');
    } catch {
      setArrowHint('Camera permission denied or HTTPS required.');
    }
  }

  useEffect(() => {
    if (!started) return;
    const onOrient = (e: DeviceOrientationEvent) => {
      if (e.alpha != null) {
        if (baseYawRef.current === null) baseYawRef.current = e.alpha;
        yawRef.current = (e.alpha - baseYawRef.current + 360) % 360;
      }
      if (e.beta != null) betaRef.current = e.beta;
    };
    window.addEventListener('deviceorientation', onOrient);
    return () => window.removeEventListener('deviceorientation', onOrient);
  }, [started]);

  async function captureFrameBlob(): Promise<Blob | null> {
    if (!videoRef.current || !canvasRef.current) return null;
    const v = videoRef.current;
    const c = canvasRef.current;
    c.width = v.videoWidth || 720;
    c.height = v.videoHeight || 720;
    const ctx = c.getContext('2d');
    if (!ctx) return null;
    ctx.drawImage(v, 0, 0, c.width, c.height);
    return new Promise<Blob | null>((res) => c.toBlob(res, 'image/jpeg', 0.9));
  }

  async function captureInitialAndPlan() {
    if (busySnapRef.current || planRef.current) return;
    busySnapRef.current = true;
    setPlanning(true);
    setArrowHint('Analyzing product to plan exact angles…');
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
      setArrowHint(data.plan.shots[0]?.instruction || 'Move to next angle');
    } catch {
      setArrowHint('Could not analyze Shot #1 — tap Snap to retry.');
    } finally {
      setPlanning(false);
      busySnapRef.current = false;
    }
  }

  async function snapCurrentPlannedShot() {
    const activePlan = planRef.current;
    const idx = shotIdxRef.current;
    if (!activePlan || idx >= activePlan.shots.length || busySnapRef.current) return;
    busySnapRef.current = true;
    try {
      const shot = activePlan.shots[idx];
      const blob = await captureFrameBlob();
      if (!blob) return;

      const form = new FormData();
      form.append('file', blob, `${shot.label}.jpg`);
      form.append('angle', shot.label);
      form.append('azimuth_deg', String(Math.round(shot.azimuth_deg)));
      form.append('elevation_deg', String(Math.round(shot.elevation_deg)));
      const res = await fetch(apiUrl(`/capture/${token}/photos`), { method: 'POST', body: form });
      const data = await res.json().catch(() => ({}));
      if (res.ok) setUploaded((u) => u + 1);

      const nextIdx = idx + 1;
      shotIdxRef.current = nextIdx;
      setShotIndex(nextIdx);
      if (data?.guidance?.ready || nextIdx >= activePlan.shots.length) {
        await fetch(apiUrl(`/capture/${token}/complete`), { method: 'POST' });
        setDone(true);
        setArrowHint('✓ All AI-planned angles captured!');
      } else {
        setArrowHint(data?.guidance?.next_instruction || activePlan.shots[nextIdx].instruction);
      }
    } finally {
      busySnapRef.current = false;
    }
  }

  useEffect(() => {
    if (!started || done || !plan) return;
    const probe = document.createElement('canvas');
    probe.width = 160;
    probe.height = 120;
    const pctx = probe.getContext('2d');

    const timer = setInterval(async () => {
      if (!videoRef.current || !pctx || busySnapRef.current) return;
      const activePlan = planRef.current;
      const idx = shotIdxRef.current;
      if (!activePlan || idx >= activePlan.shots.length) return;

      pctx.drawImage(videoRef.current, 0, 0, 160, 120);
      const sharp = computeSharpness(pctx.getImageData(0, 0, 160, 120).data, 160, 120);
      if (sharp < 7) {
        setArrowHint(`Hold steady (${activePlan.shots[idx].label}) — blurry`);
        return;
      }

      const target = activePlan.shots[idx];
      const yawOk = angleDiff(yawRef.current, target.azimuth_deg) <= 22;
      const topTarget = target.elevation_deg >= 60;
      const elevOk = !topTarget || betaRef.current < 24;

      if (yawOk && elevOk) {
        await snapCurrentPlannedShot();
      } else {
        setArrowHint(`${target.instruction}${target.distance === 'macro' ? ' (Move closer · Macro)' : ''}`);
      }
    }, 350);

    return () => clearInterval(timer);
  }, [started, done, plan]);

  const totalSteps = (plan?.shots.length || 0) + 1;

  return (
    <div className="capture-shell">
      <video ref={videoRef} className="capture-video" playsInline muted />
      <canvas ref={canvasRef} style={{ display: 'none' }} />
      <div className="capture-hud">
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <strong>Voxora AI Capture · {productName}</strong>
            {onExit && (
              <button className="secondary" onClick={onExit}>
                Close
              </button>
            )}
          </div>
          {plan && (
            <>
              <div className="sector-ring">
                <div className="sector-dot done" title="Hero" />
                {plan.shots.map((s, i) => (
                  <div key={s.label + i} className={`sector-dot ${i < shotIndex ? 'done' : ''}`} title={s.label} />
                ))}
              </div>
              <div style={{ textAlign: 'center', fontSize: 12, color: '#e2e8f0' }}>
                {plan.category.replaceAll('_', ' ')} · {uploaded} / {totalSteps} shots · {plan.lighting_tip}
              </div>
            </>
          )}
        </div>

        <div className="capture-reticle">
          {done ? '✓ All angles uploaded! You can close this tab and continue on your computer.' : arrowHint}
        </div>

        <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
          {!started ? (
            <button className="primary" onClick={startCamera}>
              Start Guided Camera
            </button>
          ) : !plan ? (
            <button className="primary" disabled={planning} onClick={captureInitialAndPlan}>
              {planning ? 'AI Planning Angles…' : 'Capture Shot #1 & Plan Angles'}
            </button>
          ) : !done ? (
            <button className="primary" onClick={snapCurrentPlannedShot}>
              Snap: {plan.shots[shotIndex]?.label || 'Next'}
            </button>
          ) : (
            <div style={{ textAlign: 'center', fontSize: 13, color: '#e2e8f0' }}>
              <strong>Scan complete ({uploaded} photos sent to studio)</strong>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
