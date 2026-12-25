import React, { useEffect, useState } from 'react';
import { api, apiUrl, jsonReq } from '../api';
import type { JobStatus, Me, Order, Photo, Product, Project, StoryState } from '../types';
import { StoryboardAnimator, type AnimFrame } from './StoryboardAnimator';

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
  const [pixelJob, setPixelJob] = useState<JobStatus>({ state: 'none' });
  const [pixelVersion, setPixelVersion] = useState(0);
  const [anim2d, setAnim2d] = useState<{ product_id: string | null; photo_ids: string[]; has_model?: boolean; frames: AnimFrame[] } | null>(null);
  const [order, setOrder] = useState<Order>({ state: 'none', test_mode: true });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');

  async function loadStudio() {
    const o = await api<Order>(`/projects/${project.id}/order`);
    setOrder(o);
    if (verified) {
      const s = await api<StoryState>(`/projects/${project.id}/story`).catch(() => null);
      if (s) {
        setStory(s);
        setVideoType(s.brief.video_type);
        setDuration(s.brief.duration_seconds || 15);
        setTheme(s.brief.theme);
        setAudience(s.brief.audience);
        setGoal(s.brief.goal);
      }
      const px = await api<JobStatus>(`/projects/${project.id}/pixel-preview/status`).catch(() => ({ state: 'none' }));
      setPixelJob(px);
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
    loadStudio();
  }, [project.id, verified]);

  useEffect(() => {
    if (!['queued', 'running'].includes(pixelJob.state)) return;
    const t = setInterval(async () => {
      const st = await api<JobStatus>(`/projects/${project.id}/pixel-preview/status`).catch(() => null);
      if (st) {
        setPixelJob(st);
        if (st.state === 'done') setPixelVersion((v) => v + 1);
      }
    }, 1500);
    return () => clearInterval(t);
  }, [pixelJob.state, project.id]);

  useEffect(() => {
    if (!['queued', 'rendering'].includes(order.state)) return;
    const t = setInterval(() => {
      api<Order>(`/projects/${project.id}/order`).then(setOrder).catch(() => {});
    }, 2000);
    return () => clearInterval(t);
  }, [order.state, project.id]);

  async function importAndVerify() {
    if (!selectedProd) return;
    setBusy(true);
    setNotice('');
    try {
      await api(`/projects/${project.id}/product`, jsonReq({ product_id: selectedProd }, 'PUT'));
      await api(`/projects/${project.id}/verify-product`, { method: 'POST' });
      setVerified(true);
      await onRefreshProjects();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Verification failed');
    } finally {
      setBusy(false);
    }
  }

  async function saveBrief() {
    setBusy(true);
    setNotice('');
    try {
      await api(`/projects/${project.id}/brief`, jsonReq({ video_type: videoType, duration_seconds: duration, theme, audience, goal }, 'PUT'));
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
      const turn = await api<{ auto_generate?: boolean }>(`/projects/${project.id}/chat`, jsonReq({ message: chatMsg }));
      setChatMsg('');
      if (turn.auto_generate) {
        await api(`/projects/${project.id}/storyboard`, { method: 'POST' });
      }
      await loadStudio();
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
      await api(`/projects/${project.id}/storyboard`, { method: 'POST' });
      await loadStudio();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Could not generate storyboard');
    } finally {
      setBusy(false);
    }
  }

  async function applyPixelChanges() {
    setBusy(true);
    setNotice('');
    try {
      const anim = await api<{ product_id: string | null; photo_ids: string[]; has_model?: boolean; frames: AnimFrame[] }>(`/projects/${project.id}/preview-2d`, { method: 'POST' });
      setAnim2d(anim);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Could not render 2D animated preview');
    } finally {
      setBusy(false);
    }
  }

  async function renderMp4Preview() {
    setBusy(true);
    setNotice('');
    try {
      const res = await api<JobStatus>(`/projects/${project.id}/pixel-preview`, { method: 'POST' });
      setPixelJob(res);
      if (res.state === 'done') setPixelVersion((v) => v + 1);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Could not render MP4 preview');
    } finally {
      setBusy(false);
    }
  }

  async function orderAction(path: string) {
    setBusy(true);
    setNotice('');
    try {
      await api(`/projects/${project.id}/${path}`, { method: 'POST' });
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
            <button className="primary" disabled={busy || !selectedProd} onClick={importAndVerify}>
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
            <div className="messages">
              {story.messages.map((m, i) => (
                <div key={i} className={`message ${m.role}`}>
                  <strong>{m.role === 'user' ? 'You' : 'Voxora AI'}</strong>
                  <p>{m.content}</p>
                </div>
              ))}
            </div>
            <textarea value={chatMsg} onChange={(e) => setChatMsg(e.target.value)} placeholder="Describe shots, mood, or answer AI's question..." />
            <div className="controls">
              <button className="secondary" disabled={busy || !chatMsg.trim()} onClick={sendChat}>
                Send
              </button>
              <button className="primary" disabled={busy || (!story.messages.length && story.brief.understanding_pct < 100)} onClick={generateStoryboard}>
                Generate Storyboard
              </button>
            </div>
          </section>

          <section className="card">
            <h2>Full Section — Pixel Preview & Billing</h2>
            {!story.storyboard ? (
              <p>Complete the creative conversation to unlock your custom storyboard, pixel preview, and live bill.</p>
            ) : (
              <>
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
                  const ext = s as { lighting?: string; sfx?: string; audio_mood?: string };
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
                      </small>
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
                  <button className="primary" disabled={busy} onClick={applyPixelChanges}>
                    {busy ? 'Building 2D Animation…' : 'Preview 2D Animated Storyboard'}
                  </button>
                  <button className="secondary" disabled={busy || ['queued', 'running'].includes(pixelJob.state)} onClick={renderMp4Preview}>
                    {['queued', 'running'].includes(pixelJob.state)
                      ? 'Exporting MP4…'
                      : `Export ${me.tier === 'premium' ? 'Color' : 'B&W'} MP4`}
                  </button>
                </div>

                {anim2d && anim2d.frames.length > 0 && (
                  <StoryboardAnimator productId={anim2d.product_id} photoIds={anim2d.photo_ids} hasModel={anim2d.has_model} frames={anim2d.frames} />
                )}

                {pixelJob.state === 'done' && (
                  <video className="video-box" controls loop autoPlay muted src={`${apiUrl(`/projects/${project.id}/pixel-preview/video`)}?v=${pixelVersion}`} />
                )}

                <div className="bill-box">
                  <strong>Live Estimated Bill</strong>
                  <p style={{ margin: '6px 0 0' }}>
                    ₹{story.quote.amount_inr} ({story.quote.seconds}s · {story.quote.scene_count} scenes · {story.quote.test_mode ? 'Test Mode' : 'Production'})
                  </p>
                </div>

                <h3>Finalize & Result</h3>
                {order.state === 'none' && (
                  <button className="primary" disabled={busy} onClick={() => orderAction('finalize')}>
                    Finalize & Lock Quote
                  </button>
                )}
                {order.state === 'quoted' && (
                  <div className="controls">
                    <span>Locked Quote: ₹{((order.amount_paise || 0) / 100).toFixed(2)}</span>
                    <button className="primary" disabled={busy} onClick={() => orderAction('submit')}>
                      Confirm Cost & Generate Video
                    </button>
                  </div>
                )}
                {['queued', 'rendering'].includes(order.state) && <p>Generating video… You will be notified when ready.</p>}
                {order.state === 'failed' && (
                  <div>
                    <p style={{ color: '#c62828' }}>{order.issue}</p>
                    <button className="secondary" onClick={() => orderAction('finalize')}>
                      Retry Quote
                    </button>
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
