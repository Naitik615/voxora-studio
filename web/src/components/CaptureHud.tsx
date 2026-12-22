import React, { useEffect, useRef, useState } from 'react';
import { api, apiUrl } from '../api';

type CaptureStatus = {
  product_id: string;
  product_name: string;
  status: string;
  captured_count: number;
  requested_shot: string;
  session_state: 'awaiting_shot' | 'waiting' | 'completed';
};

export function CaptureHud({ token, onExit }: { token: string; onExit?: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const [session, setSession] = useState<CaptureStatus | null>(null);
  const [cameraGranted, setCameraGranted] = useState(false);
  const [cameraActive, setCameraActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  function stopCamera() {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setCameraActive(false);
  }

  async function startCamera() {
    try {
      setErrorMsg('');
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
        audio: false,
      });
      streamRef.current?.getTracks().forEach((t) => t.stop());
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setCameraGranted(true);
      setCameraActive(true);
    } catch {
      setErrorMsg('Camera permission denied or HTTPS required.');
    }
  }

  useEffect(() => () => stopCamera(), []);

  // Poll capture session every 1.5s to sync camera ON / Rest state with desktop AI
  useEffect(() => {
    let alive = true;
    const poll = async () => {
      try {
        const s = await api<CaptureStatus>(`/capture/${token}`);
        if (!alive) return;
        setSession(s);
        const wantsShot = s.session_state === 'awaiting_shot' && Boolean(s.requested_shot?.trim());
        if (!wantsShot && streamRef.current) {
          stopCamera();
        } else if (wantsShot && cameraGranted && !streamRef.current && !uploading) {
          void startCamera();
        }
      } catch {
        if (alive) setErrorMsg('Capture link expired or completed.');
      }
    };
    void poll();
    const timer = setInterval(poll, 1500);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [token, cameraGranted, uploading]);

  async function snapShot() {
    if (!videoRef.current || !canvasRef.current || uploading) return;
    setUploading(true);
    setErrorMsg('');
    try {
      const v = videoRef.current;
      const c = canvasRef.current;
      c.width = v.videoWidth || 1280;
      c.height = v.videoHeight || 720;
      const ctx = c.getContext('2d');
      if (!ctx) return;
      ctx.drawImage(v, 0, 0, c.width, c.height);
      const blob = await new Promise<Blob | null>((res) => c.toBlob(res, 'image/jpeg', 0.92));
      stopCamera(); // Immediately enter rest state while AI analyzes and updates 3D model
      if (!blob) return;

      const form = new FormData();
      form.append('file', blob, 'shot.jpg');
      form.append('angle', 'other');
      const res = await fetch(apiUrl(`/capture/${token}/photos`), { method: 'POST', body: form });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setErrorMsg(err.detail || 'Upload failed.');
      } else {
        const data = await res.json();
        const nextShot = data.builder?.requested_shot || '';
        setSession((prev) =>
          prev
            ? {
                ...prev,
                captured_count: data.captured_count ?? prev.captured_count + 1,
                requested_shot: nextShot,
                session_state: nextShot ? 'awaiting_shot' : 'waiting',
              }
            : prev,
        );
      }
    } catch {
      setErrorMsg('Connection interrupted. Please retry.');
    } finally {
      setUploading(false);
    }
  }

  const wantsShot = Boolean(session && session.session_state === 'awaiting_shot' && session.requested_shot?.trim());

  if (!wantsShot || uploading) {
    return (
      <div
        className="capture-shell"
        style={{
          background: 'linear-gradient(160deg, #0b132b 0%, #1c2541 100%)',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          padding: 28,
          textAlign: 'center',
          color: '#f8fafc',
        }}
      >
        <div
          style={{
            width: 68,
            height: 68,
            borderRadius: 18,
            background: 'linear-gradient(135deg, #d97706, #b45309)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: 28,
            fontWeight: 800,
            marginBottom: 18,
            boxShadow: '0 10px 30px rgba(217, 119, 6, 0.3)',
          }}
        >
          V
        </div>
        <div style={{ fontSize: 13, letterSpacing: 2, textTransform: 'uppercase', color: '#f59e0b', fontWeight: 700 }}>
          Voxora Studio
        </div>
        <h2 style={{ margin: '10px 0 6px', fontSize: 22 }}>
          {uploading ? 'Analysing shot & updating 3D…' : 'Waiting for another shot'}
        </h2>
        <p style={{ color: '#cbd5e1', maxWidth: 300, fontSize: 14, lineHeight: 1.5 }}>
          {session
            ? `${session.product_name} · ${session.captured_count} photo(s) captured. Camera will wake up automatically when the next angle is requested.`
            : 'Connecting to your studio session…'}
        </p>
        {errorMsg && <p style={{ color: '#fca5a5', fontSize: 13, marginTop: 10 }}>{errorMsg}</p>}
        {onExit && (
          <button className="secondary" onClick={onExit} style={{ marginTop: 22 }}>
            Close
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="capture-shell">
      <video ref={videoRef} className="capture-video" playsInline muted />
      <canvas ref={canvasRef} style={{ display: 'none' }} />
      <div className="capture-hud">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <strong>
            {session?.product_name || 'Product'} · Shot #{(session?.captured_count || 0) + 1}
          </strong>
          {onExit && (
            <button className="secondary" onClick={onExit} style={{ padding: '5px 10px', fontSize: 12 }}>
              Close
            </button>
          )}
        </div>

        <div className="capture-reticle">
          <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: 1, color: '#fbbf24', marginBottom: 4 }}>
            AI Requested Shot
          </div>
          {session?.requested_shot}
        </div>

        {errorMsg && <div style={{ color: '#fca5a5', textAlign: 'center', fontSize: 13 }}>{errorMsg}</div>}

        <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
          {!cameraActive ? (
            <button className="primary" onClick={startCamera}>
              Enable Camera for Shot
            </button>
          ) : (
            <button className="primary" onClick={snapShot}>
              Capture Shot
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
