import React, {useEffect, useMemo, useState} from 'react';

export function WorkspacePicker({path,api,close,select}) {
  const [location,setLocation]=useState(null),[input,setInput]=useState(path||''),[error,setError]=useState(''),[loading,setLoading]=useState(false);
  async function browse(value){
    setLoading(true);setError('');
    try{const result=await api('/api/directories?path='+encodeURIComponent(value||''));setLocation(result);setInput(result.path);}
    catch(e){setError(e.message);}finally{setLoading(false);}
  }
  useEffect(()=>{browse(path);},[]);
  useEffect(()=>{const key=e=>{if(e.key==='Escape')close();};window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key);},[close]);
  async function choose(){
    setLoading(true);setError('');
    try{await select(location.path);close();}catch(e){setError(e.message);}finally{setLoading(false);}
  }
  return <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)close();}}>
    <section className="picker" role="dialog" aria-modal="true" aria-labelledby="picker-title">
      <div className="picker-head"><div><div className="eyebrow">LOCAL FILESYSTEM</div><h2 id="picker-title">Change workspace</h2></div>
        <button className="subtle" onClick={close} aria-label="Close">Close</button></div>
      <form className="picker-path" onSubmit={e=>{e.preventDefault();browse(input);}}>
        <input autoFocus value={input} onChange={e=>setInput(e.target.value)} aria-label="Absolute directory path" placeholder="Enter an absolute path"/>
        <button className="subtle" disabled={loading}>Go</button>
      </form>
      <div className="picker-roots">{location?.roots.map(root=><button className="subtle" key={root} onClick={()=>browse(root)}>{root}</button>)}</div>
      <div className="picker-list">
        {location?.parent&&<button onClick={()=>browse(location.parent)}><span>↑</span> Parent directory</button>}
        {location?.children.map(c=><button key={c.path} onClick={()=>browse(c.path)}><span>▱</span> {c.name}</button>)}
        {location&&!location.children.length&&<p className="muted">No visible subdirectories.</p>}
        {location?.truncated&&<p className="muted">Showing the first 300 directories.</p>}
      </div>
      {error&&<p className="picker-error" role="alert">{error}</p>}
      <div className="picker-foot"><code>{location?.path||'Loading'}</code>
        <button className="send" disabled={!location||loading} onClick={choose}>Use directory</button></div>
    </section>
  </div>
}

const palette=['var(--jarvis-chart-1)','var(--jarvis-chart-2)','var(--jarvis-chart-3)',
  '#56d7ad','var(--jarvis-chart-4)','#e385ae','var(--jarvis-chart-1)','#8ac991'];
function treeModel(entries){
  const root={path:'',name:'Workspace',directory:true,children:[],weight:0};
  const nodes=new Map([['',root]]);
  const ordered=[...entries].sort((a,b)=>a.level-b.level);
  for(const e of ordered){
    const parent=e.path.includes('/')?e.path.slice(0,e.path.lastIndexOf('/')):'';
    const p=nodes.get(parent);if(!p)continue;
    const n={...e,children:[],weight:e.directory?0:Math.max(e.size||0,512)};
    p.children.push(n);nodes.set(e.path,n);
  }
  function weigh(n){if(n.directory)n.weight=Math.max(512,n.children.reduce((s,c)=>s+weigh(c),0));return n.weight;}
  weigh(root);return {root,nodes};
}
function point(r,a){return [160+r*Math.cos(a),160+r*Math.sin(a)];}
function sector(inner,outer,start,end){
  const e=Math.min(end,start+Math.PI*2-.0001),a=point(outer,start),b=point(outer,e),c=point(inner,e),d=point(inner,start),large=e-start>Math.PI?1:0;
  return 'M'+a.join(' ')+' A'+outer+' '+outer+' 0 '+large+' 1 '+b.join(' ')+' L'+c.join(' ')+' A'+inner+' '+inner+' 0 '+large+' 0 '+d.join(' ')+' Z';
}
function segments(node){
  const items=[...node.children].sort((a,b)=>b.weight-a.weight);
  if(items.length<=18)return items;
  return [...items.slice(0,17),{name:'Other files',path:node.path,weight:items.slice(17).reduce((s,c)=>s+c.weight,0),other:true}];
}
export function FileMap({entries,inspect}) {
  const model=useMemo(()=>treeModel(entries),[entries]);
  const [focus,setFocus]=useState('');
  const node=model.nodes.get(focus)||model.root;
  let slices=[],angle=-Math.PI/2;
  const children=segments(node),total=children.reduce((s,c)=>s+c.weight,0)||1;
  children.forEach((c,i)=>{
    const end=angle+Math.PI*2*c.weight/total, start=angle;
    slices.push({node:c,inner:48,outer:91,start,end,color:palette[i%palette.length]});
    if(c.directory&&!c.other&&c.children.length){
      let sub=start;const subnodes=segments(c),sum=subnodes.reduce((s,n)=>s+n.weight,0)||1;
      subnodes.forEach((n,j)=>{const next=sub+(end-start)*n.weight/sum;
        slices.push({node:n,inner:94,outer:145,start:sub,end:next,color:palette[i%palette.length],sub:true,shade:j});sub=next;});
    }
    angle=end;
  });
  function activate(n){if(n.other)return;if(n.directory)setFocus(n.path);else inspect(n.path);}
  function back(){setFocus(node.path.includes('/')?node.path.slice(0,node.path.lastIndexOf('/')):'');}
  return <div className="visual-card file-map">
    <div className="visual-head"><div><div className="eyebrow">WORKSPACE MAP</div><strong>{node.path||'Workspace'}</strong></div>
      {focus&&<button className="subtle" onClick={back}>Up one level</button>}</div>
    <svg viewBox="0 0 320 320" className="sunburst" aria-label="Interactive file size map">
      <circle cx="160" cy="160" r="151" fill="none" stroke="var(--jarvis-accent)" strokeOpacity=".4" strokeDasharray="2 5"/>
      {slices.map((s,i)=><path key={i} d={sector(s.inner,s.outer,s.start+.002,s.end-.002)}
        fill={s.color} opacity={s.sub ? .43+(s.shade%3)*.12 : .88} stroke="var(--jarvis-accent)" strokeWidth="1.5"
        role={s.node.other?undefined:'button'} tabIndex={s.node.other?undefined:0}
        aria-label={s.node.path||s.node.name} onClick={()=>activate(s.node)}
        onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();activate(s.node);}}}>
        <title>{s.node.name}</title></path>)}
      <text x="160" y="156" textAnchor="middle" className="map-count">{node.children.length}</text>
      <text x="160" y="172" textAnchor="middle" className="map-caption">ITEMS</text>
    </svg>
    <div className="map-legend">{children.slice(0,6).map((c,i)=><button key={i} onClick={()=>activate(c)} disabled={c.other}>
      <i style={{background:palette[i%palette.length]}}/>{c.name}</button>)}</div>
    <p className="visual-hint">Select a segment to explore. Segment size follows indexed file size.</p>
  </div>
}

function graphRows(commits){
  let lanes=[],rows=[];
  for(const c of commits){
    let lane=lanes.indexOf(c.hash);
    if(lane<0){lane=lanes.indexOf(null);if(lane<0)lane=lanes.length;lanes[lane]=c.hash;}
    rows.push({...c,lane});
    lanes[lane]=null;
    for(const parent of c.parents||[]){
      if(lanes.includes(parent))continue;
      if(lanes[lane]===null)lanes[lane]=parent;
      else{let slot=lanes.indexOf(null);if(slot<0)slot=lanes.length;lanes[slot]=parent;}
    }
  }
  return rows;
}
export function GitGraph({git,selected,inspect}){
  const rows=graphRows(git.commits||[]),width=Math.max(38,Math.min(180,(Math.max(0,...rows.map(r=>r.lane))+1)*18+20));
  const byHash=new Map(rows.map((r,i)=>[r.hash,{x:12+(r.lane%9)*18,y:i*64+32,lane:r.lane}]));
  const links=[];
  rows.forEach((r,i)=>{
    const a=byHash.get(r.hash);
    for(const p of r.parents||[]){const b=byHash.get(p);if(!b||b.y<=a.y)continue;
      links.push({d:'M'+a.x+' '+a.y+' C'+a.x+' '+(a.y+25)+' '+b.x+' '+(b.y-25)+' '+b.x+' '+b.y,color:palette[b.lane%palette.length]});}
  });
  return <div className="visual-card git-visual">
    <div className="visual-head"><div><div className="eyebrow">COMMIT GRAPH</div><strong>{git.available?git.branch:'Git unavailable'}</strong></div>
      <span className="graph-count">{git.changes||0} changes</span></div>
    {rows.length?<div className="git-graph-scroll"><div className="git-graph-body">
      <svg width={width} height={rows.length*64} aria-hidden="true">
        {links.map((l,i)=><path key={i} d={l.d} stroke={l.color} strokeWidth="2" fill="none" opacity=".8"/>)}
        {rows.map((r,i)=>{const n=byHash.get(r.hash);return <circle key={r.hash} cx={n.x} cy={n.y} r={selected===r.hash?6:4.5}
          fill={palette[r.lane%palette.length]} stroke="var(--jarvis-accent)" strokeWidth="2"/>;})}
      </svg>
      <div className="git-rows">{rows.map(r=><button key={r.hash} className={'graph-row '+(selected===r.hash?'selected':'')} onClick={()=>inspect(r.hash)}>
        <strong>{r.subject}</strong><small>{r.short} · {r.author} · {r.date.slice(0,10)}</small>
        {r.refs&&<span className="ref-tag">{r.refs}</span>}</button>)}</div>
    </div></div>:<p className="muted">No commits available.</p>}
  </div>
}

export function MissionRail({state,api,Icon,Spark}){
  const m=state.metrics||{},rate=m.decode_tps??state.last_decode?.value??0;
  const estimated=m.decode_tps!=null?m.decode_estimated:state.last_decode?.estimated;
  const [items,setItems]=useState([]),[error,setError]=useState(''),[loading,setLoading]=useState(false);
  const workspace=React.useRef(null);
  function merge(rows){
    setItems(old=>[...new Map([...old,...rows].map(row=>[row.id,row])).values()].sort((a,b)=>b.id-a.id));
  }
  useEffect(()=>{
    let active=true;
    if(workspace.current!==state.workspace){workspace.current=state.workspace;setItems([]);}
    api('/api/milestones?limit=50').then(data=>{if(active){merge(data.items);setError('');}})
      .catch(e=>{if(active)setError(e.message);});
    return()=>{active=false;};
  },[state.workspace,state.major_count]);
  async function older(){
    if(!items.length)return;
    setLoading(true);
    try{const data=await api('/api/milestones?limit=50&before='+items[items.length-1].id);
      merge(data.items);setError('');}catch(e){setError(e.message);}finally{setLoading(false);}
  }
  return <aside className="mission-rail">
    <div className="rail-head"><span className="eyebrow">LIVE TELEMETRY</span><i className={state.busy?'rail-live active':'rail-live'}/></div>
    <div className="rail-stage"><span className="rail-icon"><Icon name="pulse" size={18}/></span>
      <div><small>Current activity</small><strong>{state.busy?(state.stage||'Working'):'Standing by'}</strong>
        {state.busy&&state.phase_started&&<small>{Math.max(0,Math.floor(Date.now()/1000-state.phase_started))}s in phase</small>}</div></div>
    <div className="rail-divider"/>
    <div className="rail-stat"><span>Tool calls</span><b>{state.tool_actions||0}</b></div>
    <div className="rail-stat"><span>Model calls</span><b>{state.model_calls||0}</b></div>
    <div className="rail-stat"><span>Output tokens</span><b>{m.tokens||0}</b></div>
    <div className="rail-stat"><span>{m.decode_tps==null?'Last decode rate':'Decode rate'}</span><b>{(estimated?'~':'')+Number(rate).toFixed(1)+' t/s'}</b></div>
    <div className="rail-wave"><Spark values={(state.speed_history||[]).map(x=>x.decode)} height={30}/></div>
    <div className="rail-divider"/>
    <div className="eyebrow">MAJOR UPDATES · {state.major_count||0}</div>
    <div className="milestone-stack">{items.length?items.map(row=><details className="milestone-row" key={row.id}>
      <summary><i className={row.label.includes('failed')||row.label.includes('stopped')?'bad':'ok'}/>
        <span><strong>{row.label}</strong>{row.target&&<small>{row.target}</small>}
          <time>{new Date(row.time*1000).toLocaleString()}</time></span></summary>
      {row.task&&<p>{row.task}</p>}<p>{row.detail}</p>
    </details>):<p className="visual-hint">Major changes and checks appear here.</p>}</div>
    {items.length<(state.major_count||0)&&<button className="subtle" disabled={loading} onClick={older}>
      {loading?'Loading':'Load older updates'}</button>}
    {error&&<p className="visual-hint">{error}</p>}
  </aside>;
}

export function SaveSnapshot({api,close}) {
  const [info,setInfo]=useState(null),[selected,setSelected]=useState([]),[error,setError]=useState(''),
    [saved,setSaved]=useState(null),[busy,setBusy]=useState(false);
  useEffect(()=>{
    let active=true;
    api('/api/changes').then(data=>{if(active){setInfo(data);setSelected(data.files.map(f=>f.path));}})
      .catch(e=>{if(active)setError(e.message);});
    return()=>{active=false;};
  },[]);
  useEffect(()=>{const key=e=>{if(e.key==='Escape'&&!busy)close();};window.addEventListener('keydown',key);
    return()=>window.removeEventListener('keydown',key);},[close,busy]);
  async function save(){
    setBusy(true);setError('');
    try{setSaved(await api('/api/snapshot',{task:info.task,files:selected}));}
    catch(e){setError(e.message);}finally{setBusy(false);}
  }
  function toggle(path){setSelected(old=>old.includes(path)?old.filter(x=>x!==path):[...old,path]);}
  return <div className="modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!busy)close();}}>
    <section className="picker" role="dialog" aria-modal="true" aria-labelledby="snapshot-title">
      <div className="picker-head"><div><div className="eyebrow">LOCAL SNAPSHOT</div><h2 id="snapshot-title">Save Jarvis changes</h2></div>
        <button className="subtle" onClick={close} disabled={busy}>Close</button></div>
      {saved?<div className="snapshot-result"><strong>Snapshot saved</strong><p>{saved.count} recorded paths</p><code>{saved.path}</code></div>:
       <><p className="muted">Select files from the latest recorded task. The snapshot copies their current contents to local storage.</p>
        <div className="picker-list snapshot-list">{info?.files.map(f=><label key={f.path}>
          <input type="checkbox" checked={selected.includes(f.path)} onChange={()=>toggle(f.path)}/>
          <span>{f.path}<small>{f.status}</small></span></label>)}
          {info&&!info.files.length&&<p className="muted">No recorded changes found.</p>}</div></>}
      {error&&<p className="picker-error" role="alert">{error}</p>}
      <div className="picker-foot"><span className="muted">Local ZIP archive</span>
        {saved?<button className="send" onClick={close}>Done</button>:
          <button className="send" disabled={busy||!selected.length} onClick={save}>{busy?'Saving':'Save snapshot'}</button>}</div>
    </section>
  </div>;
}

export function Capabilities({api,busy}) {
  const [report,setReport]=useState(null),[remote,setRemote]=useState(null),
    [error,setError]=useState(''),[loading,setLoading]=useState(false);
  useEffect(()=>{
    let active=true;
    api('/api/capabilities').then(r=>{if(active)setReport(r);})
      .catch(e=>{if(active)setError(e.message);});
    return()=>{active=false;};
  },[]);
  async function discover(){
    setLoading(true);setError('');
    try{const r=await api('/api/capabilities/mcp',{});setRemote(r.servers);}
    catch(e){setError(e.message);}finally{setLoading(false);}
  }
  return <section className="capabilities">
    <div className="section-heading"><div><div className="eyebrow">SYSTEM INVENTORY</div><h1>Capabilities</h1></div></div>
    {error&&<p role="alert" className="picker-error">{error}</p>}
    {!report?<p>Loading inventory.</p>:<>
      <div className="cap-grid"><article className="visual-card"><h2>Enabled tools</h2>
        <div className="cap-list">{report.tools.map(t=><div key={t.name}><code>{t.name}</code><p>{t.description}</p></div>)}</div>
      </article><article className="visual-card"><h2>Built-in workflows</h2>
        <ul>{report.workflows.map(w=><li key={w}>{w}</li>)}</ul>
        <h2>External skills</h2><p>None automatically loaded.</p>
        <h2>MCP servers</h2>
        {report.mcp_servers.length?<><p>{report.mcp_servers.join(', ')}</p>
          <button className="subtle" disabled={busy||loading} onClick={discover}>{loading?'Connecting':'List MCP tools'}</button></>:
          <p>No servers configured.</p>}
        {remote&&Object.entries(remote).map(([server,data])=><div key={server} className="cap-list">
          <h3>{server}</h3>{data.error?<p>{data.error}</p>:<>
            {data.tools.map(t=><div key={t.name}><code>{t.name}</code><p>{t.description}</p></div>)}
            {data.truncated&&<p>Tool list truncated.</p>}</>}</div>)}
      </article></div>
      <div className="resource-detail">{report.notes.join(' ')}</div>
    </>}
  </section>
}
