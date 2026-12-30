import React, { useEffect, useRef, useState } from 'react';

export function LandingView({ onStart }: { onStart: (registerMode?: boolean) => void }) {
  const rootRef = useRef<HTMLDivElement>(null);
  const [scrollY, setScrollY] = useState(0);
  const [scrollPct, setScrollPct] = useState(0);

  useEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const targets = Array.from(el.querySelectorAll('.reveal'));
    if (!('IntersectionObserver' in window)) {
      targets.forEach((t) => t.classList.add('in-view'));
    } else {
      const obs = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              entry.target.classList.add('in-view');
              obs.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.12, rootMargin: '0px 0px -30px 0px' },
      );
      targets.forEach((t) => obs.observe(t));
      return () => obs.disconnect();
    }
  }, []);

  useEffect(() => {
    let raf = 0;
    const onScroll = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        const y = window.scrollY || 0;
        const max = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
        setScrollY(y);
        setScrollPct(Math.min(100, Math.max(0, (y / max) * 100)));
      });
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
    return () => {
      window.removeEventListener('scroll', onScroll);
      if (raf) cancelAnimationFrame(raf);
    };
  }, []);

  const activeStage = scrollPct < 22 ? 0 : scrollPct < 55 ? 1 : 2;
  const sheenX = ((scrollY * 0.25) % 140 - 70).toFixed(1);

  return (
    <div className="landing" ref={rootRef}>
      <div className="scroll-progress" style={{ width: `${scrollPct}%` }} aria-hidden="true" />
      <div className="ambient-bg" aria-hidden="true">
        <div className="ambient-orb orb-1" style={{ transform: `translate3d(${(scrollY * 0.04).toFixed(1)}px, ${(scrollY * 0.08).toFixed(1)}px, 0)` }} />
        <div className="ambient-orb orb-2" style={{ transform: `translate3d(${(-scrollY * 0.05).toFixed(1)}px, ${(scrollY * 0.04).toFixed(1)}px, 0)` }} />
        <div className="ambient-orb orb-3" style={{ transform: `translate3d(${(scrollY * 0.03).toFixed(1)}px, ${(-scrollY * 0.06).toFixed(1)}px, 0)` }} />
      </div>

      <section className="landing-hero">
        <div className="landing-hero-copy">
          <span className="eyebrow">Truth-Grounded AI Commercial Studio</span>
          <h1>Turn real product scans into studio-grade ad videos.</h1>
          <p>
            Lock your product&apos;s real 360° photos, 3D geometry, and verified specs before directing a single frame — zero distorted labels.
          </p>
          <div className="hero-actions" style={{ marginTop: 26 }}>
            <button className="btn-gold" onClick={() => onStart(true)}>
              Start Creating Free →
            </button>
            <button className="btn-glass-dark" onClick={() => onStart(false)}>
              Sign in to Studio
            </button>
          </div>
          <div className="trust-row">
            <span>✓ 360° Phone Capture</span>
            <span>✓ 2D Claude Storyboard</span>
            <span>✓ Preview Before You Pay</span>
          </div>
        </div>

        <div
          className="hero-stage"
          style={{ transform: `translate3d(0, ${Math.min(18, scrollY * 0.025).toFixed(1)}px, 0)` }}
        >
          <div className="studio-mock-top">
            <span className="tier-pill" style={{ background: 'rgba(255,255,255,0.1)', color: '#fde68a', borderColor: 'rgba(228,181,132,0.35)' }}>
              Verified Production Spec
            </span>
            <span>1080 × 1920 · 30fps</span>
          </div>

          <div className="studio-mock-screen">
            <div className="mock-reel-frame">
              <div className="mock-reel-sheen" style={{ transform: `translateX(${sheenX}%)` }} />
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10, color: '#e2e8f0', position: 'relative', zIndex: 2 }}>
                <span>9:16 REEL</span>
                <span style={{ color: '#fbbf24' }}>● REC</span>
              </div>
              <div style={{ textAlign: 'center', position: 'relative', zIndex: 2 }}>
                <div style={{ width: 54, height: 54, margin: '0 auto 8px', borderRadius: 999, border: '1.5px solid rgba(228,181,132,0.65)', display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'rgba(255,255,255,0.06)' }}>
                  <span style={{ fontSize: 11, fontWeight: 700, color: '#fde68a' }}>360°</span>
                </div>
                <div style={{ fontSize: 10, color: '#cbd5e1' }}>Real Product Lock</div>
              </div>
              <div style={{ fontSize: 10, color: '#fff8eb', background: 'rgba(15,23,42,0.72)', border: '1px solid rgba(228,181,132,0.45)', borderRadius: 8, padding: '5px 7px', textAlign: 'center', position: 'relative', zIndex: 2 }}>
                Preview Before Pay
              </div>
            </div>

            <div className="mock-spec-list">
              <div className="mock-spec-row">
                <span>Product Source</span>
                <strong>360° Scan + .GLB</strong>
              </div>
              <div className="mock-spec-row">
                <span>Storyboard</span>
                <strong>7/7 Brief Locked</strong>
              </div>
              <div className="mock-spec-row">
                <span>2D Anim Preview</span>
                <strong>Claude Sonnet 5.6</strong>
              </div>
              <div className="mock-spec-row">
                <span>Delivery</span>
                <strong>Watermark → Clean</strong>
              </div>
            </div>
          </div>

          <div className="mock-timeline">
            <div className={`mock-tl-step ${activeStage === 0 ? 'active' : ''}`}>01 · Capture &amp; 3D</div>
            <div className={`mock-tl-step ${activeStage === 1 ? 'active' : ''}`}>02 · Direct &amp; 2D</div>
            <div className={`mock-tl-step ${activeStage === 2 ? 'active' : ''}`}>03 · Pay &amp; Export</div>
          </div>
        </div>
      </section>

      <section className="landing-section reveal">
        <div className="section-head">
          <span className="eyebrow">How It Works</span>
          <h2>Four focused steps from scan to final ad</h2>
        </div>
        <div className="features-grid">
          <div className="card">
            <div className="card-icon">1</div>
            <h3>360° Phone Scan &amp; 3D</h3>
            <p style={{ margin: 0 }}>Scan a QR code, capture sharp orbit photos, and inspect a rotatable `.glb` 3D preview.</p>
          </div>
          <div className="card">
            <div className="card-icon">2</div>
            <h3>7-Point Director Chat</h3>
            <p style={{ margin: 0 }}>Refine duration, theme, shots, and audio rules naturally until your brief hits 100%.</p>
          </div>
          <div className="card">
            <div className="card-icon">3</div>
            <h3>2D Animated Preview</h3>
            <p style={{ margin: 0 }}>Watch a live 9:16 Claude 2D storyboard with voiceover and SFX before locking your quote.</p>
          </div>
          <div className="card">
            <div className="card-icon">4</div>
            <h3>Preview → Clean Export</h3>
            <p style={{ margin: 0 }}>Inspect the watermarked render first, then unlock the clean 1080p master via Razorpay.</p>
          </div>
        </div>
      </section>

      <section id="formats" className="landing-section reveal">
        <div className="section-head">
          <span className="eyebrow">Ad Formats &amp; Quality Tiers</span>
          <h2>Built for every commercial channel</h2>
        </div>
        <div className="stats-grid">
          <div className="stat-card">
            <span className="eyebrow">Social &amp; Reels · Standard</span>
            <h3>15s Vertical Hook</h3>
            <p style={{ margin: 0 }}>Fast-paced reveals, smooth camera orbits, and bold on-screen callouts.</p>
          </div>
          <div className="stat-card">
            <span className="eyebrow">E-Commerce PDP · High</span>
            <h3>30s Studio Showcase</h3>
            <p style={{ margin: 0 }}>360° macro shots highlighting materials, packaging labels, and finishes.</p>
          </div>
          <div className="stat-card">
            <span className="eyebrow">Brand Launch · Cinema</span>
            <h3>20s Luxury Hero</h3>
            <p style={{ margin: 0 }}>Warm studio lighting, expressive character scenes, and bespoke brand storytelling.</p>
          </div>
        </div>
      </section>

      <section id="regulations" className="landing-section reveal">
        <div className="section-head">
          <span className="eyebrow">Usage, Privacy &amp; Safeguards</span>
          <h2>Commercial trust by design</h2>
        </div>
        <div className="policy-grid">
          <div className="policy-card">
            <h3>Truthful Product Claims</h3>
            <p style={{ margin: 0 }}>Owners confirm all names, prices, and purity claims — AI never invents unverified specs.</p>
          </div>
          <div className="policy-card">
            <h3>Traceable Preview Watermarks</h3>
            <p style={{ margin: 0 }}>Unpaid previews carry a diagonal ID, email, and timestamp watermark until payment clears.</p>
          </div>
          <div className="policy-card">
            <h3>Private Asset Isolation</h3>
            <p style={{ margin: 0 }}>Photos, 3D `.glb` files, and clean masters remain private to your verified account.</p>
          </div>
        </div>
      </section>

      <section className="landing-cta reveal">
        <div>
          <span className="eyebrow">Ready to Launch</span>
          <h2>Create your first product reel in minutes.</h2>
          <p>Start with your phone camera, preview your storyboard in 2D, and pay only when you approve the final video.</p>
        </div>
        <div className="hero-actions">
          <button className="btn-gold" onClick={() => onStart(true)}>
            Start Creating Free →
          </button>
          <button className="btn-glass" onClick={() => onStart(false)}>
            Sign in
          </button>
        </div>
      </section>

      <footer className="site-footer">
        <div className="brand" style={{ fontSize: 18 }}>
          <img src="/voxora-logo.jpg" alt="Voxora" className="brand-img" style={{ width: 26, height: 26 }} />
          <span>voxora</span>
        </div>
        <span>AI Product Advertisement Studio · Truth-Grounded 3D &amp; Video Pipeline · © {new Date().getFullYear()} Voxora</span>
      </footer>
    </div>
  );
}
