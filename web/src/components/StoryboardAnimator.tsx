import React, { useEffect, useMemo, useRef, useState } from 'react';
import { apiUrl } from '../api';
import { ModelViewer } from './ModelViewer';

export type AnimFrame = {
  title: string;
  seconds: number;
  motif: string;
  camera_motion: string;
  use_product_photo: boolean;
  text: string;
  narration?: string;
  voice_gender?: string;
  sfx_label: string;
  sfx_cue?: string;
  bg_top: string;
  bg_bottom: string;
  accent: string;
  svg_markup?: string;
  model_used?: string;
};

function playCueSfx(ctx: AudioContext, cue: string) {
  const now = ctx.currentTime;
  if (cue === 'tick') {
    for (let i = 0; i < 3; i++) {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.frequency.value = 1100;
      g.gain.setValueAtTime(0.06, now + i * 0.45);
      g.gain.exponentialRampToValueAtTime(0.001, now + i * 0.45 + 0.04);
      osc.connect(g).connect(ctx.destination);
      osc.start(now + i * 0.45);
      osc.stop(now + i * 0.45 + 0.05);
    }
  } else if (cue === 'click') {
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = 'triangle';
    osc.frequency.setValueAtTime(420, now);
    osc.frequency.exponentialRampToValueAtTime(140, now + 0.07);
    g.gain.setValueAtTime(0.14, now);
    g.gain.exponentialRampToValueAtTime(0.001, now + 0.08);
    osc.connect(g).connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.09);
  } else if (cue === 'shimmer' || cue === 'chime') {
    const notes = cue === 'shimmer' ? [880, 1108.73, 1318.51, 1760] : [523.25, 659.25, 783.99];
    notes.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.value = freq;
      g.gain.setValueAtTime(0.045, now + idx * 0.09);
      g.gain.exponentialRampToValueAtTime(0.0008, now + idx * 0.09 + 0.65);
      osc.connect(g).connect(ctx.destination);
      osc.start(now + idx * 0.09);
      osc.stop(now + idx * 0.09 + 0.7);
    });
  }
}

export function StoryboardAnimator({
  productId,
  photoIds,
  hasModel = false,
  frames,
}: {
  productId: string | null;
  photoIds: string[];
  hasModel?: boolean;
  frames: AnimFrame[];
}) {
  const [playing, setPlaying] = useState(true);
  const [soundOn, setSoundOn] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const lastAudioSceneRef = useRef<number>(-1);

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

  const cur = frames[activeIdx];

  // Trigger scene SFX + voiceover + warm ambient pad when sound is enabled
  useEffect(() => {
    if (!cur || !soundOn || !playing) {
      lastAudioSceneRef.current = -1;
      window.speechSynthesis?.cancel();
      return;
    }
    if (lastAudioSceneRef.current === activeIdx) return;
    lastAudioSceneRef.current = activeIdx;
    const ctx = audioCtxRef.current;
    if (ctx) {
      if (cur.sfx_cue && cur.sfx_cue !== 'none') {
        playCueSfx(ctx, cur.sfx_cue);
      }
      // Subtle warm ambient pad per scene so transitions feel continuous
      const padOsc = ctx.createOscillator();
      const padGain = ctx.createGain();
      padOsc.type = 'sine';
      padOsc.frequency.value = activeIdx % 2 === 0 ? 220 : 261.63;
      padGain.gain.setValueAtTime(0.001, ctx.currentTime);
      padGain.gain.linearRampToValueAtTime(0.018, ctx.currentTime + 0.4);
      padGain.gain.exponentialRampToValueAtTime(0.0008, ctx.currentTime + Math.max(1.2, cur.seconds - 0.2));
      padOsc.connect(padGain).connect(ctx.destination);
      padOsc.start(ctx.currentTime);
      padOsc.stop(ctx.currentTime + Math.max(1.3, cur.seconds));
    }
    const line = (cur.narration || '').trim();
    if (line && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(line);
      u.rate = 0.96;
      u.pitch = cur.voice_gender === 'male' ? 0.88 : 1.08;
      window.speechSynthesis.speak(u);
    }
  }, [activeIdx, soundOn, playing, cur]);

  if (!frames.length || !cur) return null;

  const toggleSound = () => {
    if (!soundOn) {
      const AC = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (AC && !audioCtxRef.current) audioCtxRef.current = new AC();
      void audioCtxRef.current?.resume();
      setSoundOn(true);
    } else {
      window.speechSynthesis?.cancel();
      setSoundOn(false);
    }
  };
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
              <radialGradient id="warmGlow" cx="50%" cy="42%" r="58%">
                <stop offset="0%" stopColor={cur.accent || '#e5a967'} stopOpacity="0.45" />
                <stop offset="60%" stopColor={cur.accent || '#e5a967'} stopOpacity="0.12" />
                <stop offset="100%" stopColor="#000000" stopOpacity="0" />
              </radialGradient>
              <linearGradient id="goldRim" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stopColor="#fde68a" />
                <stop offset="50%" stopColor={cur.accent || '#e5a967'} />
                <stop offset="100%" stopColor="#92400e" />
              </linearGradient>
              <radialGradient id="vignette" cx="50%" cy="50%" r="70%">
                <stop offset="60%" stopColor="#000" stopOpacity="0" />
                <stop offset="100%" stopColor="#000" stopOpacity="0.55" />
              </radialGradient>
            </defs>
            <rect width="360" height="640" fill="url(#warmGlow)" />

            {/* Floating golden bokeh particles */}
            {[0, 1, 2, 3, 4, 5, 6, 7].map((p) => {
              const bx = 35 + ((p * 47 + activeIdx * 31) % 290);
              const by = 90 + ((p * 83 - Math.round(elapsed * 22) + 600) % 450);
              const br = 2 + (p % 4) * 1.4;
              return <circle key={p} cx={bx} cy={by} r={br} fill={cur.accent || '#f5c27b'} opacity={0.28 + 0.35 * Math.sin(elapsed * 3 + p)} />;
            })}

            {/* Scene-specific detailed 2D articulated vector illustration */}
            {cur.motif === 'waiting_watch' && (
              <g>
                {/* Detailed Hallway Background: wooden door, warm wall sconce, velvet drapes */}
                <rect x="26" y="48" width="308" height="510" rx="8" fill="#181224" stroke="url(#goldRim)" strokeWidth="1.5" opacity="0.6" />
                <rect x="210" y="95" width="98" height="390" rx="4" fill="#23162b" stroke="url(#goldRim)" strokeWidth="1" opacity="0.7" />
                <circle cx="290" cy="295" r="5" fill="url(#goldRim)" />
                {/* Wall sconce lamp with flickering glow */}
                <circle cx="115" cy="140" r={28 + Math.sin(elapsed * 5) * 3} fill={cur.accent} opacity="0.18" />
                <path d="M105,148 L125,148 L120,130 L110,130 Z" fill="#fde68a" opacity="0.85" />
                <path d="M0,0 L78,0 Q56,260 88,640 L0,640 Z" fill="#3b0d22" opacity="0.9" />
                <path d="M78,0 Q56,260 88,640" stroke="url(#goldRim)" strokeWidth="1.5" fill="none" opacity="0.55" />

                {/* Husband with subtle breathing & head glance */}
                <g transform={`translate(0, ${(Math.sin(elapsed * 2.2) * 2).toFixed(1)})`}>
                  {/* Blazer torso + lapels + white collar */}
                  <path d="M112,475 L124,295 Q182,272 242,295 L254,475 Z" fill="#0f172a" stroke="url(#goldRim)" strokeWidth="1.2" />
                  <polygon points="164,282 183,332 202,282" fill="#f1f5f9" />
                  <polygon points="162,282 174,342 154,328" fill="#1e293b" />
                  <polygon points="204,282 192,342 212,328" fill="#1e293b" />
                  {/* Neck */}
                  <rect x="171" y="255" width="24" height="30" rx="8" fill="#d49b78" />
                  {/* Head + styled hair + beard + expressive eyes looking down at watch */}
                  <g transform={`rotate(${(3 + Math.sin(elapsed * 2) * 2).toFixed(1)} 183 228)`}>
                    <ellipse cx="183" cy="222" rx="31" ry="37" fill="#dba380" />
                    {/* Styled hair */}
                    <path d="M151,214 Q150,174 185,174 Q220,176 215,214 Q206,192 183,193 Q162,193 151,214 Z" fill="#18181b" />
                    {/* Light trimmed beard & jawline */}
                    <path d="M154,230 Q183,266 212,230 Q210,256 183,261 Q156,256 154,230 Z" fill="#27272a" opacity="0.72" />
                    {/* Eyebrows & eyes glancing down-right */}
                    <path d="M166,210 Q173,207 179,210" stroke="#18181b" strokeWidth="2.2" fill="none" strokeLinecap="round" />
                    <path d="M189,210 Q196,207 202,210" stroke="#18181b" strokeWidth="2.2" fill="none" strokeLinecap="round" />
                    <circle cx="174" cy="218" r="2.6" fill="#0f172a" />
                    <circle cx="196" cy="218" r="2.6" fill="#0f172a" />
                    <path d="M177,242 Q184,244 191,241" stroke="#8c543e" strokeWidth="2" fill="none" strokeLinecap="round" />
                  </g>
                  {/* Articulated arm checking watch */}
                  <g transform={`rotate(${(Math.sin(elapsed * 2.6) * 2.5).toFixed(1)} 132 308)`}>
                    <path d="M128,308 L142,364 L198,348" stroke="#162038" strokeWidth="22" strokeLinecap="round" strokeLinejoin="round" fill="none" />
                    {/* Hand */}
                    <ellipse cx="206" cy="346" rx="11" ry="8" fill="#dba380" />
                    {/* Watch face + ticking hand */}
                    <circle cx="192" cy="349" r="18" fill="#0b132b" stroke="url(#goldRim)" strokeWidth="2.8" />
                    <line
                      x1="192"
                      y1="349"
                      x2={192 + Math.cos(elapsed * 6 - Math.PI / 2) * 11}
                      y2={349 + Math.sin(elapsed * 6 - Math.PI / 2) * 11}
                      stroke="#fbbf24"
                      strokeWidth="2.2"
                      strokeLinecap="round"
                    />
                    <line x1="192" y1="349" x2="192" y2="339" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" />
                  </g>
                </g>
              </g>
            )}

            {cur.motif === 'velvet_box_open' && (
              <g>
                {/* Vanity table surface + candle with flickering flame */}
                <rect x="0" y="410" width="360" height="230" fill="#1a1120" />
                <line x1="0" y1="410" x2="360" y2="410" stroke="url(#goldRim)" strokeWidth="1.2" opacity="0.45" />
                <rect x="44" y="348" width="24" height="62" rx="4" fill="#fef3c7" opacity="0.88" />
                <ellipse cx="56" cy={334 + Math.sin(elapsed * 9) * 1.5} rx="6" ry="11" fill="#fbbf24" />
                <circle cx="56" cy="334" r={24 + Math.sin(elapsed * 8) * 4} fill="#fbbf24" opacity="0.22" />
                {/* Velvet box base + satin cushion + gold clasp */}
                <ellipse cx="180" cy="448" rx="125" ry="20" fill="#000" opacity="0.4" />
                <rect x="76" y="340" width="208" height="92" rx="16" fill="#3b0d22" stroke="url(#goldRim)" strokeWidth="2.5" />
                <rect x="166" y="340" width="28" height="10" rx="3" fill="url(#goldRim)" />
                <polygon points="100,340 260,340 295,175 65,175" fill="url(#warmGlow)" opacity={0.35 + ease * 0.45} />
                <g transform={`translate(180, 340) rotate(${-12 - ease * 64}) translate(-180, -340)`}>
                  <rect x="76" y="270" width="208" height="70" rx="16" fill="#521230" stroke="url(#goldRim)" strokeWidth="2.5" />
                </g>
              </g>
            )}

            {(cur.motif === 'earring_wear' || cur.motif === 'mirror_touch') && (
              <g>
                {/* Bedroom vanity background + warm table lamp */}
                <rect x="0" y="455" width="360" height="185" fill="#181020" />
                <circle cx="48" cy="380" r={30 + Math.sin(elapsed * 4) * 3} fill="#fbbf24" opacity="0.18" />
                <rect x="40" y="410" width="16" height="45" rx="3" fill="url(#goldRim)" opacity="0.65" />
                {/* Ornate illuminated vanity mirror */}
                <ellipse cx="176" cy="278" rx="118" ry="164" fill="rgba(255,248,235,0.07)" stroke="url(#goldRim)" strokeWidth="5" />
                <ellipse cx="176" cy="278" rx="106" ry="152" fill="none" stroke="url(#goldRim)" strokeWidth="1.2" opacity="0.65" />
                <line x1="110" y1="192" x2="152" y2="150" stroke="#fff" strokeWidth="3" strokeLinecap="round" opacity="0.22" />
                <line x1="110" y1="218" x2="172" y2="156" stroke="#fff" strokeWidth="2" strokeLinecap="round" opacity="0.16" />

                {/* Woman with detailed hair, face, festive attire, earring & articulated hand */}
                <g transform={`translate(0, ${(Math.sin(elapsed * 2) * 1.8).toFixed(1)})`}>
                  {/* Back hair bun & flowing hair */}
                  <circle cx="145" cy="222" r="24" fill="#18181b" />
                  <path d="M138,236 Q134,305 148,332 L212,332 Q222,295 214,235 Z" fill="#18181b" />
                  {/* Saree / festive blouse */}
                  <path d="M114,436 Q124,316 178,316 Q232,316 242,436 Z" fill="#6b1d3a" stroke="url(#goldRim)" strokeWidth="1.5" />
                  <path d="M132,330 Q178,395 224,335" stroke="url(#goldRim)" strokeWidth="3" fill="none" opacity="0.8" />
                  {/* Neck */}
                  <rect x="167" y="280" width="22" height="40" rx="8" fill="#dfb08e" />
                  {/* Face */}
                  <ellipse cx="178" cy="246" rx="29" ry="35" fill="#e6b898" />
                  {/* Front hair sweep */}
                  <path d="M148,240 Q150,202 182,204 Q212,206 208,242 Q196,218 176,220 Q158,222 148,240 Z" fill="#18181b" />
                  {/* Eyes, brows, soft smile */}
                  <path d="M162,238 Q169,235 174,238" stroke="#18181b" strokeWidth="1.8" fill="none" />
                  <path d="M185,238 Q191,235 197,238" stroke="#18181b" strokeWidth="1.8" fill="none" />
                  <circle cx="169" cy="244" r="2.3" fill="#0f172a" />
                  <circle cx="191" cy="244" r="2.3" fill="#0f172a" />
                  <path d="M172,264 Q179,269 187,264" stroke="#b55d5d" strokeWidth="2" fill="none" strokeLinecap="round" />
                  {/* Glowing drop earring on ear */}
                  <circle cx="209" cy="256" r="5" fill="url(#goldRim)" />
                  <circle cx="209" cy="264" r="4" fill="#fbbf24" />
                  <path
                    d={`M209,${244 - Math.sin(elapsed * 4) * 2.5} L211,256 L223,258 L211,260 L209,${272 + Math.sin(elapsed * 4) * 2.5} L207,260 L195,258 L207,256 Z`}
                    fill="#fffbeb"
                  />
                  {/* Articulated arm + forearm + fingers gently reaching to touch earring */}
                  <g transform={`rotate(${(-8 + ease * 8).toFixed(1)} 232 348)`}>
                    <path d="M228,348 L252,334 L224,274" stroke="#e6b898" strokeWidth="11" strokeLinecap="round" strokeLinejoin="round" fill="none" />
                    <circle cx="222" cy="268" r="5.5" fill="#e6b898" />
                  </g>
                </g>
              </g>
            )}

            {(cur.motif === 'walking_out' || cur.motif === 'couple_smile') && (
              <g>
                {/* Warm arched doorway + floor perspective */}
                <path d="M78,535 L78,162 Q180,80 282,162 L282,535" fill="rgba(229,169,103,0.14)" stroke="url(#goldRim)" strokeWidth="2.5" />
                <line x1="20" y1="535" x2="340" y2="535" stroke="url(#goldRim)" strokeWidth="1.2" opacity="0.4" />
                {/* Wife walking / standing gracefully */}
                <g transform={`translate(${cur.motif === 'walking_out' ? -28 + ease * 46 : -6}, ${(cur.motif === 'walking_out' ? Math.abs(Math.sin(elapsed * 7)) * -4 : 0).toFixed(1)})`}>
                  <circle cx="148" cy="222" r="24" fill="#18181b" />
                  <ellipse cx="152" cy="224" rx="20" ry="25" fill="#e6b898" />
                  <path d="M132,216 Q152,196 172,218" fill="#18181b" />
                  <path d="M114,475 L128,262 Q152,250 176,262 L192,475 Z" fill="#6b1d3a" stroke="url(#goldRim)" strokeWidth="1.5" />
                  {/* Swaying arm */}
                  <path
                    d={`M128,280 Q116,330 ${126 + Math.sin(elapsed * 5) * 8},368`}
                    stroke="#e6b898"
                    strokeWidth="9"
                    strokeLinecap="round"
                    fill="none"
                  />
                </g>
                {cur.motif === 'couple_smile' && (
                  <g transform={`translate(${18 - ease * 14}, 0)`}>
                    <ellipse cx="222" cy="214" rx="22" ry="27" fill="#dba380" />
                    <path d="M200,206 Q222,182 244,206" fill="#18181b" />
                    {/* Warm smile */}
                    <path d="M214,228 Q222,235 230,228" stroke="#8c543e" strokeWidth="2.2" fill="none" strokeLinecap="round" />
                    <path d="M184,475 L194,254 Q222,240 250,254 L260,475 Z" fill="#0f172a" stroke="url(#goldRim)" strokeWidth="1.2" />
                  </g>
                )}
              </g>
            )}

            {cur.motif === 'jewelry_macro' && (
              <g>
                {/* Velvet display pedestal & warm spotlight rays */}
                <polygon points="180,40 315,430 45,430" fill="url(#warmGlow)" opacity="0.55" />
                <ellipse cx="180" cy="435" rx="115" ry="26" fill="#3b0d22" stroke="url(#goldRim)" strokeWidth="2" />
                <ellipse cx="180" cy="428" rx="92" ry="18" fill="#521230" />
                {/* Orbiting sparkle stars */}
                {[0, 1, 2, 3].map((s) => {
                  const ang = elapsed * 0.9 + (s * Math.PI) / 2;
                  const sx = 180 + Math.cos(ang) * 116;
                  const sy = 285 + Math.sin(ang) * 95;
                  return (
                    <path
                      key={s}
                      d={`M${sx},${sy - 9} L${sx + 2.5},${sy - 2.5} L${sx + 9},${sy} L${sx + 2.5},${sy + 2.5} L${sx},${sy + 9} L${sx - 2.5},${sy + 2.5} L${sx - 9},${sy} L${sx - 2.5},${sy - 2.5} Z`}
                      fill="#fffbeb"
                      opacity={0.45 + 0.45 * Math.sin(elapsed * 4 + s)}
                    />
                  );
                })}
              </g>
            )}

            {cur.motif === 'boutique_cta' && (
              <g>
                <rect x="24" y="34" width="312" height="572" rx="20" fill="none" stroke="url(#goldRim)" strokeWidth="2" opacity="0.75" />
                <rect x="34" y="44" width="292" height="552" rx="14" fill="none" stroke="url(#goldRim)" strokeWidth="0.9" opacity="0.45" />
                <polygon points="180,95 305,410 55,410" fill="url(#warmGlow)" opacity="0.45" />
                <circle cx="180" cy="295" r="126" fill="none" stroke="url(#goldRim)" strokeWidth="1.2" strokeDasharray="4 6" opacity="0.6" />
              </g>
            )}

            {/* Cinematic vignette */}
            <rect width="360" height="640" fill="url(#vignette)" pointerEvents="none" />
          </svg>
          )}

          {/* Real Jewelry 3D Model (or fallback Product Photo) inside Macro / Unboxing / CTA scenes */}
          {cur.use_product_photo && productId && (hasModel || photoUrl) && (
            <div
              style={{
                position: cur.svg_markup ? 'absolute' : 'relative',
                bottom: cur.svg_markup ? 104 : undefined,
                right: cur.svg_markup ? 18 : undefined,
                width: cur.svg_markup ? 124 : cur.motif === 'velvet_box_open' ? 148 : 216,
                height: cur.svg_markup ? 124 : cur.motif === 'velvet_box_open' ? 148 : 216,
                borderRadius: cur.svg_markup ? 999 : 20,
                overflow: 'hidden',
                border: `2px solid ${cur.accent || '#e5a967'}`,
                boxShadow: `0 0 36px ${cur.accent || '#e5a967'}55`,
                background: '#181426',
                transform: !cur.svg_markup && cur.motif === 'velvet_box_open' ? `translateY(${24 - ease * 36}px) scale(${0.8 + ease * 0.25})` : 'none',
              }}
            >
              {hasModel ? (
                <ModelViewer productId={productId} compact />
              ) : (
                photoUrl && <img src={photoUrl} alt={cur.title} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
              )}
              {/* Shimmer sweep */}
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  pointerEvents: 'none',
                  background: 'linear-gradient(120deg, transparent 30%, rgba(255,255,255,0.28) 50%, transparent 70%)',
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
          {cur.narration && (
            <div style={{ fontSize: 12, color: '#fef3c7', textAlign: 'center', fontStyle: 'italic', textShadow: '0 1px 4px #000' }}>
              “{cur.narration}”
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
            <button className="secondary" type="button" onClick={toggleSound} style={{ padding: '6px 12px', fontSize: 13 }}>
              {soundOn ? '🔊 Sound On' : '🔇 Sound Off'}
            </button>
          </div>
          <span className="hint" style={{ margin: 0 }}>
            {Math.floor(elapsed)}s / {totalSeconds}s · {cur.model_used ? `AI: ${cur.model_used}` : 'Built-in 2D'}
          </span>
        </div>
      </div>
    </div>
  );
}
