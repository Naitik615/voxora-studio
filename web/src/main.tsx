import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { api, jsonReq } from './api';
import { AuthView } from './components/AuthView';
import { CaptureHud } from './components/CaptureHud';
import { LandingView } from './components/LandingView';
import { ProductsView } from './components/ProductsView';
import { ProductionDesk } from './components/ProductionDesk';
import { StudioView } from './components/StudioView';
import './style.css';
import type { Me, Product, Project } from './types';

type HealthInfo = {
  ok: boolean;
  test_mode: boolean;
  engines: Record<string, { ready: boolean }>;
};

function App() {
  const pathMatch = window.location.pathname.match(/^\/capture\/([^/]+)$/);
  const [captureToken, setCaptureToken] = useState<string | null>(pathMatch ? pathMatch[1] : null);
  const [me, setMe] = useState<Me | null>(null);
  const [authScreen, setAuthScreen] = useState<'landing' | 'login' | 'register'>('landing');
  const [products, setProducts] = useState<Product[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [tab, setTab] = useState<'dashboard' | 'products' | 'projects' | 'studio' | 'production'>('dashboard');
  const [activeProject, setActiveProject] = useState<Project | null>(null);
  const [projName, setProjName] = useState('');
  const [projProd, setProjProd] = useState('');
  const [showNewProj, setShowNewProj] = useState(false);
  const [projBusy, setProjBusy] = useState(false);
  const [projErr, setProjErr] = useState('');

  async function refresh() {
    const [p, j, h] = await Promise.all([
      api<Product[]>('/products'),
      api<Project[]>('/projects'),
      api<HealthInfo>('/health').catch(() => null),
    ]);
    setProducts(p);
    setProjects(j);
    if (h) setHealth(h);
  }

  useEffect(() => {
    if (captureToken) return;
    api<Me>('/me')
      .then(async (user) => {
        setMe(user);
        if (user.approved !== false) await refresh();
      })
      .catch(() => {});
  }, [captureToken]);

  const [adminId, setAdminId] = useState('');
  useEffect(() => {
    if (!me) return;
    let active = true;
    api<{admin:boolean}>('/production/access').then(r=>{if(active)setAdminId(r.admin?me.id:'');}).catch(()=>setAdminId(''));
    if (me.approved === false) return () => { active = false; };
    const timer=setInterval(()=>api<Project[]>('/projects').then(p=>{if(active)setProjects(p);}).catch(()=>{}),20000);
    return ()=>{active=false;clearInterval(timer);};
  }, [me]);

  if (captureToken) {
    return (
      <CaptureHud
        token={captureToken}
        onExit={() => {
          setCaptureToken(null);
          window.history.pushState({}, '', '/');
          if (me) refresh();
        }}
      />
    );
  }

  return (
    <>
      <header>
        <div className="brand" onClick={() => setTab('dashboard')}>
          <img src="/voxora-logo.jpg" alt="Voxora logo" className="brand-img" />
          <span>voxora</span>
        </div>
        {!me ? (
          <div className="account">
            <button onClick={() => setAuthScreen('login')}>Sign in</button>
            <button className="primary" onClick={() => setAuthScreen('register')}>
              Get Started
            </button>
          </div>
        ) : (
          <>
            <nav>
              {me.approved !== false && (
                <>
                  <button className={tab === 'dashboard' ? 'active' : ''} onClick={() => setTab('dashboard')}>
                    Dashboard
                  </button>
                  <button className={tab === 'products' ? 'active' : ''} onClick={() => setTab('products')}>
                    Products
                  </button>
                  <button className={tab === 'projects' || tab === 'studio' ? 'active' : ''} onClick={() => setTab('projects')}>
                    Projects
                  </button>
                </>
              )}
              {adminId===me.id && <button className={tab==='production'?'active':''} onClick={()=>setTab('production')}>Production</button>}
            </nav>
            <div className="account">
              <span className="tier-pill">{me.tier}</span>
              <span>{me.email}</span>
              <button
                onClick={async () => {
                  await api('/auth/logout', { method: 'POST' });
                  setMe(null);setAdminId('');setTab('dashboard');setProjects([]);
                  setAuthScreen('landing');
                }}
              >
                Sign out
              </button>
            </div>
          </>
        )}
      </header>

      <main>
        {!me ? (
          authScreen === 'landing' ? (
            <LandingView onStart={(reg) => setAuthScreen(reg ? 'register' : 'login')} />
          ) : (
            <AuthView
              initialRegister={authScreen === 'register'}
              onBack={() => setAuthScreen('landing')}
              onAuth={async (user) => {
                setMe(user);
                await refresh();
              }}
            />
          )
        ) : me.approved === false && adminId !== me.id ? (
          <div className="auth-wrap card" style={{ maxWidth: 520, marginTop: 48 }}>
            <img src="/voxora-logo.jpg" alt="Voxora" className="auth-logo" />
            <span className="eyebrow">Application Submitted</span>
            <h1>Waiting for admin approval</h1>
            <p>
              Hi <strong>{me.full_name || me.email}</strong>, your email is verified and your application has been submitted.
              An admin will review and approve your access soon.
            </p>
            <div className="controls" style={{ justifyContent: 'center', marginTop: 20 }}>
              <button
                className="primary"
                onClick={async () => {
                  const fresh = await api<Me>('/me');
                  setMe(fresh);
                  if (fresh.approved !== false) await refresh();
                }}
              >
                Check Approval Status
              </button>
            </div>
          </div>
        ) : tab === 'production' && adminId===me.id ? (
          <ProductionDesk />
        ) : tab === 'dashboard' ? (
          <div>
            {projects.filter(p=>p.order_state==='review').map(p=><div key={p.id} role="status" className="card" style={{marginBottom:16}}>
              <strong>{p.name} · Your preview is ready</strong>{' '}
              <button className="secondary" onClick={()=>{setActiveProject(p);setTab('studio');}}>Review video</button>
            </div>)}
            <section className="hero-banner">
              <div>
                <p className="eyebrow" style={{ color: '#e0a978' }}>Studio Command Center</p>
                <h1>Build accurate product ads</h1>
                <p>Capture your product in 360°, lock its real 3D geometry, direct the storyboard with AI, and render commercial footage.</p>
              </div>
              <div className="hero-actions">
                <button className="btn-gold" onClick={() => setTab('products')}>
                  + New Product Scan
                </button>
                <button className="btn-glass" onClick={() => setTab('projects')}>
                  Open Projects
                </button>
              </div>
            </section>

            <section className="stats-grid">
              <div className="stat-card">
                <span className="eyebrow">Products</span>
                <div className="stat-value">{products.length}</div>
                <p style={{ margin: 0 }}>{products.filter((p) => p.confirmed).length} confirmed for studio use</p>
              </div>
              <div className="stat-card">
                <span className="eyebrow">Projects</span>
                <div className="stat-value">{projects.length}</div>
                <p style={{ margin: 0 }}>{projects.filter((p) => p.product_verified).length} product-verified</p>
              </div>
              <div className="stat-card">
                <span className="eyebrow">Orders & Renders</span>
                <div className="stat-value">{projects.filter((p) => p.order_state !== 'none').length}</div>
                <p style={{ margin: 0 }}>{projects.filter((p) => p.order_state === 'paid').length} delivered clean videos</p>
              </div>
            </section>

            <section className="workflow-grid">
              <div className="step-card">
                <div className="step-num">1</div>
                <h3>Add &amp; Confirm Product</h3>
                <p style={{ margin: 0 }}>Take clear photos with your phone camera and confirm your product details.</p>
              </div>
              <div className="step-card">
                <div className="step-num">2</div>
                <h3>Plan Storyboard</h3>
                <p style={{ margin: 0 }}>Chat with Voxora AI until all 7 details are ready, then watch your animated preview.</p>
              </div>
              <div className="step-card">
                <div className="step-num">3</div>
                <h3>Preview &amp; Download</h3>
                <p style={{ margin: 0 }}>Lock your price, watch the watermarked preview, and pay only when you are ready for the clean video.</p>
              </div>
            </section>

            {health && (
              <section className="card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
                <div>
                  <strong>System Status</strong>
                  <div className="hint" style={{ marginTop: 2 }}>
                    {Object.entries(health.engines)
                      .map(([k, v]) => `${k}: ${v.ready ? 'Ready' : 'Offline'}`)
                      .join(' · ')}
                  </div>
                </div>
                <span className="tier-pill">{health.test_mode ? 'Test Mode Active' : 'Production Mode'}</span>
              </section>
            )}

            {projects.length > 0 && (
              <section className="card">
                <h2>Recent Projects</h2>
                {projects.slice(0, 4).map((p) => (
                  <div
                    key={p.id}
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      padding: '12px 0',
                      borderTop: '1px solid var(--border)',
                    }}
                  >
                    <div>
                      <strong>{p.name}</strong>
                      <div className="hint" style={{ marginTop: 2 }}>
                        {p.product_name || 'No product imported'} · {p.status.replaceAll('_', ' ')} · {p.order_state==='review'?'Preview ready · Open Studio':p.order_state==='staged'?'In production':p.order_state.replaceAll('_',' ')}
                      </div>
                    </div>
                    <button
                      className="secondary"
                      onClick={() => {
                        setActiveProject(p);
                        setTab('studio');
                      }}
                    >
                      Open Studio →
                    </button>
                  </div>
                ))}
              </section>
            )}
          </div>
        ) : tab === 'products' ? (
          <ProductsView products={products} onRefresh={refresh} onOpenCapture={(tok) => setCaptureToken(tok)} />
        ) : tab === 'projects' ? (
          <section>
            <div className="section-bar">
              <h2>Your Projects</h2>
              <button className="primary" onClick={() => { setProjErr(''); setShowNewProj(true); }}>
                + New Project
              </button>
            </div>
            {projects.length ? (
              projects.map((p) => (
                <div className="card" key={p.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                  <div>
                    <h3>{p.name}</h3>
                    <p style={{ margin: 0 }}>
                      {p.product_name || 'No product imported'} · {p.status} · {p.order_state==='review'?'Preview ready · Open Studio':p.order_state==='staged'?'In production':p.order_state.replaceAll('_',' ')}
                    </p>
                  </div>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <button
                      className="text-btn"
                      onClick={async () => {
                        if (!window.confirm(`Delete "${p.name}"?`)) return;
                        await api(`/projects/${p.id}`, { method: 'DELETE' });
                        if (activeProject?.id === p.id) setActiveProject(null);
                        await refresh();
                      }}
                    >
                      Delete
                    </button>
                    <button
                      className="primary"
                      onClick={() => {
                        setActiveProject(p);
                        setTab('studio');
                      }}
                    >
                      Open →
                    </button>
                  </div>
                </div>
              ))
            ) : (
              <div className="card">
                <p style={{ margin: 0 }}>No projects yet. Click <strong>+ New Project</strong> to start your first video.</p>
              </div>
            )}

            {showNewProj && (
              <div
                className="sheet-backdrop"
                onClick={() => !projBusy && setShowNewProj(false)}
                onKeyDown={(e) => {
                  if (e.key === 'Escape' && !projBusy) setShowNewProj(false);
                }}
              >
                <div className="sheet-card" role="dialog" aria-modal="true" aria-label="New Project" onClick={(e) => e.stopPropagation()}>
                  <div className="sheet-head">
                    <h2>New Project</h2>
                    <button type="button" className="text-btn" disabled={projBusy} onClick={() => setShowNewProj(false)} aria-label="Close">
                      ✕
                    </button>
                  </div>
                  {projErr && <p className="inline-error" role="alert">{projErr}</p>}
                  <label>
                    Project Name
                    <input
                      autoFocus
                      disabled={projBusy}
                      value={projName}
                      onChange={(e) => setProjName(e.target.value)}
                      onKeyDown={async (e) => {
                        if (e.key === 'Enter' && projName.trim() && !projBusy) {
                          e.preventDefault();
                          setProjBusy(true);
                          setProjErr('');
                          try {
                            await api('/projects', jsonReq({ name: projName, product_id: projProd || null }));
                            setProjName('');
                            setProjProd('');
                            setShowNewProj(false);
                            await refresh();
                          } catch (err) {
                            setProjErr(err instanceof Error ? err.message : 'Could not create project');
                          } finally {
                            setProjBusy(false);
                          }
                        }
                      }}
                      placeholder="e.g. Launch Reel"
                    />
                  </label>
                  <label>
                    Import Product (optional)
                    <select disabled={projBusy} value={projProd} onChange={(e) => setProjProd(e.target.value)}>
                      <option value="">Choose later</option>
                      {products.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="controls" style={{ justifyContent: 'flex-end', marginBottom: 0 }}>
                    <button type="button" className="secondary" disabled={projBusy} onClick={() => setShowNewProj(false)}>
                      Cancel
                    </button>
                    <button
                      className="primary"
                      disabled={projBusy || !projName.trim()}
                      onClick={async () => {
                        setProjBusy(true);
                        setProjErr('');
                        try {
                          await api('/projects', jsonReq({ name: projName, product_id: projProd || null }));
                          setProjName('');
                          setProjProd('');
                          setShowNewProj(false);
                          await refresh();
                        } catch (err) {
                          setProjErr(err instanceof Error ? err.message : 'Could not create project');
                        } finally {
                          setProjBusy(false);
                        }
                      }}
                    >
                      {projBusy ? 'Creating…' : 'Create Project'}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </section>
        ) : activeProject ? (
          <StudioView key={activeProject.id}
            me={me}
            project={activeProject}
            products={products}
            onBack={() => setTab('projects')}
            onRefreshProjects={refresh}
          />
        ) : null}
      </main>
    </>
  );
}

createRoot(document.getElementById('root')!).render(<App />);
