import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { api, jsonReq } from './api';
import { AuthView } from './components/AuthView';
import { CaptureHud } from './components/CaptureHud';
import { ProductsView } from './components/ProductsView';
import { StudioView } from './components/StudioView';
import './style.css';
import type { Me, Product, Project } from './types';

function App() {
  const pathMatch = window.location.pathname.match(/^\/capture\/([^/]+)$/);
  const [captureToken, setCaptureToken] = useState<string | null>(pathMatch ? pathMatch[1] : null);
  const [me, setMe] = useState<Me | null>(null);
  const [products, setProducts] = useState<Product[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [tab, setTab] = useState<'dashboard' | 'products' | 'projects' | 'studio'>('dashboard');
  const [activeProject, setActiveProject] = useState<Project | null>(null);
  const [projName, setProjName] = useState('');
  const [projProd, setProjProd] = useState('');

  async function refresh() {
    const [p, j] = await Promise.all([api<Product[]>('/products'), api<Project[]>('/projects')]);
    setProducts(p);
    setProjects(j);
  }

  useEffect(() => {
    if (captureToken) return;
    api<Me>('/me')
      .then(async (user) => {
        setMe(user);
        await refresh();
      })
      .catch(() => {});
  }, [captureToken]);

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
        <div className="logo">
          voxora<span>✳</span>
        </div>
        {me && (
          <>
            <nav>
              <button className={tab === 'dashboard' ? 'active' : ''} onClick={() => setTab('dashboard')}>
                Dashboard
              </button>
              <button className={tab === 'products' ? 'active' : ''} onClick={() => setTab('products')}>
                Products
              </button>
              <button className={tab === 'projects' || tab === 'studio' ? 'active' : ''} onClick={() => setTab('projects')}>
                Projects
              </button>
            </nav>
            <div className="account">
              <span className="tier-pill">{me.tier}</span>
              <span>{me.email}</span>
              <button
                onClick={async () => {
                  await api('/auth/logout', { method: 'POST' });
                  setMe(null);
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
          <AuthView
            onAuth={async (user) => {
              setMe(user);
              await refresh();
            }}
          />
        ) : tab === 'dashboard' ? (
          <div>
            <p className="eyebrow">Dashboard</p>
            <h1>Welcome back</h1>
            <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))' }}>
              <div className="card">
                <h3>Products</h3>
                <p>{products.length} total ({products.filter((p) => p.confirmed).length} confirmed)</p>
                <button className="secondary" onClick={() => setTab('products')}>
                  Manage Products
                </button>
              </div>
              <div className="card">
                <h3>Projects</h3>
                <p>{projects.length} total</p>
                <button className="secondary" onClick={() => setTab('projects')}>
                  Open Projects
                </button>
              </div>
              <div className="card">
                <h3>Orders</h3>
                <p>{projects.filter((p) => p.order_state !== 'none').length} active / completed</p>
              </div>
            </div>
          </div>
        ) : tab === 'products' ? (
          <ProductsView products={products} onRefresh={refresh} onOpenCapture={(tok) => setCaptureToken(tok)} />
        ) : tab === 'projects' ? (
          <div className="grid">
            <section className="card">
              <h2>New Project</h2>
              <label>
                Project Name
                <input value={projName} onChange={(e) => setProjName(e.target.value)} placeholder="e.g. Launch Reel" />
              </label>
              <label>
                Import Product (optional)
                <select value={projProd} onChange={(e) => setProjProd(e.target.value)}>
                  <option value="">Choose later</option>
                  {products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="primary"
                disabled={!projName.trim()}
                onClick={async () => {
                  await api('/projects', jsonReq({ name: projName, product_id: projProd || null }));
                  setProjName('');
                  await refresh();
                }}
              >
                Create Project
              </button>
            </section>
            <section>
              <h2>Your Projects</h2>
              {projects.length ? (
                projects.map((p) => (
                  <div className="card" key={p.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <div>
                      <h3>{p.name}</h3>
                      <p style={{ margin: 0 }}>
                        {p.product_name || 'No product imported'} · {p.status} · Order: {p.order_state}
                      </p>
                    </div>
                    <div style={{ display: 'flex', gap: 8 }}>
                      <button
                        className="text-btn"
                        onClick={async () => {
                          if (!window.confirm(`Delete "${p.name}"?`)) return;
                          await api(`/projects/${p.id}`, { method: 'DELETE' });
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
                <p>No projects yet.</p>
              )}
            </section>
          </div>
        ) : activeProject ? (
          <StudioView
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
