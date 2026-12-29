import React, { useEffect, useState } from 'react';
import { api, apiUrl, jsonReq } from '../api';
import type { Me, Order, Quality, Photo, Product, Project, StoryState } from '../types';
import { StoryboardAnimator, type AnimFrame } from './StoryboardAnimator';

const tiers = {
  standard: ['Standard','Wan 1.3B · Simple product shots'],
  high: ['High','Wan 5B · Detailed scenes and movement'],
  cinema: ['Cinema','Wan A14B · Complex scenes and character motion']
} as const;

export function StudioView({
  me,
  project,
  products,
  onBack,
  onRefreshProjects,
}: {
  me: Me;
  project: Project;
  products: Product[];
  onBack: () => void;
  onRefreshProjects: () => Promise<void>;
}) {
  const [selectedProd, setSelectedProd] = useState(project.product_id || '');
  const [verified, setVerified] = useState(project.product_verified);
  const [prodPhotos, setProdPhotos] = useState<Photo[]>([]);
  const [story, setStory] = useState<StoryState | null>(null);
  const [videoType, setVideoType] = useState('');
  const [duration, setDuration] = useState(15);
  const [theme, setTheme] = useState('');
  const [audience, setAudience] = useState('');
  const [goal, setGoal] = useState('');
  const [chatMsg, setChatMsg] = useState('');
  const [anim2d, setAnim2d] = useState<{ product_id: string | null; photo_ids: string[]; has_model?: boolean; frames: AnimFrame[] } | null>(null);
  const [animBusy, setAnimBusy] = useState(false);
  const [animProgress, setAnimProgress] = useState<{ pct: number; completed: number; total: number; current?: string } | null>(null);
  const [order, setOrder] = useState<Order>({ state: 'none', test_mode: true });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');

  const [quality,selectQuality] = useState<Quality>('standard');
  const [consent,setConsent] = useState('');
  const quoted = order.state==='quoted' && !!order.details?.quote_id && order.details.quality===quality;
  const confirmed = quoted && consent===order.details?.quote_id;
  const locked = !['none','quoted','failed'].includes(order.state);

  const chatLog = React.useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (chatLog.current) chatLog.current.scrollTop = chatLog.current.scrollHeight;
  }, [story?.messages.length]);

  async function loadStudio() {
    const o = await api<Order>(`/projects/${project.id}/order`);
    setOrder(o);
    selectQuality(o.details?.quality || "standard");setConsent("");
    if (verified) {
      const s = await api<StoryState>(`/projects/${project.id}/story`);
      if (s) {
        setStory(s);
        setVideoType(s.brief.video_type);
        setDuration(s.brief.duration_seconds || 15);
        setTheme(s.brief.theme);
        setAudience(s.brief.audience);
        setGoal(s.brief.goal);
      }
    }
  }

  useEffect(() => {
    const pid = selectedProd || project.product_id;
    if (!pid) {
      setProdPhotos([]);
      return;
    }
    api<Photo[]>(`/products/${pid}/photos`).then(setProdPhotos).catch(() => setProdPhotos([]));
  }, [selectedProd, project.product_id]);

  useEffect(() => {
    loadStudio().catch(e=>setNotice(String(e)));
  }, [project.id, verified]);

  useEffect(() => {
    if (!['queued', 'rendering','submitted','production','preparing','staged'].includes(order.state)) return;
    const t = setInterval(() => {
      api<Order>(`/projects/${project.id}/order`).then(setOrder).catch(() => {});
    }, 12000);
    return () => clearInterval(t);
  }, [order.state, project.id]);

  async function importAndVerify() {
    if (!selectedProd) return;
    setBusy(true);
    setNotice('');
    try {
      await api(`/projects/${project.id}/product`, jsonReq({ product_id: selectedProd }, 'PUT'));
      await api(`/projects/${project.id}/verify-product`, { method: 'POST' });
      setStory(null);
      setAnim2d(null);
      setVerified(true);
      if (verified) await loadStudio();
      await onRefreshProjects();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Verification failed');
    } finally {
      setBusy(false);
    }
  }

  async function persistBrief() {
    const brief = {video_type:videoType,duration_seconds:duration,theme,audience,goal};
    if (!story || Object.entries(brief).some(([key,value])=>story.brief[key as keyof typeof story.brief]!==value)) {
      await api(`/projects/${project.id}/brief`, jsonReq(brief, 'PUT'));
    }
  }

  async function saveBrief() {
    setBusy(true);
    setNotice('');
    try {
      await persistBrief();
      await loadStudio();
      setNotice('Brief saved.');
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Could not save brief');
    } finally {
      setBusy(false);
    }
  }

  async function sendChat() {
    if (!chatMsg.trim()) return;
    setBusy(true);
    setNotice('');
    try {
      await persistBrief();
      const turn = await api<{ auto_generate?: boolean }>(`/projects/${project.id}/chat`, jsonReq({ message: chatMsg }));
      setChatMsg('');
      await loadStudio();
      if (turn.auto_generate) {
        await api(`/projects/${project.id}/storyboard`, { method: 'POST' });
        setAnim2d(null);
        await loadStudio();
      }
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Chat request failed');
    } finally {
      setBusy(false);
    }
  }

  async function generateStoryboard() {
    setBusy(true);
    setNotice('');
    try {
      await persistBrief();
      await api(`/projects/${project.id}/storyboard`, { method: 'POST' });
      setAnim2d(null);
      await loadStudio();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Could not generate storyboard');
    } finally {
      setBusy(false);
    }
  }

  async function applyPixelChanges() {
    setAnimBusy(true);
    setAnimProgress({ pct: 0, completed: 0, total: story?.storyboard?.scenes.length || 0 });
    setNotice('');
    try {
      let res = await api<{
        state?: string;
        error?: string;
        result?: { pct?: number; completed?: number; total?: number; current?: string } | null;
        product_id?: string | null;
        photo_ids?: string[];
        has_model?: boolean;
        frames?: AnimFrame[];
      }>(`/projects/${project.id}/preview-2d`, { method: 'POST' });
      if (res.state === 'done' && res.frames) {
        setAnim2d({ product_id: res.product_id ?? null, photo_ids: res.photo_ids ?? [], has_model: res.has_model, frames: res.frames });
        setAnimProgress(null);
        return;
      }
      for (let i = 0; i < 180; i++) {
        await new Promise((r) => setTimeout(r, 1500));
        res = await api(`/projects/${project.id}/preview-2d/status`);
        if (res.result && typeof res.result.pct === 'number') {
          setAnimProgress({
            pct: res.result.pct,
            completed: res.result.completed ?? 0,
            total: res.result.total ?? (story?.storyboard?.scenes.length || 0),
            current: res.result.current,
          });
        }
        if (res.state === 'done' && res.frames) {
          setAnim2d({ product_id: res.product_id ?? null, photo_ids: res.photo_ids ?? [], has_model: res.has_model, frames: res.frames });
          setAnimProgress(null);
          return;
        }
        if (res.state === 'failed') {
          throw new Error(res.error || 'Could not build 2D animation');
        }
      }
      throw new Error('2D animation is taking longer than expected. Please retry in a moment.');
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Could not render 2D animated preview');
    } finally {
      setAnimBusy(false);
    }
  }

  async function orderAction(path: string) {
    setBusy(true);
    setNotice('');
    try {
      if (path === 'submit') {
        const status = await api<{accepting?: boolean}>('/production/access').catch(() => null);
        if (!status?.accepting) throw new Error('Studio submissions are temporarily unavailable. Your quote is saved.');
      }
      const options = path==='finalize' ? jsonReq({quality,storyboard_hash:story?.storyboard_hash})
        : path==='submit' ? jsonReq({confirmed,quote_id:consent}) : {method:'POST'};
      await api(`/projects/${project.id}/${path}`, options);
      setConsent('');
      setOrder(await api<Order>(`/projects/${project.id}/order`));
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Order action failed');
    } finally {
      setBusy(false);
    }
  }

  async function payLive() {
    setBusy(true);
    setNotice('');
    try {
      const checkout = await api<{ key: string; order_id: string; amount: number; currency: string }>(
        `/projects/${project.id}/checkout`,
        { method: 'POST' },
      );
      if (!document.querySelector('script[data-razorpay]')) {
        await new Promise<void>((resolve, reject) => {
          const s = document.createElement('script');
          s.src = 'https://checkout.razorpay.com/v1/checkout.js';
          s.dataset.razorpay = '1';
          s.onload = () => resolve();
          s.onerror = () => reject(new Error('Could not load Razorpay checkout.'));
          document.head.appendChild(s);
        });
      }
      const Razorpay = (window as unknown as { Razorpay: new (opts: unknown) => { open: () => void } }).Razorpay;
      new Razorpay({
        key: checkout.key,
        order_id: checkout.order_id,
        amount: checkout.amount,
        currency: checkout.currency,
        name: 'Voxora',
        description: project.name,
        handler: async (proof: { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string }) => {
          try {
            await api(`/projects/${project.id}/verify-payment`, jsonReq(proof));
            setOrder(await api<Order>(`/projects/${project.id}/order`));
          } catch (err) {
            setNotice(err instanceof Error ? err.message : 'Payment verification failed');
          }
        },
      }).open();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Could not start Razorpay checkout');
    } finally {
      setBusy(false);
    }
  }

  const activeProdId = selectedProd || project.product_id;

  return (
    <div>
      <button className="text-btn" onClick={onBack}>
        ← Back to Projects
      </button>
      <div className="card" style={{ padding: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
          <h2 style={{ margin: 0 }}>{project.name}</h2>
          <div className="controls" style={{ margin: 0, flex: 1, minWidth: 260, justifyContent: 'flex-end' }}>
            <select value={selectedProd} onChange={(e) => setSelectedProd(e.target.value)} style={{ flex: 1, maxWidth: 320 }}>
              <option value="">Select a saved product...</option>
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.photo_count} photos)
                </option>
              ))}
            </select>
            <button className="primary" disabled={locked || busy || !selectedProd} onClick={importAndVerify}>
              {verified ? 'Switch Product' : 'Open Storyboard Studio'}
            </button>
          </div>
        </div>
        {prodPhotos.length > 0 && (
          <div style={{ display: 'flex', gap: 8, overflowX: 'auto', marginTop: 12, paddingBottom: 4 }}>
            {prodPhotos.slice(0, 8).map((ph) => (
              <img
                key={ph.id}
                src={apiUrl(`/products/${activeProdId}/photos/${ph.id}`)}
                alt={ph.angle}
                style={{ width: 64, height: 64, objectFit: 'cover', borderRadius: 8, border: '1px solid #e2e8f0', flexShrink: 0 }}
              />
            ))}
          </div>
        )}
      </div>

      {verified && story && (
        <div className="studio-grid">
          <section className="card">
            <h2>Storyboard Studio</h2>
            {locked && <p>This storyboard is locked for production.</p>}
            <fieldset style={{border:0,padding:0,margin:0,minWidth:0}} disabled={locked || busy}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }}>
              <span>AI Understanding</span>
              <strong>{story.brief.understanding_pct}%</strong>
            </div>
            <div className="progress-wrap">
              <div className="progress-bar" style={{ width: `${story.brief.understanding_pct}%` }} />
            </div>

            <div className="form-2col" style={{ marginBottom: 12 }}>
              <label>
                Video Type
                <input value={videoType} onChange={(e) => setVideoType(e.target.value)} placeholder="Instagram reel, studio shoot..." />
              </label>
              <label>
                Duration (seconds)
                <input type="number" min={5} max={180} value={duration} onChange={(e) => setDuration(Number(e.target.value))} />
              </label>
              <label>
                Theme
                <input value={theme} onChange={(e) => setTheme(e.target.value)} placeholder="Luxury, energetic, minimal..." />
              </label>
              <label>
                Target Audience
                <input value={audience} onChange={(e) => setAudience(e.target.value)} placeholder="Festive shoppers, brides..." />
              </label>
            </div>
            <label>
              Goal
              <textarea style={{ minHeight: 68 }} value={goal} onChange={(e) => setGoal(e.target.value)} placeholder="What should viewers feel or do?" />
            </label>
            <div className="controls" style={{ marginTop: 4 }}>
              <button className="secondary" disabled={busy} onClick={saveBrief}>
                Save Brief
              </button>
            </div>

            <h3 style={{ marginTop: 18 }}>Creative Director Chat</h3>
            {story.brief.understanding_pct < 100 && <p className="hint">Still needed · {['video_type','duration','theme','audience','goal','key_angles','cta'].filter(k=>!story.brief.slots[k]).map(k=>k==='cta'?'call to action':k.replace('_',' ')).join(', ')}</p>}
            <div className="messages" ref={chatLog} aria-live="polite">
              {story.messages.map((m, i) => (
                <div key={i} className={`message ${m.role}`}>
                  <strong>{m.role === 'user' ? 'You' : 'Voxora AI'}</strong>
                  <p>{m.content}</p>
                </div>
              ))}
            </div>
            <textarea disabled={busy} maxLength={4000} value={chatMsg} onChange={(e) => setChatMsg(e.target.value)} placeholder="Describe shots, mood, or answer AI's question..." />
            <div className="controls">
              <button className="secondary" disabled={busy || !chatMsg.trim()} onClick={sendChat}>
                {busy ? "Working…" : "Send"}
              </button>
              <button className="primary" disabled={busy || story.brief.understanding_pct < 100} onClick={generateStoryboard}>
                Generate Storyboard
              </button>
            </div>
            </fieldset>
          </section>

          <section className="card">
            <h2>Storyboard Preview &amp; Billing</h2>
            {!story.storyboard ? (
              <p>Complete the creative conversation to unlock your custom storyboard, 2D animated preview, and live bill.</p>
            ) : (
              <>
                {story.storyboard_stale && !locked && <p role="status">Your brief or chat has changed. Generate a new storyboard to include your latest direction before confirming the price.</p>}
                <p>{story.storyboard.summary}</p>
                {((story.storyboard as { hook_strategy?: string; color_lighting?: string; music_style?: string }).hook_strategy ||
                  (story.storyboard as { color_lighting?: string }).color_lighting ||
                  (story.storyboard as { music_style?: string }).music_style) && (
                  <div className="profile" style={{ marginBottom: 10 }}>
                    {(story.storyboard as { hook_strategy?: string }).hook_strategy && (
                      <p><strong>Hook Strategy:</strong> {(story.storyboard as { hook_strategy?: string }).hook_strategy}</p>
                    )}
                    {(story.storyboard as { color_lighting?: string }).color_lighting && (
                      <p><strong>Color &amp; Lighting:</strong> {(story.storyboard as { color_lighting?: string }).color_lighting}</p>
                    )}
                    {(story.storyboard as { music_style?: string }).music_style && (
                      <p><strong>Music / Audio Arc:</strong> {(story.storyboard as { music_style?: string }).music_style}</p>
                    )}
                  </div>
                )}
                {story.storyboard.scenes.map((s, i) => {
                  const ext = s as { lighting?: string; sfx?: string; audio_mood?: string; render?: {materials?: string; motion?: string; surface?: string}; audio?: AnimFrame["audio"] };
                  return (
                    <div className="scene" key={i}>
                      <div className="scene-head">
                        <strong>
                          {i + 1}. {s.title}
                        </strong>
                        <span className="tier-pill">{s.seconds}s</span>
                      </div>
                      <p style={{ marginBottom: 8, color: 'var(--navy)' }}>{s.visual}</p>
                      {s.on_screen_text && !['none', 'n/a', 'null', '-'].includes(s.on_screen_text.trim().toLowerCase()) && (
                        <div style={{ fontSize: 12, color: '#92400e', marginBottom: 4 }}>
                          Text overlay: “{s.on_screen_text}”
                        </div>
                      )}
                      <small className="hint" style={{ display: 'block' }}>
                        Camera: {s.camera} · Angle: {s.product_angle}
                        {s.product_role && <div>Product · {s.product_role==='isolated'?'Shown alone':s.product_role==='interaction'?'In the action':'Off screen'}</div>}
                      </small>
                      {ext.render && (
                        <small className="hint" style={{ display: 'block' }}>
                          {ext.render.materials && <div>Materials · {ext.render.materials}</div>}
                          {ext.render.motion && <div>Motion · {ext.render.motion}</div>}
                        </small>
                      )}
                      {ext.audio && (
                        <div style={{ fontSize: 13, lineHeight: 1.6, marginBlock: 8 }}>
                          {ext.audio.dialogue.map((line,k) => <div key={k}>
                            <b>{line.speaker} · {line.voice} · {line.language} · {line.start}–{line.end}s</b> “{line.text}” {line.delivery}
                          </div>)}
                          <div>Music · {ext.audio.music} {ext.audio.music !== 'silence' && ` · ${ext.audio.music_db} dBFS · ${ext.audio.duck_db} dB during speech`}</div>
                          {ext.audio.effects.map((fx,k) => <div key={k}>FX · {fx.start}–{fx.end}s · {fx.cue} · {fx.db} dBFS</div>)}
                        </div>
                      )}
                      {(ext.lighting || ext.sfx || ext.audio_mood) && (
                        <small className="hint" style={{ display: 'block' }}>
                          {ext.lighting ? `Lighting: ${ext.lighting}` : ''}
                          {ext.lighting && (ext.sfx || ext.audio_mood) ? ' · ' : ''}
                          {ext.sfx ? `SFX: ${ext.sfx}` : ext.audio_mood ? `Audio: ${ext.audio_mood}` : ''}
                        </small>
                      )}
                    </div>
                  );
                })}

                <div className="controls">
                  <button className="primary" disabled={busy || animBusy} onClick={applyPixelChanges}>
                    {animBusy ? `Crafting 2D Animation… ${animProgress?.pct ?? 0}%` : 'Preview 2D Animated Storyboard'}
                  </button>
                </div>

                {animBusy && animProgress && (
                  <div className="profile" style={{ marginBottom: 12 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, marginBottom: 6 }}>
                      <strong>
                        Generating scenes with Claude ({animProgress.completed}/{animProgress.total || story.storyboard.scenes.length})
                      </strong>
                      <span>{animProgress.pct}%</span>
                    </div>
                    <div style={{ height: 8, borderRadius: 99, background: '#e2e8f0', overflow: 'hidden' }}>
                      <div
                        style={{
                          width: `${Math.max(4, animProgress.pct)}%`,
                          height: '100%',
                          background: 'linear-gradient(90deg, #131b2e, #c88a55)',
                          transition: 'width 0.35s ease',
                        }}
                      />
                    </div>
                    {animProgress.current && (
                      <small className="hint" style={{ display: 'block', marginTop: 6 }}>
                        Latest completed: {animProgress.current}
                      </small>
                    )}
                  </div>
                )}

                {anim2d && anim2d.frames.length > 0 && (
                  <StoryboardAnimator productId={anim2d.product_id} photoIds={anim2d.photo_ids} hasModel={anim2d.has_model} frames={anim2d.frames} />
                )}

                <h3>Video generation</h3>
                {locked ? <div className="bill-box">
                  <strong>{order.details?.quality ? tiers[order.details.quality][0] : "Confirmed order"} · ₹{((order.amount_paise||0)/100).toFixed(2)}</strong>
                </div> : story.quality_quotes ? <>
                  <fieldset className="quality-options" disabled={busy}>
                    <legend>Choose production quality</legend>
                    {(Object.keys(tiers) as Quality[]).map(k=><label key={k} className={quality===k?'chosen':''}>
                      <input type="radio" name="quality" checked={quality===k} onChange={()=>{selectQuality(k);setConsent('');}}/>
                      <span><strong>{tiers[k][0]}</strong><small>{tiers[k][1]}</small></span>
                      <strong>₹{story.quality_quotes![k].amount_inr.toLocaleString('en-IN')}</strong>
                    </label>)}
                  </fieldset>
                  <p className="hint">{story.quote.seconds}s · {story.quote.scene_count} scenes · 1080 × 1920 export at 30 fps {story.quote.test_mode?'· Test mode':''}</p>
                  {quoted ? <>
                    <label className="generation-consent">
                      <input type="checkbox" checked={confirmed} disabled={busy} onChange={e=>setConsent(e.target.checked?order.details!.quote_id!:'')}/>
                      <span>I approve this storyboard and confirm {tiers[quality][0]} video generation for ₹{((order.amount_paise||0)/100).toLocaleString('en-IN')}. Payment is due after I accept the preview.</span>
                    </label>
                    <button className="primary" disabled={busy||!confirmed||story.storyboard_stale} onClick={()=>orderAction('submit')}>Submit for studio review</button>
                  </> : <button className="primary" disabled={busy||story.storyboard_stale} onClick={()=>orderAction('finalize')}>Lock {tiers[quality][0]} quote</button>}
                </> : <p>Pricing is unavailable. Reload Studio before submitting.</p>}
                {['queued', 'rendering','submitted','production','preparing','staged'].includes(order.state) && <p>{order.state==='submitted'?'Your request is with the studio for review.':'Your video is in production.'} We’ll notify you when your preview is ready.</p>}
                {order.state === 'review' && <p role="status">Your video is ready to preview.</p>}
                {order.state === 'failed' && (
                  <div>
                    <p style={{ color: '#c62828' }}>{order.issue}</p>
                  </div>
                )}
                {['review', 'awaiting_payment', 'paid'].includes(order.state) && (
                  <div>
                    <video className="video-box" controls src={apiUrl(`/projects/${project.id}/preview`)} />
                    {order.state === 'review' && (
                      <button className="primary" style={{ marginTop: 10 }} onClick={() => orderAction('accept')}>
                        Accept Watermarked Preview
                      </button>
                    )}
                  </div>
                )}
                {order.state === 'awaiting_payment' && (
                  <div className="controls">
                    <strong>Amount Due: ₹{((order.amount_paise || 0) / 100).toFixed(2)}</strong>
                    {order.test_mode ? (
                      <button className="primary" onClick={() => orderAction('test-pay')}>
                        Simulate Payment (Test Mode)
                      </button>
                    ) : (
                      <button className="primary" disabled={busy} onClick={payLive}>
                        Pay Securely with Razorpay
                      </button>
                    )}
                  </div>
                )}
                {order.state === 'paid' && (
                  <a className="primary download-btn" href={apiUrl(`/projects/${project.id}/final`)}>
                    Download Clean Final Video
                  </a>
                )}
              </>
            )}
          </section>
        </div>
      )}

      {notice && (
        <div className="notice" role="status">
          {notice}
        </div>
      )}
    </div>
  );
}
