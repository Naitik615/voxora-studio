import { useEffect, useState } from 'react';
import { api, apiUrl, jsonReq } from '../api';
import { ModelViewer } from './ModelViewer';
import './production.css';

const tierLabel = (quality?:string) => quality==='cinema'?'Cinema · Wan A14B':quality==='high'?'High · Wan 5B':quality==='standard'?'Standard · Wan 1.3B':'Legacy · Auto';
type RequestRow = { quality?:string; id:string; name:string; email:string; product:string; state:string; updated:string; issue?:string; seconds:string; amount:number };
type Hardware = {gpu:string; vram:number; ram:number|null};
type Recommendation = Hardware & {model:string; sizes:number[][]; steps:number; fps:number; reason:string};
const cards: Record<string,number>={'T4':16,'RTX 4090':24,'RTX 5090':32,L4:24,A100:80,H100:80,'Other CUDA':0};
type Details = {
  hardware?:Recommendation;
  draft?:string; state:string; photos:{filename:string;angle:string;original:boolean}[]; model:boolean;
  product:{name:string;description:string;profile:unknown};
  storyboard:{summary:string;scenes:{title:string;visual:string;seconds:number;camera?:string}[]};
  review?:{reviewer:string;passes:number;clips:number;seconds:number;repairs:string[]};
  planner?:string;plan?:{prompt:string;photo:number;source?:string;keyframe?:string}[];
};
const labels:Record<string,string>={submitted:'Needs review',preparing:'Preparing notebooks',production:'In production',staged:'Private draft',review:'Preview sent',awaiting_payment:'Awaiting payment',paid:'Paid'};
type AdminUser = { id: string; email: string; full_name: string; email_verified: boolean; approved: boolean; tier: string; created_at: string };
type AdminPayment = {
  kind: 'slot' | 'order';
  id: string;
  title: string;
  user_email: string;
  user_name: string;
  amount_inr: number;
  pending: boolean;
  status: string;
  utr: string;
  updated_at: string;
};
type AdminModelRequest = {
  id: string;
  name: string;
  description: string;
  status: string;
  confirmed: boolean;
  created_at: string;
  user_email: string;
  user_name: string;
  has_model: boolean;
  photos: { id: string; filename: string; angle: string }[];
};

export function ProductionDesk(){
  const [deskTab, setDeskTab] = useState<'requests' | 'models' | 'payments' | 'users'>('requests');
  const [rows,setRows]=useState<RequestRow[]>([]);
  const [models, setModels] = useState<AdminModelRequest[]>([]);
  const [payments, setPayments] = useState<AdminPayment[]>([]);
  const [payBusy, setPayBusy] = useState('');
  const [modelBusy, setModelBusy] = useState('');
  const [modelMsg, setModelMsg] = useState('');
  const [modelVersion, setModelVersion] = useState(0);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [userBusy, setUserBusy] = useState('');
  const [selected,select]=useState('');
  const [filter,setFilter]=useState('');
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(true);
  async function refresh(){
    try{
      const [reqs, mods, pays, usrs] = await Promise.all([
        api<RequestRow[]>('/production'),
        api<AdminModelRequest[]>('/production/models').catch(() => [] as AdminModelRequest[]),
        api<AdminPayment[]>('/production/payments').catch(() => [] as AdminPayment[]),
        api<AdminUser[]>('/production/users').catch(() => [] as AdminUser[]),
      ]);
      setRows(reqs);setModels(mods);setPayments(pays);setUsers(usrs);setError('');
    }
    catch(e){setError(String(e));}
    finally{setLoading(false);}
  }
  async function uploadModel(pid: string, file?: File) {
    if (!file) return;
    setModelBusy(pid);setError('');setModelMsg('');
    try {
      const form = new FormData();
      form.append('file', file);
      const res = await api<{ status: string; emailed: boolean }>(`/production/models/${pid}/upload`, {
        method: 'POST',
        body: form,
      });
      setModelMsg(res.emailed ? '3D model uploaded and customer notified by email.' : '3D model uploaded.');
      setModelVersion((v) => v + 1);
      await refresh();
    } catch (e) { setError(String(e)); }
    finally { setModelBusy(''); }
  }
  async function handlePayment(kind: 'slot' | 'order', id: string, action: 'approve' | 'reject') {
    setPayBusy(id);setError('');
    try {
      await api(`/production/payments/${kind}/${id}/${action}`, { method: 'POST' });
      await refresh();
    } catch (e) { setError(String(e)); }
    finally { setPayBusy(''); }
  }
  async function toggleUser(uid: string, approve: boolean) {
    setUserBusy(uid);setError('');
    try {
      await api(`/production/users/${uid}/${approve ? 'approve' : 'revoke'}`, { method: 'POST' });
      await refresh();
    } catch (e) { setError(String(e)); }
    finally { setUserBusy(''); }
  }
  useEffect(()=>{refresh();const timer=setInterval(refresh,10000);return ()=>clearInterval(timer);},[]);
  const visible=rows.filter(r=>[r.name,r.email,r.product,labels[r.state]].join(' ').toLowerCase().includes(filter.toLowerCase()));
  const row=visible.find(r=>r.id===selected)||visible[0];
  const pendingCount = users.filter(u => !u.approved).length;
  const pendingModels = models.filter(m => m.status === 'model_requested').length;
  const pendingPayments = payments.filter(p => p.pending).length;
  return <div className="production">
    <div className="prod-line"><div><div className="eyebrow">Admin Desk</div><h1>Production desk</h1></div>
      <div className="controls" style={{ margin: 0 }}>
        <div className="studio-tabs">
          <button type="button" className={`studio-tab ${deskTab === 'requests' ? 'active' : ''}`} onClick={() => setDeskTab('requests')}>Requests ({rows.length})</button>
          <button type="button" className={`studio-tab ${deskTab === 'models' ? 'active' : ''}`} onClick={() => setDeskTab('models')}>3D Models ({pendingModels} pending)</button>
          <button type="button" className={`studio-tab ${deskTab === 'payments' ? 'active' : ''}`} onClick={() => setDeskTab('payments')}>Payments ({pendingPayments} pending)</button>
          <button type="button" className={`studio-tab ${deskTab === 'users' ? 'active' : ''}`} onClick={() => setDeskTab('users')}>Users ({pendingCount} pending)</button>
        </div>
        <button className="secondary" onClick={refresh}>Refresh</button>
      </div></div>
    {error&&<p role="alert">{error}</p>}
    {modelMsg&&<p className="hint" style={{ margin: '0 0 12px' }}>{modelMsg}</p>}
    {deskTab === 'payments' ? (
      <div className="card">
        <h2>UPI Payment Approvals</h2>
        {!payments.length ? <p>No UPI payments submitted yet.</p> : payments.map(p => (
          <div key={`${p.kind}-${p.id}`} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', padding: '12px 0', borderTop: '1px solid var(--border)' }}>
            <div>
              <strong>{p.title} · ₹{p.amount_inr}</strong>{' '}
              <span className="tier-pill">{p.pending ? 'Pending Approval' : p.status}</span>
              <div className="hint" style={{ marginTop: 2 }}>
                {p.user_name ? `${p.user_name} · ` : ''}{p.user_email} · UTR: <code>{p.utr}</code> · {new Date(p.updated_at).toLocaleString()}
              </div>
            </div>
            {p.pending && (
              <div style={{ display: 'flex', gap: 8 }}>
                <button className="secondary" disabled={payBusy === p.id} onClick={() => void handlePayment(p.kind, p.id, 'reject')}>
                  Reject
                </button>
                <button className="primary" disabled={payBusy === p.id} onClick={() => void handlePayment(p.kind, p.id, 'approve')}>
                  {payBusy === p.id ? 'Approving…' : 'Approve Payment'}
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    ) : deskTab === 'models' ? (
      <div className="card">
        <h2>3D Model Requests</h2>
        {!models.length ? <p>No 3D model requests yet.</p> : models.map(m => (
          <div key={m.id} style={{ padding: '16px 0', borderTop: '1px solid var(--border)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <div>
                <strong>{m.name}</strong>{' '}
                <span className="tier-pill">
                  {m.confirmed ? 'Confirmed' : m.status === 'model_requested' ? 'Needs 3D Model' : 'Model Ready'}
                </span>
                <div className="hint" style={{ marginTop: 2 }}>
                  {m.user_name ? `${m.user_name} · ` : ''}{m.user_email} · {m.photos.length} photo(s) · {new Date(m.created_at).toLocaleString()}
                </div>
                {m.description && <p style={{ margin: '6px 0 0' }}>{m.description}</p>}
              </div>
              <label className="upload">
                {modelBusy === m.id ? 'Uploading…' : m.has_model ? 'Replace .glb Model' : 'Upload .glb Model'}
                <input
                  type="file"
                  accept=".glb,model/gltf-binary"
                  disabled={modelBusy === m.id}
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    e.target.value = '';
                    void uploadModel(m.id, f);
                  }}
                />
              </label>
            </div>
            {m.has_model && (
              <div style={{ marginTop: 12, maxWidth: 360 }}>
                <ModelViewer
                  productId={m.id}
                  source={apiUrl(`/production/models/${m.id}/model`)}
                  refreshKey={modelVersion}
                />
              </div>
            )}
            {m.photos.length > 0 && (
              <div className="photos" style={{ marginTop: 10 }}>
                {m.photos.map(ph => (
                  <div className="photo-item" key={ph.id}>
                    <img src={apiUrl(`/production/models/${m.id}/photos/${ph.id}`)} alt={ph.angle} />
                    <a
                      className="text-btn"
                      href={apiUrl(`/production/models/${m.id}/photos/${ph.id}`)}
                      download={ph.filename}
                      style={{ textAlign: 'center', display: 'block', marginTop: 4 }}
                    >
                      Download ({ph.angle})
                    </a>
                  </div>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
    ) : deskTab === 'users' ? (
      <div className="card">
        <h2>User Access Approvals</h2>
        {!users.length ? <p>No registered users yet.</p> : users.map(u => (
          <div key={u.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', padding: '12px 0', borderTop: '1px solid var(--border)' }}>
            <div>
              <strong>{u.full_name || u.email}</strong> <span className="tier-pill">{u.approved ? 'Approved' : 'Pending'}</span>
              <div className="hint" style={{ marginTop: 2 }}>{u.email} · Joined {new Date(u.created_at).toLocaleString()}</div>
            </div>
            <div>
              {u.approved ? (
                <button className="secondary" disabled={userBusy === u.id} onClick={() => toggleUser(u.id, false)}>Revoke Access</button>
              ) : (
                <button className="primary" disabled={userBusy === u.id} onClick={() => toggleUser(u.id, true)}>{userBusy === u.id ? 'Approving…' : 'Approve User'}</button>
              )}
            </div>
          </div>
        ))}
      </div>
    ) : (
    <div className="prod-grid">
      <aside className="card">
        <h3>Requests · {rows.length}</h3>
        <input aria-label="Filter requests" placeholder="Project, customer or status" value={filter} onChange={e=>setFilter(e.target.value)}/>
        {visible.map(r=><button className="prod-item" aria-current={r.id===row?.id} key={r.id} onClick={()=>select(r.id)}>
          <small>{labels[r.state]} · {r.seconds}s</small><span>{tierLabel(r.quality)}</span><strong>{r.name}</strong>{r.email}
          <small>{new Date(r.updated).toLocaleString()}</small></button>)}
        {!visible.length&&<p>{loading?'Loading…':'No matching requests.'}</p>}
      </aside>
      {row?<OrderDetail key={row.id} row={row} refresh={refresh}/>:<div className="card"><h2>Production queue</h2><p>Submitted projects appear here automatically. Quotes stay with the customer until they confirm.</p></div>}
    </div>
    )}
  </div>;
}

function HardwareChoice({row,busy,rebuild,generate}:{row:RequestRow;busy:boolean;rebuild:boolean;generate:(h:Hardware)=>void}){
  const [gpu,selectGpu]=useState('');
  const [memory,setMemory]=useState('');
  const [ram,setRam]=useState('');
  const [plan,setPlan]=useState<Recommendation>();
  const [error,setError]=useState('');
  const vram=Number(memory);
  const host=ram===''?null:Number(ram);
  const ready=plan && plan.gpu===gpu && plan.vram===vram && plan.ram===host;
  useEffect(()=>{
    setError('');setPlan(undefined);
    if(!gpu||!vram)return;
    let active=true;
    const timer=setTimeout(()=>{
      api<Recommendation>('/production/'+row.id+'/hardware',jsonReq({gpu,vram,ram:host}))
        .then(p=>{if(active)setPlan(p);})
        .catch(e=>{if(active)setError(String(e));});
    },250);
    return ()=>{active=false;clearTimeout(timer);};
  },[gpu,vram,host,row.id,row.quality]);
  return <fieldset className="gpu-choice" disabled={busy}>
    <legend>Which GPU will run the notebooks?</legend>
    <p>Customer selection · <b>{tierLabel(row.quality)}</b></p>
    {row.quality==='cinema'&&<p>Choose at least 24 GB VRAM and enter at least 64 GB system RAM.</p>}
    <div className="gpu-inputs">
      <label>Graphics card<select value={gpu} onChange={e=>{
        const name=e.target.value;
        selectGpu(name);setMemory(String(cards[name]||''));setRam('');
      }}>
        <option value="">Select a GPU</option>
        {Object.keys(cards).map(k=><option key={k} value={k}>{k==='T4'?'Colab T4':k}</option>)}
      </select></label>
      <label>GPU VRAM (GB)<input type="number" min={16} max={cards[gpu]||512} value={memory} onChange={e=>setMemory(e.target.value)}/></label>
      <label>System RAM (GB)<input type="number" min={12} max={8192} placeholder={row.quality==="cinema"?"Required":"Optional"} value={ram} onChange={e=>setRam(e.target.value)}/></label>
    </div>
    <small>Enter memory for one GPU. Both files will target this configuration.</small>
    {error&&<p role="alert">{error}</p>}
    {ready&&<div className="gpu-result" aria-live="polite">
      <strong>{plan.model}</strong> · {plan.sizes[0][0]} × {plan.sizes[0][1]} · {plan.fps} fps · {plan.steps} steps
      <div>{plan.reason}</div>
      {plan.fps===24&&<small>Requires BF16 and a compatible PyTorch build. Reserve at least 24 GB system RAM.</small>}
    </div>}
    <button className="primary" disabled={!ready||busy} onClick={()=>generate({gpu,vram,ram:host})}>
      {busy?'Working…':rebuild?'Rebuild both notebooks':'Approve & prepare notebooks'}
    </button>
  </fieldset>;
}

function OrderDetail({row,refresh}:{row:RequestRow;refresh:()=>Promise<void>}){
  const [d,set]=useState<Details>();
  const [error,fail]=useState('');
  const [busy,work]=useState('');
  const [file,choose]=useState<File>();
  const [confirm,ask]=useState(false);
  const [product,setProduct]=useState(false);
  const [checked,setChecked]=useState<number[]>([]);
  const base='/production/'+row.id;
  const link=(name:string)=>apiUrl(base+'/files/'+name);
  useEffect(()=>{
    let active=true;
    ask(false);setProduct(false);setChecked([]);
    api<Details>(base).then(v=>{if(active)set(v);}).catch(e=>{if(active)fail(String(e));});
    return ()=>{active=false;};
  },[base,row.updated]);
  async function action(name:string,hardware?:Hardware){
    work(name);fail('');
    try{
      const body=new FormData();
      if(name==='upload'&&file)body.set('file',file);
      const result=await api<{emailed?:boolean}>(base+'/'+name+(name==='send'?'?draft='+encodeURIComponent(d?.draft||''):''),hardware?jsonReq(hardware):name==='send'?jsonReq({product,scenes:[...checked].sort((a,b)=>a-b)}):{method:'POST',body:name==='upload'?body:undefined});
      if(result.emailed===false)fail('Preview published in Studio. Email delivery failed.');
      choose(undefined);ask(false);
    }catch(e){fail(String(e));}
    finally{await refresh();work('');}
  }
  const staged=row.state==='staged';
  return <article className="card">
    <div className="prod-line"><strong>{labels[row.state]}</strong><span>{row.seconds}s · ₹{(row.amount/100).toLocaleString('en-IN')}</span></div>
    <h2>{row.name}</h2><p>{row.email} · {tierLabel(row.quality)}</p>
    {row.issue&&<p role="alert">{row.issue}</p>}
    {error&&<p role="alert">{error}</p>}
    {d&&d.state===row.state&&<>
      <h3>{d.product.name}</h3><p>{d.product.description}</p>
      <div className="prod-images">{d.photos.map((p,i) => <div className="prod-photo-card" key={i}><a href={link('photo-'+i)} target="_blank" rel="noreferrer">
        <img loading="lazy" src={link('photo-'+i)} alt={p.filename}/>{i+1} · {p.angle}</a>{p.original?<a href={link('original-'+i)}>Original ↓</a>:<small className="hint" style={{marginTop:0}}>Stored PNG</small>}</div>)}</div>
      {d.model?<details><summary>Inspect 3D model</summary><ModelViewer productId={row.id} source={link('model.glb')}/><a href={link('model.glb')}>Download GLB</a></details>:<p>No 3D model was submitted.</p>}
      <details><summary>Product profile</summary><pre>{JSON.stringify(d.product.profile,null,2)}</pre></details>
      <h3>Approved storyboard</h3><p>{d.storyboard.summary}</p>
      {d.storyboard.scenes.map((s,i)=><section key={i} className="prod-scene"><div className="scene-head"><strong>{i+1}. {s.title}</strong><span className="tier-pill">{s.seconds}s</span></div><p style={{marginBottom:6}}>{s.visual}</p><small className="hint" style={{marginTop:0}}>{s.camera}</small>
        {d.plan&&<div className="prod-plan-note"><b>{d.plan[i].source || "Photo"} · Reference {d.plan[i].photo+1}</b> — {d.plan[i].prompt}{d.plan[i].keyframe&&<small className="hint">{d.plan[i].keyframe}</small>}</div>}</section>)}
      <details><summary>Full storyboard, sound and lighting</summary><pre>{JSON.stringify(d.storyboard,null,2)}</pre></details>

      {row.state==='preparing'&&<p>Planning shots, building both notebooks and checking them with Velona. This page refreshes automatically.</p>}
      {d.plan&&<><h3>Production files</h3>{d.hardware&&<strong>{d.hardware.gpu} · {d.hardware.vram} GB VRAM · {d.hardware.model}</strong>}<p>{d.planner} · Includes private product photos</p>
        {d.review&&<details><summary>Static checks passed · {d.review.passes} review passes · {d.review.clips} clips</summary>
          <p>{d.review.reviewer} checked both files. GPU execution and visual inspection are still required.</p>
          {d.review.repairs.map((issue,i)=><p key={i}>Pass {i+1} · {issue}</p>)}</details>}
        <div className="controls">{['colab','jupyter'].map(t=><a className="secondary" key={t} href={link(t+'.ipynb')}>Download {t==='colab'?'Colab':'Jupyter'} notebook</a>)}</div></>}
      {['submitted','production'].includes(row.state)&&<HardwareChoice row={row} key={row.state} busy={!!busy} rebuild={row.state==='production'} generate={hw=>action(row.state==='production'?'approve?rebuild=true':'approve',hw)}/>}
      {(row.state==='production'||staged)&&<>
        <h3>{staged?'Replace draft':'Upload finished commercial'}</h3>
        <input key={row.updated} type="file" accept="video/mp4" onChange={e=>{choose(e.target.files?.[0]);ask(false);}}/>
        <p>MP4 up to 512 MB. Upload stays private until you send the preview.</p>
        <button className="secondary" disabled={!!busy||!file} onClick={()=>action('upload')}>{busy==='upload'?'Preparing preview…':'Upload private draft'}</button>
      </>}
      {staged&&<><h3>Customer preview</h3>
        <video controls src={link('preview')+'?v='+encodeURIComponent(row.updated)}/>
        <p><a href={link('master')} target="_blank" rel="noreferrer">Review clean master</a></p>
        <h3>Verify this draft before sending</h3>
        <label className="prod-check"><input type="checkbox" checked={product} onChange={e=>{setProduct(e.target.checked);ask(false);}}/>
          <span>I checked the shape, colours and branding against {d.model?'the submitted 3D model':'the photos (no 3D model supplied)'}, including every interaction.</span></label>
        {d.storyboard.scenes.map((s,i)=><label className="prod-check" key={i}>
          <input type="checkbox" checked={checked.includes(i+1)} onChange={e=>{
            setChecked(e.target.checked?[...checked,i+1]:checked.filter(n=>n!==i+1));ask(false);
          }}/><span><strong>Scene {i+1} · {s.seconds}s</strong> — matches the approved action, camera, timing and copy.<small className="hint">{s.visual} {s.camera}</small></span>
        </label>)}
        {confirm&&<p>Publish to {row.email} and send the ready notification?</p>}
        <div className="controls">
          <button className="primary" disabled={!!busy||!!file||!product||!checked.length||checked.length!==d.storyboard.scenes.length} onClick={()=>confirm?action('send'):ask(true)}>{confirm?'Confirm and notify customer':'Send preview'}</button>
          {confirm&&<button className="secondary" onClick={()=>ask(false)}>Cancel</button>}
        </div>
      </>}
    </>}
  </article>;
}
