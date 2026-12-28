import React, { useEffect, useMemo, useRef, useState } from 'react';
import { apiUrl } from '../api';
import { ModelViewer } from './ModelViewer';

export type SceneAudio = {
  dialogue: {speaker:string; voice:string; language:string; text:string; delivery:string; start:number; end:number}[];
  effects: {cue:string; start:number; end:number; db:number}[];
  music:string; music_db:number; duck_db:number;
};

export type AnimFrame = {
  audio?: SceneAudio;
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

  // Preview speech and timed effects. Final music comes from the recorded mix.
  const position = useRef(0);
  position.current = localT;
  useEffect(() => {
    if (!cur || !soundOn || !playing) return;
    const ctx = audioCtxRef.current;
    const timers: number[] = [];
    const elapsedAtStart = position.current;
    const at = (when:number, action:()=>void) => {
      timers.push(window.setTimeout(action, Math.max(0, when-elapsedAtStart)*1000));
    };
    const stop = () => {
      timers.forEach(id=>window.clearTimeout(id));
      window.speechSynthesis?.cancel();
    };
    if (cur.audio) {
      for (const effect of cur.audio.effects) {
        if (ctx && effect.start >= elapsedAtStart - .1) at(effect.start, () => {
          const cue = effect.cue.toLowerCase().match(/tick|click|shimmer|chime/)?.[0];
          if (cue) playCueSfx(ctx, cue);
        });
      }
      for (const line of cur.audio.dialogue) {
        if (line.end <= elapsedAtStart || !window.speechSynthesis) continue;
        at(line.start, () => {
          const u = new SpeechSynthesisUtterance(line.text);
          u.lang = line.language;
          const voices = window.speechSynthesis.getVoices().filter(v => v.lang.split('-')[0] === line.language.split('-')[0]);
          const names = line.voice === 'male' ? /\b(male|rishi|ravi|daniel|alex|david|mark|aaron|fred)\b/i
            : line.voice === 'female' ? /\b(female|veena|heera|samantha|zira|karen|moira|victoria)\b/i : null;
          const match = voices.find(v => names?.test(v.name));
          if (match) u.voice = match;
          window.speechSynthesis.speak(u);
        });
        at(line.end, () => window.speechSynthesis.cancel());
      }
      return stop;
    }
    if (ctx) {
      if (cur.sfx_cue && cur.sfx_cue !== 'none') {
        playCueSfx(ctx, cur.sfx_cue);
      }
    }
    const line = (cur.narration || '').trim();
    if (line && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(line);
      u.rate = 0.96;
      u.pitch = cur.voice_gender === 'male' ? 0.88 : 1.08;
      window.speechSynthesis.speak(u);
    }
    return stop;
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
          {cur.svg_markup && (
            <div
              className="anim-svg-wrap"
              style={{ position: 'absolute', inset: 0, width: '100%', height: '100%' }}
              dangerouslySetInnerHTML={{ __html: cur.svg_markup }}
            />
          )}

          {/* Real Jewelry 3D Model (or fallback Product Photo) inside Macro / Unboxing / CTA scenes */}
          {cur.use_product_photo && productId && (hasModel || photoUrl) && (
            <div
              style={{
                position: 'absolute',
                bottom: 104,
                right: 18,
                width: 124,
                height: 124,
                borderRadius: 999,
                overflow: 'hidden',
                border: `2px solid ${cur.accent || '#e5a967'}`,
                boxShadow: `0 0 36px ${cur.accent || '#e5a967'}55`,
                background: '#181426',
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
