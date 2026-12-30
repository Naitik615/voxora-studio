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
          <span className="eyebrow">AI Product Video Studio</span>
          <h1>Turn your real product photos into studio-quality ad videos.</h1>
          <p>
            Most AI video tools change your product&apos;s look and label text. Voxora uses your real photos and verified details before creating a single frame.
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
            <span>✓ Easy Phone Photo Guide</span>
            <span>✓ Animated Story Preview</span>
            <span>✓ Preview Before You Pay</span>
          </div>
        </div>

        <div
          className="hero-stage"
          style={{ transform: `translate3d(0, ${Math.min(18, scrollY * 0.025).toFixed(1)}px, 0)` }}
        >
          <div className="studio-mock-top">
            <span className="tier-pill" style={{ background: 'rgba(255,255,255,0.1)', color: '#fde68a', borderColor: 'rgba(228,181,132,0.35)' }}>
              Verified Product Details
            </span>
            <span>Full HD Vertical Video</span>
          </div>

          <div className="studio-mock-screen">
            <div className="mock-reel-frame">
              <div className="mock-reel-sheen" style={{ transform: `translateX(${sheenX}%)` }} />
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10, color: '#e2e8f0', position: 'relative', zIndex: 2 }}>
                <span>REEL AD</span>
                <span style={{ color: '#fbbf24' }}>● READY</span>
              </div>
              <div style={{ textAlign: 'center', position: 'relative', zIndex: 2 }}>
                <div style={{ width: 54, height: 54, margin: '0 auto 8px', borderRadius: 999, border: '1.5px solid rgba(228,181,132,0.65)', display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'rgba(255,255,255,0.06)' }}>
                  <span style={{ fontSize: 11, fontWeight: 700, color: '#fde68a' }}>REAL</span>
                </div>
                <div style={{ fontSize: 10, color: '#cbd5e1' }}>Exact Product Match</div>
              </div>
              <div style={{ fontSize: 10, color: '#fff8eb', background: 'rgba(15,23,42,0.72)', border: '1px solid rgba(228,181,132,0.45)', borderRadius: 8, padding: '5px 7px', textAlign: 'center', position: 'relative', zIndex: 2 }}>
                Preview Before Pay
              </div>
            </div>

            <div className="mock-spec-list">
              <div className="mock-spec-row">
                <span>Product Photos</span>
                <strong>All Angles Saved</strong>
              </div>
              <div className="mock-spec-row">
                <span>Ad Plan</span>
                <strong>7/7 Details Ready</strong>
              </div>
              <div className="mock-spec-row">
                <span>Story Preview</span>
                <strong>Animated + Sound</strong>
              </div>
              <div className="mock-spec-row">
                <span>Delivery</span>
                <strong>Preview → Clean HD</strong>
              </div>
            </div>
          </div>

          <div className="mock-timeline">
            <div className={`mock-tl-step ${activeStage === 0 ? 'active' : ''}`}>01 · Add Product</div>
            <div className={`mock-tl-step ${activeStage === 1 ? 'active' : ''}`}>02 · Plan &amp; Preview</div>
            <div className={`mock-tl-step ${activeStage === 2 ? 'active' : ''}`}>03 · Pay &amp; Download</div>
          </div>
        </div>
      </section>

      <section className="landing-section reveal">
        <div className="section-head">
          <span className="eyebrow">How It Works</span>
          <h2>Four simple steps from phone photos to final ad</h2>
        </div>
        <div className="features-grid">
          <div className="card">
            <div className="card-icon">1</div>
            <h3>Guided Phone Photos</h3>
            <p style={{ margin: 0 }}>Scan a QR code on your phone, take clear photos from all sides, and confirm your product details.</p>
          </div>
          <div className="card">
            <div className="card-icon">2</div>
            <h3>Simple Ad Chat</h3>
            <p style={{ margin: 0 }}>Tell our AI director your video length, mood, shots, and music preferences in plain language.</p>
          </div>
          <div className="card">
            <div className="card-icon">3</div>
            <h3>Animated Story Preview</h3>
            <p style={{ margin: 0 }}>Watch a scene-by-scene animated preview with sound and voiceover before you confirm your order.</p>
          </div>
          <div className="card">
            <div className="card-icon">4</div>
            <h3>Preview → Clean Download</h3>
            <p style={{ margin: 0 }}>Watch the watermarked video first. Pay only when you are happy to unlock the clean final video.</p>
          </div>
        </div>
      </section>

      <section id="formats" className="landing-section reveal">
        <div className="section-head">
          <span className="eyebrow">Video Styles &amp; Quality</span>
          <h2>Made for every social and store channel</h2>
        </div>
        <div className="stats-grid">
          <div className="stat-card">
            <span className="eyebrow">Social &amp; Reels · Standard</span>
            <h3>15s Quick Reel</h3>
            <p style={{ margin: 0 }}>Fast product reveals, smooth zoom shots, and bold on-screen offers.</p>
          </div>
          <div className="stat-card">
            <span className="eyebrow">Online Store · High</span>
            <h3>30s Product Showcase</h3>
            <p style={{ margin: 0 }}>Clear close-ups showing product texture, packaging labels, and finishes.</p>
          </div>
          <div className="stat-card">
            <span className="eyebrow">Brand Launch · Cinema</span>
            <h3>20s Story Ad</h3>
            <p style={{ margin: 0 }}>Warm lighting, lifestyle scenes with people, and memorable brand storytelling.</p>
          </div>
        </div>
      </section>

      <section id="regulations" className="landing-section reveal">
        <div className="section-head">
          <span className="eyebrow">Safety &amp; Privacy</span>
          <h2>Built for business trust</h2>
        </div>
        <div className="policy-grid">
          <div className="policy-card">
            <h3>Your Real Details Only</h3>
            <p style={{ margin: 0 }}>You confirm the product name, price, and material details — our AI never guesses or invents claims.</p>
          </div>
          <div className="policy-card">
            <h3>Protected Preview Videos</h3>
            <p style={{ margin: 0 }}>Unpaid preview videos carry a light watermark with your account ID and date until payment is complete.</p>
          </div>
          <div className="policy-card">
            <h3>Private Files &amp; Media</h3>
            <p style={{ margin: 0 }}>Your product photos, storyboards, and final clean videos stay private inside your own account.</p>
          </div>
        </div>
      </section>

      <section className="landing-cta reveal">
        <div>
          <span className="eyebrow">Ready to Start</span>
          <h2>Create your first product ad in minutes.</h2>
          <p>Capture photos on your phone, preview the animated story, and pay only when you approve the final video.</p>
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
        <span>AI Product Video Studio · © {new Date().getFullYear()} Voxora</span>
      </footer>
    </div>
  );
}
