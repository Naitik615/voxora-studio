import React from 'react';

export function LandingView({ onStart }: { onStart: (registerMode?: boolean) => void }) {
  return (
    <div className="landing">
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
            <span>✓ Zero Label Hallucination</span>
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
                <strong>Guided 360° Phone Scan</strong>
                <p>QR handoff opens a live camera HUD with dynamic arrows &amp; blur detection.</p>
              </div>
            </div>
            <div className="pipeline-item">
              <div className="step-num">2</div>
              <div>
                <strong>3D Model &amp; AI Fact Profile</strong>
                <p>Builds a rotatable .glb preview + verifies shape, colors, materials &amp; label text.</p>
              </div>
            </div>
            <div className="pipeline-item">
              <div className="step-num">3</div>
              <div>
                <strong>100% Storyboard &amp; Pixel Preview</strong>
                <p>AI cross-questions until clarity hits 100%, then renders a looped pixel preview.</p>
              </div>
            </div>
            <div className="pipeline-item">
              <div className="step-num">4</div>
              <div>
                <strong>Watermarked Review → Clean Export</strong>
                <p>Inspect your rendered ad first. Pay via Razorpay only when you approve it.</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section id="features" className="landing-section">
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
            <p>Inspect your 3D product in Three.js, request quick proportion or lighting fixes, and lock it before scripting.</p>
          </div>
          <div className="card">
            <h3>Dynamic Per-Second Billing</h3>
            <p>See live estimated cost as you adjust duration and scenes, with quote-locking when you finalize production.</p>
          </div>
          <div className="card">
            <h3>Protected Preview Delivery</h3>
            <p>Every render generates a watermarked review MP4 first. Clean unwatermarked exports unlock only after verified payment.</p>
          </div>
        </div>
      </section>

      <section id="formats" className="landing-section">
        <div className="section-head">
          <span className="eyebrow">Ad Formats</span>
          <h2>Ready for every commercial channel</h2>
        </div>
        <div className="stats-grid">
          <div className="stat-card">
            <span className="eyebrow">Social &amp; Reels</span>
            <h3>15s Vertical Hook</h3>
            <p style={{ margin: 0 }}>Fast-paced product reveals, dynamic camera orbits, and bold on-screen callouts.</p>
          </div>
          <div className="stat-card">
            <span className="eyebrow">E-Commerce PDP</span>
            <h3>30s Studio Showcase</h3>
            <p style={{ margin: 0 }}>Clean 360° detail shots highlighting materials, packaging labels, and finishes.</p>
          </div>
          <div className="stat-card">
            <span className="eyebrow">Brand Launch</span>
            <h3>20s Luxury Hero</h3>
            <p style={{ margin: 0 }}>Cinematic mood lighting, slow macro sweeps, and custom brand storytelling.</p>
          </div>
        </div>
      </section>

      <footer className="site-footer">
        <div className="brand" style={{ fontSize: 18 }}>
          <img src="/voxora-logo.jpg" alt="Voxora" className="brand-img" style={{ width: 26, height: 26 }} />
          <span>voxora</span>
        </div>
        <span>AI Product Advertisement Studio · Truth-Grounded 3D &amp; Video Pipeline</span>
      </footer>
    </div>
  );
}
