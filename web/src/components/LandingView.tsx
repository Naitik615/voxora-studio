import React, { useEffect, useRef } from 'react';

export function LandingView({ onStart }: { onStart: (registerMode?: boolean) => void }) {
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const targets = Array.from(el.querySelectorAll('.reveal'));
    if (!('IntersectionObserver' in window)) {
      targets.forEach((t) => t.classList.add('in-view'));
      return;
    }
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
  }, []);

  return (
    <div className="landing" ref={rootRef}>
      <div className="ambient-bg" aria-hidden="true">
        <div className="ambient-orb orb-1" />
        <div className="ambient-orb orb-2" />
        <div className="ambient-orb orb-3" />
      </div>
      <section className="landing-hero">
        <div className="landing-hero-copy">
          <span className="eyebrow">Truth-Grounded AI Commercial Studio</span>
          <h1>Turn real product scans into studio-grade ad videos.</h1>
          <p>
            Most AI video tools distort labels and invent fake details. Voxora locks your product&apos;s real 360° photos,
            3D geometry, and verified specs before directing a single frame.
          </p>
          <div className="hero-actions" style={{ marginTop: 22 }}>
            <button className="btn-gold" onClick={() => onStart(true)}>
              Start Creating Free →
            </button>
            <button className="btn-glass-dark" onClick={() => onStart(false)}>
              Sign in to Studio
            </button>
          </div>
          <div className="trust-row">
            <span>✓ 360° Phone Orbit Capture</span>
            <span>✓ 2D Animated Storyboard</span>
            <span>✓ Preview Before You Pay</span>
          </div>
        </div>

        <div className="landing-showcase card">
          <div className="showcase-head">
            <span className="tier-pill">Live Production Pipeline</span>
            <span className="hint" style={{ margin: 0 }}>4 Isolated Engines</span>
          </div>
          <div className="pipeline-list">
            <div className="pipeline-item">
              <div className="step-num">1</div>
              <div>
                <strong>Guided 360° Phone Scan &amp; 3D Model</strong>
                <p>QR handoff opens a live camera HUD with dynamic arrows, blur checks, and rotatable .glb 3D preview.</p>
              </div>
            </div>
            <div className="pipeline-item">
              <div className="step-num">2</div>
              <div>
                <strong>Creative Director &amp; 7-Point Brief</strong>
                <p>Chat naturally until all 7 creative decisions reach 100% clarity with your exact shot &amp; audio rules.</p>
              </div>
            </div>
            <div className="pipeline-item">
              <div className="step-num">3</div>
              <div>
                <strong>2D Animated Storyboard Preview</strong>
                <p>Watch an interactive 9:16 2D animated preview with voiceover &amp; SFX cues before locking your quote.</p>
              </div>
            </div>
            <div className="pipeline-item">
              <div className="step-num">4</div>
              <div>
                <strong>Watermarked Review → Clean 1080p Export</strong>
                <p>Inspect your rendered ad first. Pay securely via Razorpay only when you approve the preview.</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section id="features" className="landing-section reveal">
        <div className="section-head">
          <span className="eyebrow">Built for Accuracy</span>
          <h2>Everything a brand needs from scan to final cut</h2>
        </div>
        <div className="features-grid">
          <div className="card">
            <h3>Level 2 Live Camera HUD</h3>
            <p>No studio rig required. Scan a QR code on your phone and follow dynamic 360° arrows that auto-snap sharp frames.</p>
          </div>
          <div className="card">
            <h3>AI 3D Tweaks &amp; Confirmation</h3>
            <p>Inspect your 3D product in Three.js, verify shape and label text, and lock it before scripting.</p>
          </div>
          <div className="card">
            <h3>Dynamic Per-Second Billing</h3>
            <p>Compare Standard, High, and Cinema production quotes live as you adjust duration and scene count.</p>
          </div>
          <div className="card">
            <h3>Protected Preview Delivery</h3>
            <p>Every render delivers a traceable watermarked preview first. Clean unwatermarked 1080 × 1920 exports unlock after payment.</p>
          </div>
        </div>
      </section>

      <section id="formats" className="landing-section reveal">
        <div className="section-head">
          <span className="eyebrow">Ad Formats &amp; Quality Tiers</span>
          <h2>Ready for every commercial channel</h2>
        </div>
        <div className="stats-grid">
          <div className="stat-card">
            <span className="eyebrow">Social &amp; Reels · Standard</span>
            <h3>15s Vertical Hook</h3>
            <p style={{ margin: 0 }}>Fast-paced product reveals, dynamic camera orbits, and bold on-screen callouts (1080 × 1920 @ 30fps).</p>
          </div>
          <div className="stat-card">
            <span className="eyebrow">E-Commerce PDP · High</span>
            <h3>30s Studio Showcase</h3>
            <p style={{ margin: 0 }}>Clean 360° detail shots highlighting materials, packaging labels, and finishes with studio audio.</p>
          </div>
          <div className="stat-card">
            <span className="eyebrow">Brand Launch · Cinema</span>
            <h3>20s Luxury Hero</h3>
            <p style={{ margin: 0 }}>Cinematic mood lighting, slow macro sweeps, expressive character scenes, and brand storytelling.</p>
          </div>
        </div>
      </section>

      <section id="regulations" className="landing-section reveal">
        <div className="section-head">
          <span className="eyebrow">Usage, Privacy &amp; Safeguards</span>
          <h2>Transparent terms built for commercial trust</h2>
        </div>
        <div className="policy-grid">
          <div className="policy-card">
            <h3>Truthful Product Claims</h3>
            <p style={{ margin: 0 }}>
              Shopkeepers confirm all product names, pricing, material purity, and offer text. Voxora never invents unverified specs from a photo.
            </p>
          </div>
          <div className="policy-card">
            <h3>Traceable Preview Watermarks</h3>
            <p style={{ margin: 0 }}>
              Unpaid review videos carry a diagonal security watermark with account ID, email, and timestamp until payment is verified.
            </p>
          </div>
          <div className="policy-card">
            <h3>Private Asset Isolation</h3>
            <p style={{ margin: 0 }}>
              Product photos, 3D `.glb` meshes, storyboards, and clean master exports stay isolated to your verified account and quote revision.
            </p>
          </div>
        </div>
      </section>

      <section className="landing-cta reveal">
        <div>
          <span className="eyebrow">Ready to Launch</span>
          <h2>Create your first product reel in minutes.</h2>
          <p>Start with your phone camera, preview your storyboard in 2D, and pay only when you approve the final commercial.</p>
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
