import React, { useEffect, useMemo, useState } from 'react';
import { apiUrl } from '../api';

export type AnimFrame = {
  title: string;
  seconds: number;
  motif: string;
  camera_motion: string;
  use_product_photo: boolean;
  text: string;
  sfx_label: string;
  bg_top: string;
  bg_bottom: string;
  accent: string;
  svg_markup?: string;
};

export function StoryboardAnimator({
  productId,
  photoIds,
  frames,
}: {
  productId: string | null;
  photoIds: string[];
  frames: AnimFrame[];
}) {
  const [playing, setPlaying] = useState(true);
  const [elapsed, setElapsed] = useState(0);

  const totalSeconds = useMemo(
    () => Math.max(1, frames.reduce((acc, f) => acc + Math.max(1, f.seconds || 3), 0)),
    [frames],
  );

  // 60fps animation loop
  useEffect(() => {
    if (!playing || frames.length === 0) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      setElapsed((prev) => (prev + dt >= totalSeconds ? 0 : prev + dt));
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, totalSeconds, frames.length]);

  const { activeIdx, localT, sceneProgress } = useMemo(() => {
    let cursor = 0;
    for (let i = 0; i < frames.length; i++) {
      const dur = Math.max(1, frames[i].seconds || 3);
      if (elapsed < cursor + dur || i === frames.length - 1) {
        const lt = Math.max(0, elapsed - cursor);
        return { activeIdx: i, localT: lt, sceneProgress: Math.min(1, lt / dur) };
      }
      cursor += dur;
    }
    return { activeIdx: 0, localT: 0, sceneProgress: 0 };
  }, [elapsed, frames]);

  if (!frames.length) return null;
  const cur = frames[activeIdx];
  const photoUrl =
    productId && photoIds.length > 0
      ? apiUrl(`/products/${productId}/photos/${photoIds[activeIdx % photoIds.length]}`)
      : null;

  // Smooth camera transform per motion type
  const ease = sceneProgress * (2 - sceneProgress);
  let camTransform = `scale(${1 + ease * 0.1})`;
  if (cur.camera_motion === 'pull_out') camTransform = `scale(${1.14 - ease * 0.12})`;
  else if (cur.camera_motion === 'pan_left') camTransform = `scale(1.1) translate(${10 - ease * 20}px, 0px)`;
  else if (cur.camera_motion === 'pan_right') camTransform = `scale(1.1) translate(${-10 + ease * 20}px, 0px)`;

  const jumpToScene = (idx: number) => {
    let t = 0;
    for (let i = 0; i < idx; i++) t += Math.max(1, frames[i].seconds || 3);
    setElapsed(t);
  };

  return (
    <div style={{ marginTop: 12 }}>
      <div
        style={{
          width: '100%',
          maxWidth: 340,
          aspectRatio: '9 / 16',
          margin: '0 auto',
          borderRadius: 18,
          overflow: 'hidden',
          position: 'relative',
          background: `linear-gradient(170deg, ${cur.bg_top || '#131b2e'} 0%, ${cur.bg_bottom || '#2b1e2e'} 100%)`,
          boxShadow: '0 18px 40px rgba(19, 27, 46, 0.25)',
          border: '1px solid rgba(255,255,255,0.14)',
        }}
      >
        {/* Animated Camera Layer */}
        <div
          style={{
            position: 'absolute',
            inset: 0,
            transform: camTransform,
            transition: 'background 0.4s ease',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          {cur.svg_markup ? (
            <div
              className="anim-svg-wrap"
              style={{ position: 'absolute', inset: 0, width: '100%', height: '100%' }}
              dangerouslySetInnerHTML={{ __html: cur.svg_markup }}
            />
          ) : (
          <svg viewBox="0 0 360 640" style={{ width: '100%', height: '100%', position: 'absolute', inset: 0 }}>
            <defs>
              <radialGradient id="warmGlow" cx="50%" cy="45%" r="55%">
                <stop offset="0%" stopColor={cur.accent || '#e5a967'} stopOpacity="0.38" />
                <stop offset="100%" stopColor="#000000" stopOpacity="0" />
              </radialGradient>
            </defs>
            <rect width="360" height="640" fill="url(#warmGlow)" />

            {/* Floating golden bokeh particles */}
            {[0, 1, 2, 3, 4, 5].map((p) => {
              const bx = 45 + ((p * 57 + activeIdx * 31) % 270);
              const by = 110 + ((p * 91 - Math.round(elapsed * 24) + 600) % 420);
              const br = 2 + (p % 3) * 1.5;
              return <circle key={p} cx={bx} cy={by} r={br} fill={cur.accent || '#f5c27b'} opacity={0.35 + 0.3 * Math.sin(elapsed * 3 + p)} />;
            })}

            {/* Scene-specific 2D vector illustration */}
            {cur.motif === 'waiting_watch' && (
              <g>
                {/* Curtain drape */}
                <path d="M0,0 L78,0 Q60,260 88,640 L0,640 Z" fill="#2b1222" opacity="0.7" />
                {/* Husband silhouette */}
                <circle cx="180" cy="215" r="36" fill="#0f172a" stroke={cur.accent} strokeWidth="1.5" />
                <path d="M115,430 Q120,275 180,275 Q240,275 245,430 Z" fill="#0f172a" />
                {/* Raised wrist + animated ticking watch */}
                <path d="M132,330 Q155,355 198,340" stroke="#0f172a" strokeWidth="22" strokeLinecap="round" fill="none" />
                <circle cx="204" cy="336" r="22" fill="#1e293b" stroke={cur.accent} strokeWidth="3" />
                <line
                  x1="204"
                  y1="336"
                  x2={204 + Math.cos(elapsed * 6 - Math.PI / 2) * 14}
                  y2={336 + Math.sin(elapsed * 6 - Math.PI / 2) * 14}
                  stroke="#fbbf24"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                />
                <line x1="204" y1="336" x2="204" y2="325" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
              </g>
            )}

            {cur.motif === 'velvet_box_open' && (
              <g>
                {/* Velvet box base */}
                <rect x="82" y="340" width="196" height="86" rx="14" fill="#3b0d22" stroke={cur.accent} strokeWidth="2" />
                {/* Inner golden glow */}
                <ellipse cx="180" cy="342" rx={70 + ease * 14} ry="16" fill={cur.accent} opacity={0.25 + ease * 0.45} />
                {/* Opening lid */}
                <g transform={`translate(180, 340) rotate(${-10 - ease * 62}) translate(-180, -340)`}>
                  <rect x="82" y="274" width="196" height="66" rx="14" fill="#50122e" stroke={cur.accent} strokeWidth="2" />
                </g>
              </g>
            )}

            {(cur.motif === 'earring_wear' || cur.motif === 'mirror_touch') && (
              <g>
                {/* Ornate vanity mirror frame */}
                <ellipse cx="180" cy="290" rx="112" ry="155" fill="rgba(255,248,235,0.06)" stroke={cur.accent} strokeWidth="4" />
                <ellipse cx="180" cy="290" rx="102" ry="144" fill="none" stroke={cur.accent} strokeWidth="1" opacity="0.6" />
                {/* Woman silhouette + glowing earring */}
                <circle cx="180" cy="255" r="38" fill="#1e293b" />
                <path d="M122,430 Q128,315 180,315 Q232,315 238,430 Z" fill="#1e293b" />
                {/* Twinkling earring highlight on ear */}
                <circle cx="218" cy="268" r={5 + Math.sin(elapsed * 5) * 1.5} fill="#fbbf24" />
                {/* Animated hand gently touching ear */}
                <path
                  d={`M255,390 Q242,${330 - ease * 18} 224,${278 - ease * 6}`}
                  stroke="#d6a582"
                  strokeWidth="12"
                  strokeLinecap="round"
                  fill="none"
                />
              </g>
            )}

            {(cur.motif === 'walking_out' || cur.motif === 'couple_smile') && (
              <g>
                {/* Warm doorway arch */}
                <path d="M90,520 L90,170 Q180,95 270,170 L270,520" fill="rgba(229,169,103,0.12)" stroke={cur.accent} strokeWidth="2" />
                <g transform={`translate(${cur.motif === 'walking_out' ? -30 + ease * 45 : 0}, 0)`}>
                  <circle cx="150" cy="250" r="28" fill="#0f172a" />
                  <path d="M108,450 Q114,295 150,295 Q186,295 192,450 Z" fill="#0f172a" />
                </g>
                {cur.motif === 'couple_smile' && (
                  <g transform={`translate(${20 - ease * 18}, 0)`}>
                    <circle cx="222" cy="236" r="30" fill="#1e293b" />
                    <path d="M178,450 Q184,282 222,282 Q260,282 266,450 Z" fill="#1e293b" />
                  </g>
                )}
              </g>
            )}
          </svg>
          )}

          {/* Real Product Photo showcase inside Macro / Unboxing / CTA scenes */}
          {cur.use_product_photo && photoUrl && (
            <div
              style={{
                position: cur.svg_markup ? 'absolute' : 'relative',
                bottom: cur.svg_markup ? 104 : undefined,
                right: cur.svg_markup ? 18 : undefined,
                width: cur.svg_markup ? 116 : cur.motif === 'velvet_box_open' ? 140 : 210,
                height: cur.svg_markup ? 116 : cur.motif === 'velvet_box_open' ? 140 : 210,
                borderRadius: cur.svg_markup ? 999 : 20,
                overflow: 'hidden',
                border: `2px solid ${cur.accent || '#e5a967'}`,
                boxShadow: `0 0 36px ${cur.accent || '#e5a967'}55`,
                transform: !cur.svg_markup && cur.motif === 'velvet_box_open' ? `translateY(${24 - ease * 36}px) scale(${0.8 + ease * 0.25})` : 'none',
              }}
            >
              <img src={photoUrl} alt={cur.title} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
              {/* Shimmer sweep */}
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  background: 'linear-gradient(120deg, transparent 30%, rgba(255,255,255,0.35) 50%, transparent 70%)',
                  transform: `translateX(${(sceneProgress * 220 - 110).toFixed(0)}%)`,
                }}
              />
            </div>
          )}
        </div>

        {/* Top Scene HUD */}
        <div
          style={{
            position: 'absolute',
            top: 12,
            left: 12,
            right: 12,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 8,
            padding: '7px 12px',
            borderRadius: 10,
            background: 'rgba(15, 23, 42, 0.72)',
            backdropFilter: 'blur(6px)',
            color: '#f8fafc',
            fontSize: 12,
          }}
        >
          <strong>
            {activeIdx + 1}/{frames.length} · {cur.title}
          </strong>
          <span style={{ color: '#fbbf24', fontWeight: 700 }}>{Math.ceil(Math.max(0.1, cur.seconds - localT))}s</span>
        </div>

        {/* Bottom On-Screen Text + SFX Cue */}
        <div
          style={{
            position: 'absolute',
            bottom: 18,
            left: 14,
            right: 14,
            display: 'flex',
            flexDirection: 'column',
            gap: 6,
            alignItems: 'center',
          }}
        >
          {cur.text && (
            <div
              style={{
                padding: '9px 14px',
                borderRadius: 12,
                background: 'rgba(15, 23, 42, 0.85)',
                border: `1px solid ${cur.accent || '#e5a967'}`,
                color: '#fff8eb',
                fontWeight: 700,
                fontSize: 15,
                textAlign: 'center',
                boxShadow: '0 6px 20px rgba(0,0,0,0.35)',
              }}
            >
              {cur.text.replace(/^['"]|['"]$/g, '')}
            </div>
          )}
          {cur.sfx_label && (
            <span
              style={{
                fontSize: 11,
                color: '#e2e8f0',
                background: 'rgba(15, 23, 42, 0.65)',
                padding: '3px 10px',
                borderRadius: 999,
              }}
            >
              ♪ {cur.sfx_label}
            </span>
          )}
        </div>
      </div>

      {/* Interactive Player Controls & Scene Timeline */}
      <div style={{ maxWidth: 340, margin: '10px auto 0' }}>
        <div style={{ display: 'flex', gap: 4, marginBottom: 8 }}>
          {frames.map((f, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => jumpToScene(idx)}
              title={`${idx + 1}. ${f.title} (${f.seconds}s)`}
              style={{
                flex: Math.max(1, f.seconds || 1),
                height: 7,
                border: 0,
                borderRadius: 99,
                padding: 0,
                background: idx < activeIdx ? '#c88a55' : idx === activeIdx ? '#131b2e' : '#d8dce8',
              }}
            />
          ))}
        </div>
        <div className="controls" style={{ justifyContent: 'space-between', margin: 0 }}>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="secondary" type="button" onClick={() => setPlaying((p) => !p)} style={{ padding: '6px 12px', fontSize: 13 }}>
              {playing ? 'Pause' : 'Play'}
            </button>
            <button className="secondary" type="button" onClick={() => { setElapsed(0); setPlaying(true); }} style={{ padding: '6px 12px', fontSize: 13 }}>
              Restart
            </button>
          </div>
          <span className="hint" style={{ margin: 0 }}>
            {Math.floor(elapsed)}s / {totalSeconds}s
          </span>
        </div>
      </div>
    </div>
  );
}
