import React, { useEffect, useRef, useState } from 'react';
import { api, apiUrl } from '../api';

const SECTORS = 12; // Every 30 degrees around product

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

export function CaptureHud({ token, onExit }: { token: string; onExit?: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [productName, setProductName] = useState('Product');
  const [started, setStarted] = useState(false);
  const [sectors, setSectors] = useState<boolean[]>(() => Array(SECTORS).fill(false));
  const [topDone, setTopDone] = useState(false);
  const [arrowHint, setArrowHint] = useState('Tap Start Scan to open rear camera');
  const [uploaded, setUploaded] = useState(0);
  const [done, setDone] = useState(false);
  const yawRef = useRef<number>(0);
  const baseYawRef = useRef<number | null>(null);
  const betaRef = useRef<number>(45);
  const busySnapRef = useRef(false);
  const sectorsRef = useRef<boolean[]>(Array(SECTORS).fill(false));
  const topRef = useRef(false);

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
      setArrowHint('→ Slowly walk right around the product');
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

  async function snapAndUpload(angleLabel: string, az: number, el: number) {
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
      form.append('file', blob, `${angleLabel}.jpg`);
      form.append('angle', angleLabel);
      form.append('azimuth_deg', String(Math.round(az)));
      form.append('elevation_deg', String(Math.round(el)));
      const res = await fetch(apiUrl(`/capture/${token}/photos`), { method: 'POST', body: form });
      if (res.ok) setUploaded((u) => u + 1);
    } finally {
      busySnapRef.current = false;
    }
  }

  useEffect(() => {
    if (!started || done) return;
    const probe = document.createElement('canvas');
    probe.width = 160;
    probe.height = 120;
    const pctx = probe.getContext('2d');

    const timer = setInterval(async () => {
      if (!videoRef.current || !pctx || busySnapRef.current) return;
      pctx.drawImage(videoRef.current, 0, 0, 160, 120);
      const imgData = pctx.getImageData(0, 0, 160, 120).data;
      const sharp = computeSharpness(imgData, 160, 120);
      if (sharp < 7) {
        setArrowHint('Hold steady — frame is blurry');
        return;
      }

      const yaw = yawRef.current;
      const sectorIdx = Math.floor((yaw % 360) / (360 / SECTORS));
      const allSidesDone = sectorsRef.current.every(Boolean);

      if (!allSidesDone) {
        if (!sectorsRef.current[sectorIdx]) {
          sectorsRef.current[sectorIdx] = true;
          setSectors([...sectorsRef.current]);
          const cardinal =
            sectorIdx === 0 ? 'front' : sectorIdx === 3 ? 'right' : sectorIdx === 6 ? 'back' : sectorIdx === 9 ? 'left' : `orbit_${sectorIdx * 30}`;
          await snapAndUpload(cardinal, sectorIdx * 30, 15);
          if (sectorsRef.current.every(Boolean)) {
            setArrowHint('↑ Tilt camera above product for Top view');
          } else {
            setArrowHint('→ Keep moving right around product');
          }
        } else {
          setArrowHint('→ Move right to next uncaptured angle');
        }
      } else if (!topRef.current) {
        if (betaRef.current < 22) {
          topRef.current = true;
          setTopDone(true);
          await snapAndUpload('top', 0, 80);
          await fetch(apiUrl(`/capture/${token}/complete`), { method: 'POST' });
          setDone(true);
          setArrowHint('✓ All angles captured! Return to your studio.');
        } else {
          setArrowHint('↑ Raise phone and point straight down for Top view');
        }
      }
    }, 350);

    return () => clearInterval(timer);
  }, [started, done, token]);

  async function manualSnap() {
    const nextIdx = sectorsRef.current.findIndex((x) => !x);
    if (nextIdx >= 0) {
      sectorsRef.current[nextIdx] = true;
      setSectors([...sectorsRef.current]);
      const label = nextIdx === 0 ? 'front' : nextIdx === 3 ? 'right' : nextIdx === 6 ? 'back' : nextIdx === 9 ? 'left' : `orbit_${nextIdx * 30}`;
      await snapAndUpload(label, nextIdx * 30, 15);
      if (sectorsRef.current.every(Boolean)) setArrowHint('↑ Now tap Snap Top or tilt above');
    } else if (!topRef.current) {
      topRef.current = true;
      setTopDone(true);
      await snapAndUpload('top', 0, 80);
      await fetch(apiUrl(`/capture/${token}/complete`), { method: 'POST' });
      setDone(true);
      setArrowHint('✓ Capture complete!');
    }
  }

  return (
    <div className="capture-shell">
      <video ref={videoRef} className="capture-video" playsInline muted />
      <canvas ref={canvasRef} style={{ display: 'none' }} />
      <div className="capture-hud">
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <strong>Voxora Live Capture · {productName}</strong>
            {onExit && (
              <button className="secondary" onClick={onExit}>
                Close
              </button>
            )}
          </div>
          <div className="sector-ring">
            {sectors.map((ok, i) => (
              <div key={i} className={`sector-dot ${ok ? 'done' : ''}`} />
            ))}
            <div className={`sector-dot ${topDone ? 'done' : ''}`} title="Top" />
          </div>
          <div style={{ textAlign: 'center', fontSize: 13 }}>{uploaded} / 13 angles uploaded</div>
        </div>

        <div className="capture-reticle">
          {done ? '✓ All angles uploaded! You can close this tab and continue on your computer.' : arrowHint}
        </div>

        <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
          {!started ? (
            <button className="primary" onClick={startCamera}>
              Start Guided Camera
            </button>
          ) : !done ? (
            <button className="primary" onClick={manualSnap}>
              Manual Snap Next Angle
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
