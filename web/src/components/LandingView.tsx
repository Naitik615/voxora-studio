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

  const ringAngle = (scrollY * 0.18).toFixed(1);
  const gemLift = Math.max(-22, -scrollY * 0.06).toFixed(1);
  const gemTilt = Math.min(14, scrollY * 0.025).toFixed(1);

  return (
    <div className="landing" ref={rootRef}>
      <div className="scroll-progress" style={{ width: `${scrollPct}%` }} aria-hidden="true" />
      <div className="ambient-bg" aria-hidden="true">
        <div className="ambient-orb orb-1" style={{ transform: `translate3d(${(scrollY * 0.06).toFixed(1)}px, ${(scrollY * 0.12).toFixed(1)}px, 0)` }} />
        <div className="ambient-orb orb-2" style={{ transform: `translate3d(${(-scrollY * 0.08).toFixed(1)}px, ${(scrollY * 0.05).toFixed(1)}px, 0)` }} />
        <div className="ambient-orb orb-3" style={{ transform: `translate3d(${(scrollY * 0.04).toFixed(1)}px, ${(-scrollY * 0.09).toFixed(1)}px, 0)` }} />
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
          style={{ transform: `translate3d(0, ${Math.min(28, scrollY * 0.04).toFixed(1)}px, 0)` }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', position: 'relative', zIndex: 3 }}>
            <span className="tier-pill" style={{ background: 'rgba(255,255,255,0.12)', color: '#fde68a', borderColor: 'rgba(228,181,132,0.35)' }}>
              Scroll-Driven 3D Stage
            </span>
            <span style={{ fontSize: 12, color: '#cbd5e1' }}>1080 × 1920 · 30fps</span>
          </div>

          <div className="stage-ring" style={{ transform: `translate(-50%, -50%) rotate(${ringAngle}deg)` }} />
          <div className="stage-ring inner" style={{ transform: `translate(-50%, -50%) rotate(-${ringAngle}deg)` }} />

          <div className="stage-float-pill" style={{ top: 82, left: 22, transform: `translate3d(0, ${(-scrollY * 0.05).toFixed(1)}px, 0)` }}>
            ✦ 360° Orbit Lock
          </div>
          <div className="stage-float-pill" style={{ bottom: 84, right: 20, transform: `translate3d(0, ${(scrollY * 0.04).toFixed(1)}px, 0)` }}>
            ▶ 2D + 4K Pipeline
          </div>

          <div className="stage-gem" style={{ transform: `translate3d(0, ${gemLift}px, 0) rotate(${gemTilt}deg)` }}>
            <svg viewBox="0 0 100 100" width="76" height="76">
              <defs>
                <linearGradient id="heroGold" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0%" stopColor="#fef3c7" />
                  <stop offset="50%" stopColor="#e5a967" />
                  <stop offset="100%" stopColor="#b45309" />
                </linearGradient>
              </defs>
              <polygon points="50,10 82,36 50,90 18,36" fill="url(#heroGold)" stroke="#fffbeb" strokeWidth="2" />
              <polygon points="50,10 66,36 50,62 34,36" fill="#fffbeb" opacity="0.35" />
            </svg>
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: '#cbd5e1', position: 'relative', zIndex: 3 }}>
            <span>4 Isolated Engines</span>
            <span>Watermarked Review → Clean Master</span>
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
