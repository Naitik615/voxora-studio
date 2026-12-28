import { useEffect, useState } from 'react';
import { api, apiUrl } from '../api';
import { ModelViewer } from './ModelViewer';
import './production.css';

type RequestRow = { id:string; name:string; email:string; product:string; state:string; updated:string; issue?:string; seconds:string; amount:number };
type Details = {
  draft?:string; state:string; photos:{filename:string;angle:string;original:boolean}[]; model:boolean;
  product:{name:string;description:string;profile:unknown};
  storyboard:{summary:string;scenes:{title:string;visual:string;seconds:number;camera?:string}[]};
  planner?:string;plan?:{prompt:string;photo:number}[];
};
const labels:Record<string,string>={submitted:'Needs review',preparing:'Preparing notebooks',production:'In production',staged:'Private draft',review:'Preview sent',awaiting_payment:'Awaiting payment',paid:'Paid'};
export function ProductionDesk(){
  const [rows,setRows]=useState<RequestRow[]>([]);
  const [selected,select]=useState('');
  const [filter,setFilter]=useState('');
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(true);
  async function refresh(){
    try{setRows(await api<RequestRow[]>('/production'));setError('');}
    catch(e){setError(String(e));}
    finally{setLoading(false);}
  }
  useEffect(()=>{refresh();const timer=setInterval(refresh,10000);return ()=>clearInterval(timer);},[]);
  const visible=rows.filter(r=>[r.name,r.email,r.product,labels[r.state]].join(' ').toLowerCase().includes(filter.toLowerCase()));
  const row=visible.find(r=>r.id===selected)||visible[0];
  return <div className="production">
    <div className="prod-line"><div><div className="eyebrow">Engine 4</div><h1>Production desk</h1></div>
      <button className="secondary" onClick={refresh}>Refresh requests</button></div>
    {error&&<p role="alert">{error}</p>}
    <div className="prod-grid">
      <aside className="card">
        <h3>Requests · {rows.length}</h3>
        <input aria-label="Filter requests" placeholder="Project, customer or status" value={filter} onChange={e=>setFilter(e.target.value)}/>
        {visible.map(r=><button className="prod-item" aria-current={r.id===row?.id} key={r.id} onClick={()=>select(r.id)}>
          <small>{labels[r.state]} · {r.seconds}s</small><strong>{r.name}</strong>{r.email}
          <small>{new Date(r.updated).toLocaleString()}</small></button>)}
        {!visible.length&&<p>{loading?'Loading…':'No matching requests.'}</p>}
      </aside>
      {row?<OrderDetail key={row.id} row={row} refresh={refresh}/>:<div className="card"><h2>Production queue</h2><p>Submitted projects appear here automatically. Quotes stay with the customer until they confirm.</p></div>}
    </div>
  </div>;
}

function OrderDetail({row,refresh}:{row:RequestRow;refresh:()=>Promise<void>}){
  const [d,set]=useState<Details>();
  const [error,fail]=useState('');
  const [busy,work]=useState('');
  const [file,choose]=useState<File>();
  const [confirm,ask]=useState(false);
  const base='/production/'+row.id;
  const link=(name:string)=>apiUrl(base+'/files/'+name);
  useEffect(()=>{
    let active=true;
    ask(false);
    api<Details>(base).then(v=>{if(active)set(v);}).catch(e=>{if(active)fail(String(e));});
    return ()=>{active=false;};
  },[base,row.updated]);
  async function action(name:string){
    work(name);fail('');
    try{
      const body=new FormData();
      if(name==='upload'&&file)body.set('file',file);
      const result=await api<{emailed?:boolean}>(base+'/'+name+(name==='send'?'?draft='+encodeURIComponent(d?.draft||''):''),{method:'POST',body:name==='upload'?body:undefined});
      if(result.emailed===false)fail('Preview published in Studio. Email delivery failed.');
      choose(undefined);ask(false);
    }catch(e){fail(String(e));}
    finally{await refresh();work('');}
  }
  const staged=row.state==='staged';
  return <article className="card">
    <div className="prod-line"><strong>{labels[row.state]}</strong><span>{row.seconds}s · ₹{(row.amount/100).toLocaleString('en-IN')}</span></div>
    <h2>{row.name}</h2><p>{row.email}</p>
    {row.issue&&<p role="alert">{row.issue}</p>}
    {error&&<p role="alert">{error}</p>}
    {d&&d.state===row.state&&<>
      <h3>{d.product.name}</h3><p>{d.product.description}</p>
      <div className="prod-images">{d.photos.map((p,i) => <div key={i}><a href={link('photo-'+i)} target="_blank" rel="noreferrer">
        <img loading="lazy" src={link('photo-'+i)} alt={p.filename}/>{i+1} · {p.angle}</a><br/>{p.original?<a href={link('original-'+i)}>Original ↓</a>:<small>Stored PNG</small>}</div>)}</div>
      {d.model?<details><summary>Inspect 3D model</summary><ModelViewer productId={row.id} source={link('model.glb')}/><a href={link('model.glb')}>Download GLB</a></details>:<p>No 3D model was submitted.</p>}
      <details><summary>Product profile</summary><pre>{JSON.stringify(d.product.profile,null,2)}</pre></details>
      <h3>Approved storyboard</h3><p>{d.storyboard.summary}</p>
      {d.storyboard.scenes.map((s,i)=><section key={i} className="prod-scene"><strong>{i+1}. {s.title} · {s.seconds}s</strong><p>{s.visual}</p>{s.camera}
        {d.plan&&<p><b>Photo {d.plan[i].photo+1}</b> · {d.plan[i].prompt}</p>}</section>)}
      <details><summary>Full storyboard, sound and lighting</summary><pre>{JSON.stringify(d.storyboard,null,2)}</pre></details>
      {row.state==='submitted'&&<button className="primary" disabled={!!busy} onClick={()=>action('approve')}>Approve &amp; prepare notebooks</button>}
      {row.state==='preparing'&&<p>Preparing shot directions with Velona. This page refreshes automatically.</p>}
      {d.plan&&<><h3>Production files</h3><p>{d.planner} · Includes private product photos</p>
        <div className="controls">{['colab','jupyter'].map(t=><a className="secondary" key={t} href={link(t+'.ipynb')}>Download {t==='colab'?'Colab':'Jupyter'} notebook</a>)}</div></>}
      {(row.state==='production'||staged)&&<>
        <h3>{staged?'Replace draft':'Upload finished commercial'}</h3>
        <input key={row.updated} type="file" accept="video/mp4" onChange={e=>{choose(e.target.files?.[0]);ask(false);}}/>
        <p>MP4 up to 512 MB. Upload stays private until you send the preview.</p>
        <button className="secondary" disabled={!!busy||!file} onClick={()=>action('upload')}>{busy==='upload'?'Preparing preview…':'Upload private draft'}</button>
      </>}
      {staged&&<><h3>Customer preview</h3>
        <video controls src={link('preview')+'?v='+encodeURIComponent(row.updated)}/>
        <p><a href={link('master')} target="_blank" rel="noreferrer">Review clean master</a></p>
        {confirm&&<p>Publish to {row.email} and send the ready notification?</p>}
        <button className="primary" disabled={!!busy||!!file} onClick={()=>confirm?action('send'):ask(true)}>{confirm?'Confirm and notify customer':'Send preview'}</button>
        {confirm&&<button className="secondary" onClick={()=>ask(false)}>Cancel</button>}
      </>}
    </>}
  </article>;
}
