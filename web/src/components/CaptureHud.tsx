import React, { useEffect, useRef, useState } from 'react';
import { api, apiUrl } from '../api';

type GuidedShot = {
  angle: string;
  instruction: string;
};

type CaptureStatus = {
  product_id: string;
  product_name: string;
  status: string;
  captured_count: number;
  requested_shot: string;
  session_state: 'awaiting_shot' | 'confirming_type' | 'waiting' | 'completed';
  shot_plan?: GuidedShot[];
  shot_index?: number;
  detected_type?: string;
};

export function CaptureHud({ token, onExit }: { token: string; onExit?: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const startingRef = useRef(false);
  const grantedRef = useRef(false);
  const uploadingRef = useRef(false);

  const [session, setSession] = useState<CaptureStatus | null>(null);
  const [cameraActive, setCameraActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [feedbackMsg, setFeedbackMsg] = useState('');
  const [feedbackOk, setFeedbackOk] = useState(true);
  const [showCustomType, setShowCustomType] = useState(false);
  const [customType, setCustomType] = useState('');
  const [confirmBusy, setConfirmBusy] = useState(false);

  async function skipCurrentShot() {
    if (uploadingRef.current) return;
    setErrorMsg('');
    try {
      const res = await fetch(apiUrl(`/capture/${token}/skip-shot`), { method: 'POST' });
      if (!res.ok) return;
      const data = await res.json();
      const completed = Boolean(data.completed);
      setFeedbackOk(true);
      setFeedbackMsg(completed ? 'Scan finished!' : 'Skipped to next angle.');
      setSession((prev) =>
        prev
          ? {
              ...prev,
              status: completed ? 'completed' : 'active',
              session_state: completed ? 'completed' : 'awaiting_shot',
              shot_plan: data.shot_plan ?? prev.shot_plan,
              shot_index: data.shot_index ?? prev.shot_index,
              requested_shot: data.requested_shot || '',
            }
          : prev,
      );
    } catch {
      setErrorMsg('Could not skip angle.');
    }
  }

  async function finishNow() {
    if (uploadingRef.current) return;
    setErrorMsg('');
    try {
      const res = await fetch(apiUrl(`/capture/${token}/finish`), { method: 'POST' });
      if (!res.ok) return;
      stopCamera();
      setSession((prev) =>
        prev ? { ...prev, status: 'completed', session_state: 'completed', requested_shot: '' } : prev,
      );
    } catch {
      setErrorMsg('Could not finish scan.');
    }
  }

  function stopCamera() {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setCameraActive(false);
  }

  async function startCamera() {
    if (startingRef.current || streamRef.current) return;
    startingRef.current = true;
    try {
      setErrorMsg('');
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play().catch(() => {});
      }
      grantedRef.current = true;
      setCameraActive(true);
    } catch {
      setErrorMsg('Camera permission denied or HTTPS required.');
    } finally {
      startingRef.current = false;
    }
  }

  useEffect(() => () => stopCamera(), []);

  // Attach stream if video element mounted after stream was acquired
  useEffect(() => {
    if (cameraActive && streamRef.current && videoRef.current && videoRef.current.srcObject !== streamRef.current) {
      videoRef.current.srcObject = streamRef.current;
      void videoRef.current.play().catch(() => {});
    }
  }, [cameraActive]);

  // Stable 1.8s poll without tearing down on upload state changes
  useEffect(() => {
    let alive = true;
    const poll = async () => {
      if (uploadingRef.current) return;
      try {
        const s = await api<CaptureStatus>(`/capture/${token}`);
        if (!alive || uploadingRef.current) return;
        setSession(s);
        const wantsShot = s.session_state === 'awaiting_shot' && Boolean(s.requested_shot?.trim());
        if (!wantsShot && streamRef.current) {
          stopCamera();
        } else if (wantsShot && grantedRef.current && !streamRef.current) {
          void startCamera();
        }
      } catch {
        if (alive) setErrorMsg('Capture link expired or completed.');
      }
    };
    void poll();
    const timer = setInterval(poll, 1800);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [token]);

  async function snapShot() {
    if (!videoRef.current || !canvasRef.current || uploadingRef.current) return;
    uploadingRef.current = true;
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
      const blob = await new Promise<Blob | null>((res) => c.toBlob(res, 'image/jpeg', 0.9));
      stopCamera(); // Rest camera while AI analyzes and updates 3D model
      if (!blob) return;

      const form = new FormData();
      form.append('file', blob, 'shot.jpg');
      const res = await fetch(apiUrl(`/capture/${token}/guided-shot`), { method: 'POST', body: form });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setErrorMsg(err.detail || 'Upload failed.');
      } else {
        const data = await res.json();
        setFeedbackOk(Boolean(data.accepted));
        setFeedbackMsg(data.feedback || '');
        const nextShot = data.requested_shot || '';
        const completed = Boolean(data.completed);
        const confirming = Boolean(data.confirm_type);
        setSession((prev) =>
          prev
            ? {
                ...prev,
                status: completed ? 'completed' : 'active',
                captured_count: data.captured_count ?? prev.captured_count,
                requested_shot: nextShot,
                session_state: completed ? 'completed' : confirming ? 'confirming_type' : 'awaiting_shot',
                shot_plan: data.shot_plan ?? prev.shot_plan,
                shot_index: data.shot_index ?? prev.shot_index,
                detected_type: data.product_type ?? prev.detected_type,
              }
            : prev,
        );
        if (!completed && !confirming && grantedRef.current) {
          void startCamera();
        }
      }
    } catch {
      setErrorMsg('Connection interrupted. Please retry.');
    } finally {
      uploadingRef.current = false;
      setUploading(false);
    }
  }

  async function submitTypeConfirmation(confirmed: boolean) {
    if (confirmBusy) return;
    if (!confirmed && !customType.trim()) {
      setErrorMsg('Please type what this product is.');
      return;
    }
    setConfirmBusy(true);
    setErrorMsg('');
    try {
      const res = await fetch(apiUrl(`/capture/${token}/confirm-type`), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          confirmed,
          product_type: confirmed ? '' : customType.trim(),
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setErrorMsg(err.detail || 'Could not confirm product.');
        return;
      }
      const data = await res.json();
      setShowCustomType(false);
      setCustomType('');
      setFeedbackOk(true);
      setFeedbackMsg(`Got it: ${data.product_type}. Follow each direction below.`);
      setSession((prev) =>
        prev
          ? {
              ...prev,
              session_state: 'awaiting_shot',
              detected_type: data.product_type,
              shot_plan: data.shot_plan,
              shot_index: 0,
              requested_shot: data.requested_shot || '',
            }
          : prev,
      );
      if (grantedRef.current) {
        void startCamera();
      }
    } catch {
      setErrorMsg('Connection interrupted. Please retry.');
    } finally {
      setConfirmBusy(false);
    }
  }

  const wantsShot = Boolean(session && session.status !== 'completed' && session.session_state === 'awaiting_shot' && session.requested_shot?.trim());
  const isConfirming = session?.session_state === 'confirming_type';
  const isCompleted = session?.status === 'completed' || session?.session_state === 'completed';
  const totalSteps = session?.shot_plan?.length || 0;
  const currentStep = (session?.shot_index || 0) + 1;

  if (isConfirming && !uploading) {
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
        <div style={{ fontSize: 12, letterSpacing: 2, textTransform: 'uppercase', color: '#f59e0b', fontWeight: 700 }}>
          Confirm Product
        </div>
        <h2 style={{ margin: '10px 0 8px', fontSize: 24 }}>
          Is this a {session?.detected_type || 'product'}?
        </h2>
        <p style={{ color: '#cbd5e1', maxWidth: 320, fontSize: 14, lineHeight: 1.5, marginBottom: 20 }}>
          Confirm so we can ask for the exact right camera angles.
        </p>
        {!showCustomType ? (
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', justifyContent: 'center' }}>
            <button className="primary" disabled={confirmBusy} onClick={() => void submitTypeConfirmation(true)}>
              {confirmBusy ? 'Starting…' : 'Yes'}
            </button>
            <button className="secondary" disabled={confirmBusy} onClick={() => { setErrorMsg(''); setShowCustomType(true); }}>
              No
            </button>
          </div>
        ) : (
          <div style={{ width: '100%', maxWidth: 320, display: 'flex', flexDirection: 'column', gap: 10 }}>
            <input
              autoFocus
              disabled={confirmBusy}
              value={customType}
              onChange={(e) => setCustomType(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && customType.trim()) void submitTypeConfirmation(false);
              }}
              placeholder="Type what it is (e.g. Brooch, Earring)"
              style={{ width: '100%' }}
            />
            <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
              <button className="secondary" disabled={confirmBusy} onClick={() => setShowCustomType(false)}>
                Back
              </button>
              <button className="primary" disabled={confirmBusy || !customType.trim()} onClick={() => void submitTypeConfirmation(false)}>
                {confirmBusy ? 'Updating…' : 'Continue'}
              </button>
            </div>
          </div>
        )}
        {errorMsg && <p style={{ color: '#fca5a5', fontSize: 13, marginTop: 12 }}>{errorMsg}</p>}
      </div>
    );
  }

  if (!wantsShot || uploading || isCompleted) {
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
            background: isCompleted ? 'linear-gradient(135deg, #16a34a, #15803d)' : 'linear-gradient(135deg, #d97706, #b45309)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: 28,
            fontWeight: 800,
            marginBottom: 18,
            boxShadow: '0 10px 30px rgba(217, 119, 6, 0.3)',
          }}
        >
          {isCompleted ? '✓' : 'V'}
        </div>
        <div style={{ fontSize: 13, letterSpacing: 2, textTransform: 'uppercase', color: isCompleted ? '#4ade80' : '#f59e0b', fontWeight: 700 }}>
          Voxora Studio
        </div>
        <h2 style={{ margin: '10px 0 6px', fontSize: 22 }}>
          {uploading
            ? 'Checking photo & angle…'
            : isCompleted
              ? 'All angles captured!'
              : 'Preparing camera guide…'}
        </h2>
        <p style={{ color: '#cbd5e1', maxWidth: 320, fontSize: 14, lineHeight: 1.5 }}>
          {isCompleted
            ? `${session?.product_name || 'Product'} · ${session?.captured_count || 0} photo(s) saved. Return to your computer and click Request 3D Model.`
            : uploading
              ? 'Verifying this view matches the requested direction…'
              : 'Connecting to your studio session…'}
        </p>
        {errorMsg && <p style={{ color: '#fca5a5', fontSize: 13, marginTop: 10 }}>{errorMsg}</p>}
        {onExit && (
          <button className="secondary" onClick={onExit} style={{ marginTop: 22 }}>
            {isCompleted ? 'Done' : 'Close'}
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
            {session?.product_name || 'Product'} · {totalSteps ? `Angle ${currentStep} of ${totalSteps}` : 'First Photo'}
          </strong>
          {onExit && (
            <button className="secondary" onClick={onExit} style={{ padding: '5px 10px', fontSize: 12 }}>
              Close
            </button>
          )}
        </div>

        <div className="capture-reticle">
          <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: 1, color: '#fbbf24', marginBottom: 4 }}>
            {totalSteps ? 'Follow This Direction' : 'Start Scan'}
          </div>
          {session?.requested_shot}
        </div>

        {feedbackMsg && (
          <div
            style={{
              padding: '8px 12px',
              borderRadius: 10,
              background: feedbackOk ? 'rgba(22, 163, 74, 0.85)' : 'rgba(220, 38, 38, 0.88)',
              color: '#ffffff',
              textAlign: 'center',
              fontSize: 13,
              fontWeight: 600,
            }}
          >
            {feedbackMsg}
          </div>
        )}
        {errorMsg && <div style={{ color: '#fca5a5', textAlign: 'center', fontSize: 13 }}>{errorMsg}</div>}

        <div style={{ display: 'flex', gap: 10, justifyContent: 'center', flexWrap: 'wrap' }}>
          {!cameraActive ? (
            <button className="primary" onClick={startCamera}>
              Enable Camera
            </button>
          ) : (
            <button className="primary" onClick={snapShot}>
              Capture
            </button>
          )}
          {totalSteps > 0 && (
            <button className="secondary" onClick={() => void skipCurrentShot()}>
              Skip Angle
            </button>
          )}
          {(session?.captured_count || 0) >= 2 && (
            <button className="secondary" onClick={() => void finishNow()}>
              Finish Scan
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
