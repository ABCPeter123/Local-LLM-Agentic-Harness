import React, {useCallback, useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import QRCode from 'qrcode';
import {usePhoneConversation} from './phone_mic.jsx';
import './style.css';
import './orb_workspace.css';
import {OrbWorkspace,Chart} from './orb_workspace.jsx';
import {ConversationPicker} from './conversation_picker.jsx';
import {LiveDashboard} from './live_dashboard.jsx';
import {DeveloperPanel} from './developer_panel.jsx';
import {WorkspacePicker,FileMap,GitGraph,MissionRail,SaveSnapshot,Capabilities} from './views.jsx';

const token = document.querySelector('meta[name="jarvis-token"]').content;
async function api(path, data, signal) {
  const options={headers:{'X-Jarvis-Token':token},signal};
  if(data!==undefined){options.method='POST';options.headers['Content-Type']='application/json';options.body=JSON.stringify(data);}
  const response=await fetch(path,options), result=await response.json();
  if(!response.ok){const error=new Error(result.error || 'Request failed');error.status=response.status;throw error;}
  return result;
}
const paths={
  command:'M4 6h16v12H4z M7 10l3 2-3 2 M12 15h4',
  monitor:'M3 13h4l3-8 4 14 3-8h4',
  mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0z M5 11v1a7 7 0 0 0 14 0v-1 M12 19v3 M8 22h8',
  send:'M12 19V5 M5 12l7-7 7 7',
  chip:'M6 6h12v12H6z M9 2v4 M15 2v4 M9 18v4 M15 18v4 M2 9h4 M2 15h4 M18 9h4 M18 15h4',
  file:'M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h6',
  folder:'M3 6h7l2 3h9v11H3z',
  git:'M7 4v12a3 3 0 1 0 3 3 M7 7a3 3 0 1 0 0-6 M7 10c0 5 10 5 10-2 M17 5a3 3 0 1 0 0 6 3 3 0 0 0 0-6',
  pulse:'M2 12h5l3-7 4 14 3-7h5',
  arrow:'M9 18l6-6-6-6',
  volume:'M3 9h4l5-4v14l-5-4H3z M16 9c2 2 2 4 0 6 M19 6c4 4 4 8 0 12',
  check:'M5 12l5 5L20 7',
  search:'M10 4a6 6 0 1 0 0 12 6 6 0 0 0 0-12 M15 15l5 5',
};
function Icon({name,size=18}){return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name] || paths.pulse}/></svg>}
const fmt=(v,d=1)=>typeof v==='number'&&Number.isFinite(v)?v.toFixed(d):'--';
const bytes=v=>typeof v==='number'?(v/1024**3).toFixed(1)+' GB':'--';
const metric=(v,unit,d=0)=>typeof v==='number'?fmt(v,d)+unit:'--';
function Spark({values=[],color='cyan',height=42}){
  const clean=values.filter(v=>typeof v==='number'&&Number.isFinite(v));
  if(clean.length<2)return <svg className="spark-empty" height={height} width="100%"/>;
  const max=Math.max(...clean,1),min=Math.min(...clean,0);
  const points=clean.map((v,i)=>[i*240/(clean.length-1),height-3-(v-min)/(max-min||1)*(height-7)]);
  const line=points.map(([x,y],i)=>(i?'L':'M')+x.toFixed(1)+' '+y.toFixed(1)).join(' ');
  return <svg className={'spark '+color} viewBox={'0 0 240 '+height} preserveAspectRatio="none" height={height} aria-label="Recent samples">
    <path d={line+' L240 '+height+' L0 '+height+' Z'} fill="currentColor" opacity=".1"/>
    <path d={line} fill="none" stroke="currentColor" strokeWidth="1.8" vectorEffect="non-scaling-stroke"/>
  </svg>
}
function inline(text){
  const clean=text.replace(/\\([*_.])/g,'$1');
  return clean.split(/(\*\*[^*]+\*\*|`[^`]+ `|`[^`]+`)/g).map((part,i)=>
    part.startsWith('**')&&part.endsWith('**')?<strong key={i}>{part.slice(2,-2)}</strong>:
    part.startsWith('`')&&part.endsWith('`')?<code key={i}>{part.slice(1,-1)}</code>:part);
}
function RichText({text=''}){
  const blocks=String(text).split(/(```[\s\S]*?```)/g);
  return <div className="rich">{blocks.map((b,i)=>{
    if(b.startsWith('```'))return <pre key={i}><code>{b.replace(/^```[^\n]*\n?/,'').replace(/```$/,'')}</code></pre>;
    return <div key={i}>{b.split('\n').map((line,j)=>{
      const l=line.trim();if(!l)return null;
      if(/^#{1,5}\s/.test(l))return <h3 key={j}>{inline(l.replace(/^#{1,5}\s+/,''))}</h3>;
      const bullet=l.match(/^(?:[-*•]|\d+[.\\])\s+(.+)/);
      return bullet?<p className="rich-bullet" key={j}>{inline(bullet[1])}</p>:<p key={j}>{inline(l)}</p>;
    })}</div>
  })}</div>
}
function DocumentDisplay({url,children}){
  return <div className="document-display">
    <a href={url} target="_blank" rel="noopener noreferrer" className="document-open">Open in new tab ↗</a>
    {children}
  </div>;
}
function previewTask(text){
  return !/^\s*(?:how|why|what|which)\b/i.test(text)&&/\b(?:dashboards?|(?:browser|web)\s+app(?:lication)?)\b/i.test(text)&&
    /\b(?:build|create|make|generate|show|display|open|render|refresh|run|design|update)\b/i.test(text);
}
function reservePreviewTab(){
  const tab=window.open('about:blank','_blank');
  if(tab){
    tab.document.title='Preparing preview';
    const message=tab.document.createElement('h1');
    message.textContent='Preparing your preview';
    message.style.cssText='font:500 24px system-ui;margin:2rem';
    tab.document.body.append(message);
  }
  return tab;
}
function LivePreview({url,live}){
  const [revision,setRevision]=useState(0);
  useEffect(()=>{if(!live)return;const timer=setInterval(()=>setRevision(n=>n+1),4000);return()=>clearInterval(timer);},[live]);
  const frame=<iframe key={revision} title="Generated project preview" src={url} sandbox="allow-scripts allow-forms"/>;
  return live?frame:<DocumentDisplay url={url}>{frame}</DocumentDisplay>;
}
function SourcePane({view}){
  const ref=useRef(null);
  useEffect(()=>{ref.current?.querySelector('.changed')?.scrollIntoView({block:'nearest'});},[view.revision]);
  return <section className="source-live" aria-label="Live source">
    <div className="source-head"><span className="live-mark"/> <b>Source view</b><code>{view.path}</code></div>
    <div className="source-lines" ref={ref}>{view.lines.map((line,i)=>
      <div className={line.changed?'changed':''} key={i}><span>{view.start+i}</span><code>{line.text||' '}</code></div>)}</div>
  </section>
}
function DesktopFrame({revision}){
  const [url,setUrl]=useState('');
  useEffect(()=>{let active=true,objectUrl;
    fetch('/api/desktop-frame',{headers:{'X-Jarvis-Token':token}}).then(r=>r.ok?r.blob():null).then(blob=>{
      if(active&&blob){objectUrl=URL.createObjectURL(blob);setUrl(objectUrl);}
    }).catch(()=>{});
    return()=>{active=false;if(objectUrl)URL.revokeObjectURL(objectUrl);};
  },[revision]);
  return url?<section className="source-live"><div className="source-head"><span className="live-mark"/> Desktop view</div>
    <img className="desktop-frame" src={url} alt="Latest desktop inspection"/></section>:null;
}
function Approval({request,act}){
  if(!request)return null;
  return <div className="modal-backdrop"><section className="picker approval" role="dialog" aria-modal="true" aria-label="Approve external action">
    <div className="eyebrow">EXTERNAL ACTION</div><h2>Approve {request.tool}</h2>
    <p>Server: {request.server}</p><pre>{JSON.stringify(request.arguments,null,2)}</pre>
    <div className="picker-foot"><button className="subtle" onClick={()=>act('/api/approval',{id:request.id,allowed:false})}>Deny</button>
    <button className="send" onClick={()=>act('/api/approval',{id:request.id,allowed:true})}>Approve</button></div>
  </section></div>
}
function FreefallControl({state,act}){
  const auto=!!state.freefall_autonomous;
  return <div className="panel-stack">
    <p>Choose how Freefall handles action approvals in this session.</p>
    <section><strong>Supervised</strong><p>JARVIS asks before actions that require approval.</p>
      <button className="subtle" disabled={!auto} onClick={()=>act('/api/freefall/control-mode',{mode:'supervised'})}>
        Use supervised control</button></section>
    <section><strong>Full autonomy</strong><p>Freefall can approve screen actions and connected tools, including sending messages, without asking each time. System restrictions and blocked actions still apply.</p>
      <button className="send" disabled={auto||!state.freefall_control_available} onClick={()=>act('/api/freefall/control-mode',{mode:'autonomous'})}>
        {auto?'Autonomy enabled':'Enable full autonomy'}</button></section>
    <small>Use Stop current task to halt work. Turning Freefall off resets this choice.</small>
  </div>;
}
const Trace=React.memo(function Trace({task,stage}){
  if(task.done)return null;
  return <div className="trace-stage"><span className="live-mark"/> {stage||'Preparing context'}</div>;
});

function VoicePanel({state,act}){
  const voice=state.voice||'off';
  const labels={listening:'Wake listening',waiting:'Ready for command',hearing:'Listening to command',working:'Processing request',starting:'Starting audio',off:'Microphone off',error:'Audio unavailable'};
  return <div className="hero-panel voice-panel">
    <div className="panel-kicker"><Icon name="mic" size={15}/> AUDIO INPUT</div>
    <div className="panel-title">{labels[voice]||voice}</div>
    <p>{state.audio_health==='reconnecting'?'Microphone reconnecting.':voice==='listening'?'Say “'+(state.wake||'Hey Jarvis')+'” to start.':voice==='waiting'?'Listening. Speak when ready.':voice==='hearing'?'Capturing your speech.':'Local voice control'}</p>
    <svg className="audio-bars" viewBox="0 0 240 28" role="img" aria-label="Microphone signal">{Array.from({length:30},(_,i)=>{const h=8+Math.sin(i*1.7)**2*16;return <rect key={i} x={i*8} y={(28-h)/2} width="4" height={h} rx="2" className={i/30<(state.level||0)?'lit':''}/>;})}</svg>
    <div className="panel-actions"><button className="subtle" onClick={()=>act('/api/voice',{enabled:voice==='off'||voice==='error'})}>{voice==='off'||voice==='error'?'Enable wake':'Mute mic'}</button>
    {state.neural&&<><button className="subtle" disabled={state.busy} onClick={()=>act('/api/talk',{enabled:true})}>Talk once</button>
    <button className="subtle" disabled={state.busy} onClick={()=>act('/api/record',{})}>Record manually</button></>}</div>
  </div>
}
function VoiceControls({state,act}){
  const [sampleError,setSampleError]=useState('');
  async function sample(){
    setSampleError('');
    try{const data=await api('/api/voice-sample',{voice:state.voice_style});
      await new Audio('data:audio/wav;base64,'+data.audio).play();}
    catch(e){setSampleError(e.message);}
  }
  return <div className="voice-controls">
    {state.native_audio&&<>
      <label>Voice <select value={state.voice_style||'af_heart'} onChange={e=>act('/api/voice-style',{voice:e.target.value})}>
        {Object.entries(state.voice_styles||{}).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
      <button className="subtle" onClick={sample} title="Preview selected voice"><Icon name="volume" size={15}/> Preview</button>
      <label className="speech-toggle"><input type="checkbox" checked={!!state.ack_enabled} onChange={e=>act('/api/ack',{enabled:e.target.checked})}/> Acknowledge</label>
    </>}
    <label className="speech-toggle"><input type="checkbox" checked={!!state.barge_enabled} onChange={e=>act('/api/barge',{enabled:e.target.checked})}/> Interrupt with headphones</label>
    <label className="speech-toggle"><input type="checkbox" checked={!!state.speak_replies} onChange={e=>act('/api/speech',{enabled:e.target.checked})}/><Icon name="volume" size={15}/> Voice replies</label>
    {sampleError&&<span role="alert">{sampleError}</span>}
  </div>
}
function Identity({user=false}){
  return <span className={'identity '+(user?'human':'ai')} aria-hidden="true">{user?'Y':
    <svg viewBox="0 0 32 32"><path d="M16 3 28 10v12l-12 7L4 22V10z M16 8l8 5v6l-8 5-8-5v-6z M16 12l4 4-4 4-4-4z" fill="none" stroke="currentColor" strokeWidth="1.4"/></svg>}</span>
}
function ChatBar({state,view,act}){
  return <ConversationPicker state={state} view={view} act={act} api={api}/>;
}
function ResourceCard({title,icon,value,unit,detail,values,color='cyan'}){
  return <article className="resource-card">
    <div className="card-top"><span className="panel-kicker"><Icon name={icon} size={16}/> {title}</span><span className="live-mark"/></div>
    <div className="resource-value">{value}<small>{unit}</small></div>
    <div className="resource-detail">{detail}</div><Spark values={values} color={color}/>
  </article>
}
function Monitor({state,monitor,refresh}){
  const [tab,setTab]=useState('Overview'),[gpuIndex,setGpuIndex]=useState(0),[filter,setFilter]=useState(''),[expanded,setExpanded]=useState(new Set()),
    [selected,setSelected]=useState(null),[detail,setDetail]=useState(null),[error,setError]=useState('');
  const current=monitor.current||{},history=monitor.history||[],gpu=(current.gpus||[])[gpuIndex]||(current.gpus||[])[0],tree=monitor.tree?.entries||[],git=monitor.git||{};
  const values=fn=>history.map(fn);
  const gpuSample=x=>x.gpus?.find(g=>g.index===gpu?.index);
  async function inspectFile(path){setSelected(path);setDetail(null);setError('');try{setDetail(await api('/api/file?path='+encodeURIComponent(path)));}catch(e){setError(e.message);}}
  async function inspectCommit(hash){setSelected(hash);setDetail(null);setError('');try{setDetail(await api('/api/git-detail?hash='+encodeURIComponent(hash)));}catch(e){setError(e.message);}}
  function toggle(path){setExpanded(old=>{const next=new Set(old);next.has(path)?next.delete(path):next.add(path);return next;});}
  function switchTab(t){setTab(t);setSelected(null);setDetail(null);setError('');}
  const visible=tree.filter(e=>filter?e.path.toLowerCase().includes(filter.toLowerCase()):
    !e.path.includes('/')||e.path.split('/').slice(0,-1).every((_,i)=>expanded.has(e.path.split('/').slice(0,i+1).join('/'))));
  const m=state.metrics||{},profile=state.profile||{};
  return <section className="monitor">
    <div className="section-heading"><div><div className="eyebrow">SYSTEM / 02</div><h1>Resource monitor</h1></div>
      <button className="subtle" onClick={refresh}><Icon name="pulse" size={16}/> Refresh</button>
    </div>
    <div className="monitor-tabs">{['Overview','Files','Git history'].map((t,i)=><button key={t} className={tab===t?'selected':''} onClick={()=>switchTab(t)}><Icon name={['monitor','folder','git'][i]} size={17}/>{t}</button>)}</div>
    {tab==='Overview'&&<>
      {(current.gpus||[]).length>1&&<label className="gpu-select">GPU <select value={gpuIndex} onChange={e=>setGpuIndex(Number(e.target.value))}>
        {current.gpus.map((g,i)=><option value={i} key={g.index}>{g.name}</option>)}</select></label>}
      <div className="resource-grid">
        <ResourceCard title="GPU utilization" icon="chip" value={fmt(gpu?.utilization,0)} unit="%" detail={gpu?.name||'GPU telemetry unavailable'} values={values(x=>gpuSample(x)?.utilization)}/>
        <ResourceCard title="GPU temperature" icon="pulse" value={fmt(gpu?.temperature,0)} unit="°C" detail={metric(gpu?.power,' W',1)+' · '+metric(gpu?.clock,' MHz')+' · VRAM '+metric(gpu?.memory_clock,' MHz')} values={values(x=>gpuSample(x)?.temperature)} color="amber"/>
        <ResourceCard title="Video memory" icon="chip" value={fmt(gpu?.memory_used!=null&&gpu?.memory_total?100*gpu.memory_used/gpu.memory_total:null,0)} unit="%" detail={gpu?metric(gpu.memory_used,' / '+fmt(gpu.memory_total,0)+' MiB'):'No NVIDIA sample'} values={values(x=>gpuSample(x)?.memory_total?100*gpuSample(x).memory_used/gpuSample(x).memory_total:null)} color="violet"/>
        <ResourceCard title="CPU utilization" icon="monitor" value={fmt(current.cpu,0)} unit="%" detail="System-wide CPU" values={values(x=>x.cpu)}/>
        <ResourceCard title="System memory" icon="monitor" value={fmt(current.ram,0)} unit="%" detail={bytes(current.ram_used)+' / '+bytes(current.ram_total)} values={values(x=>x.ram)} color="violet"/>
        <ResourceCard title="Workspace disk" icon="folder" value={fmt(current.disk,0)} unit="%" detail={bytes(current.disk_used)+' / '+bytes(current.disk_total)} values={values(x=>x.disk)} color="amber"/>
      </div>
      <div className="profile-card"><div className="panel-kicker"><Icon name="chip"/> INFERENCE PROFILE</div>
        <h2>{profile.model?profile.model.split(/[\\/]/).pop():'Waiting for model'}</h2>
        <div className="profile-metrics"><span>Decode <b>{fmt(m.decode_tps)} t/s{m.decode_estimated?' est.':''}</b></span><span>Prefill <b>{metric(m.prefill_tps,' t/s',1)}</b></span>
          <span>Request <b>{metric(m.request_tps,' t/s',1)}</b></span><span>Session output <b>{state.session_tokens||0}</b></span>
          <span>GPU layers requested <b>{profile.gpu_layers_requested??'--'}</b></span><span>MTP depth <b>{profile.mtp_depth??'--'}</b></span>
          {profile.prompt_lookup&&<span>Prompt lookup <b>On</b></span>}
          <span>Context <b>{profile.settings?.['--ctx-size']||'--'} tokens</b></span></div>
        {profile.acceleration&&<div className="profile-metrics">
          <span>Profile <b>{profile.acceleration.mode}</b></span>
          <span>CPU threads <b>{profile.settings?.['--threads']} / {profile.settings?.['--threads-batch']} batch</b></span>
          <span>RAM cache <b>{profile.settings?.['--cache-ram']} MiB</b></span>
          <span>Native disk cache <b>{profile.disk_cache?.enabled&&profile.disk_cache.kind!=='slot'?profile.disk_cache.limit_mib+' MiB':'Unavailable'}</b></span>
          {profile.disk_cache?.kind==='slot'&&<span>Slot snapshots <b>{profile.disk_cache.state||'ready'}</b></span>}
        </div>}
        {profile.disk_cache&&<div className="resource-detail">{profile.disk_cache.reason} · {profile.cache_dir}</div>}
        <Spark values={(monitor.speed_history||[]).map(x=>x.decode)} color="cyan" height={65}/>
        <div className="resource-detail">Recent decode speed. Estimates are marked in the live readout.</div>
        <details><summary>Launch settings</summary><pre>{JSON.stringify(profile.settings||{},null,2)}</pre></details>
      </div>
    </>}
    {tab==='Files'&&<div className="visual-inspector">
      <FileMap entries={tree} inspect={inspectFile}/>
      <div className="inspector file-inspector">
        <div className="inspector-list"><div className="list-title">Workspace files</div>
          <label className="filter"><Icon name="search" size={16}/><input value={filter} onChange={e=>setFilter(e.target.value)} placeholder="Filter paths"/></label>
          {visible.map(e=><button key={e.path} className={'file-row '+(selected===e.path?'selected':'')+' level-'+Math.min(e.level,5)}
            onClick={()=>e.directory?toggle(e.path):inspectFile(e.path)}>
            {e.directory?<span className={'chev '+(expanded.has(e.path)?'expanded':'')}><Icon name="arrow" size={12}/></span>:<span className="chev"/>}
            <Icon name={e.directory?'folder':'file'} size={16}/><span>{filter?e.path:e.name}</span>
          </button>)}
          {!tree.length&&<p className="muted">Loading workspace index.</p>}
          {monitor.tree?.truncated&&<p className="muted">Index limit reached. Filter to search indexed paths.</p>}
        </div>
        <div className="inspector-detail">{selected&&detail?<><div className="list-title">{detail.path}</div><pre>{detail.text}</pre>{detail.truncated&&<p className="muted">First 32 KB shown.</p>}</>:<p className="muted">{error||'Select a text file to inspect its current contents.'}</p>}</div>
      </div>
    </div>}
    {tab==='Git history'&&<div className="git-inspector">
      <GitGraph git={git} selected={selected} inspect={inspectCommit}/>
      <div className="inspector-detail">{detail?<pre>{detail.text}</pre>:<p className="muted">{error||'Select a commit to inspect its changed files.'}</p>}</div>
    </div>}
  </section>
}
const labels={
  list_files:'Listed files',search:'Searched source',locate:'Located relevant source',read_file:'Read source',
  edit_file:'Edited file',write_file:'Created file',verify:'Checked changes',run_command:'Ran command',
  desktop_inspect:'Inspected desktop',desktop_action:'Controlled desktop',mcp_call:'Called account tool',mcp_list:'Listed account tools',
  run_powershell:'Ran PowerShell',runtime_inventory:'Detected runtimes',inspect_api:'Inspected API',system_info:'Inspected system',
  web_search:'Searched web',web_fetch:'Read web page',set_plan:'Updated plan',inspect_source:'Inspected source',send_email:'Sent email'
};
function reduceEvents(previous,events){
  let notices=[...previous.notices];
  for(const e of events){
    const d=e.data||{};
    if(['workspace','chat','user'].includes(e.kind))notices=[];
    else if(e.kind==='notice'&&d.text&&!notices.includes(d.text))notices.push(d.text);
  }
  return {notices:notices.slice(-1)};
}

const mergeById=(a,b)=>[...new Map([...a,...b].map(x=>[x.id,x])).values()].sort((x,y)=>x.id-y.id);
const taskFromTurn=t=>({id:t.id,text:t.request,answer:t.answer,status:t.status,done:t.status!=='running',steps:[],visuals:t.visuals||[]});

function ChatWindow({state,view,act,moreChats,olderTurns,notices}){
  const stream=useRef(null),follow=useRef(true);
  const tasks=view.id===state.chat_id?view.rows.map(taskFromTurn):[];
  useEffect(()=>{
    if(follow.current&&stream.current)stream.current.scrollTop=stream.current.scrollHeight;
  },[state.chat_revision,state.stage,state.transcript,view.rows]);
  return <div className="chat-window">
    <ChatBar state={state} view={view} act={act} moreChats={moreChats}/>
    {view.before&&<button className="subtle older-turns" onClick={olderTurns}>Load older messages</button>}
    <div className="stream" ref={stream} onScroll={e=>{
      const el=e.currentTarget;follow.current=el.scrollHeight-el.scrollTop-el.clientHeight<45;
    }}>
      {!tasks.length&&<p className="muted">Your current chat will appear here.</p>}
      {tasks.map(t=><div className="task" key={t.id}>
        <div className="message user-message"><Identity user/><div className="message-content">
          <div className="message-meta"><b>You</b></div><p>{t.text}</p></div></div>
        <div className="message assistant-message"><Identity/><div className="message-content">
          <div className="message-meta"><b>Jarvis</b><span>{t.done?(t.status||'complete').replace(/_/g,' '):'Live'}</span></div>
          <Trace task={t} stage={state.stage}/>
          {t.answer&&<div className="answer"><RichText text={t.answer}/></div>}
          {(t.visuals.length?t.visuals:(state.visuals||[]).filter(v=>v.chat_id===view.id&&v.turn_id===t.id)).map(v=>
            v.url?<a key={v.id} className="chat-document-link" href={v.url} target="_blank" rel="noopener noreferrer">Open {v.title}</a>:
              <details key={v.id}><summary>{v.title}</summary><Chart item={v}/></details>)}
        </div></div>
      </div>)}
      {notices.map((n,i)=><div className="notice" key={i}>{n}</div>)}
    </div>
    {!state.mobile_access&&['hearing','waiting'].includes(state.voice)&&<div className="live-transcript"><span className="live-mark"/>
      <div><small>Live transcription</small><p>{state.transcript||({warming:'Preparing live text',finalizing:'Finishing transcription',
        reconnecting:'Reconnecting microphone',unavailable:'Live text unavailable'}[state.transcript_status]||'Listening')}</p></div>
      {state.neural&&state.voice==='hearing'&&<button className="subtle" onClick={()=>act('/api/finish-listening',{})}>Finish now</button>}
    </div>}
    {state.recovery&&!state.busy&&<div className="recovery-banner"><div><strong>Saved task</strong><p>{state.recovery.task}</p></div>
      <button className="subtle" disabled={!state.recovery.can_resume} onClick={()=>act('/api/resume',{})}>Resume</button>
      <button className="subtle" onClick={()=>act('/api/discard',{})}>Discard</button></div>}
    {state.busy&&<div className="stop-row"><span>{state.mobile_access?'Working':state.stage||'Working'}</span>
      <button className="subtle" disabled={state.stopping} onClick={()=>act('/api/stop',{})}>{state.stopping?'Stopping':'Stop'}</button></div>}
    {state.pending_prompt&&<div className="notice">Next prompt: {state.pending_prompt}</div>}
  </div>;
}

function MonitorWindow({state,report}){
  const [monitor,setMonitor]=useState({});
  const refresh=useCallback(async()=>{try{setMonitor(await api('/api/monitor?refresh=1'));}catch(e){report(e.message);}},[report]);
  useEffect(()=>{
    let active=true,timer;
    async function poll(){
      try{const data=await api('/api/monitor');if(active)setMonitor(data);}catch(e){if(active)report(e.message);}
      if(active)timer=setTimeout(poll,3000);
    }
    poll();return()=>{active=false;clearTimeout(timer);};
  },[state.workspace,report]);
  return <Monitor state={state} monitor={monitor} refresh={refresh}/>;
}

function VisualWindow({item}){
  if(item.kind!=='document')return <Chart item={item}/>;
  if(['.html','.htm'].includes(item.extension))return <LivePreview url={item.url}/>;
  return <DocumentDisplay url={item.url}>{item.extension==='.pdf'?
    <iframe title={item.title} src={item.url}/>:<img className="visual-image" src={item.url} alt={item.title}/>}</DocumentDisplay>;
}
function MobilePairing(){
  const [info,setInfo]=useState(null),[image,setImage]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const active=useRef(true),working=useRef(false);
  const change=useCallback(async path=>{
    working.current=true;setBusy(true);setError('');
    try{
      let data=await api(path,{});
      if(path==='/api/mobile/tls-setup')data=await api('/api/mobile/enrollment',{});
      if(active.current)setInfo(data);
    }
    catch(e){if(active.current)setError(e.message);}
    finally{working.current=false;if(active.current)setBusy(false);}
  },[]);
  useEffect(()=>{
    active.current=true;
    api('/api/mobile/pairing').then(data=>{if(active.current)setInfo(data);})
      .catch(e=>{if(active.current)setError(e.message);});
    const timer=setInterval(()=>{if(!working.current)api('/api/mobile/pairing').then(data=>{
      if(active.current&&!working.current)setInfo(data);
    }).catch(e=>{if(active.current)setError(e.message);});},2000);
    return()=>{active.current=false;clearInterval(timer);};
  },[]);
  const qrUrl=info?.enrollment_url||info?.url;
  useEffect(()=>{
    let alive=true;setImage('');
    if(qrUrl)QRCode.toDataURL(qrUrl,{width:320,margin:4,errorCorrectionLevel:'M'}).then(src=>{
      if(alive)setImage(src);
    }).catch(e=>{if(alive)setError(e.message);});
    return()=>{alive=false;};
  },[qrUrl]);
  async function downloadCertificate(){
    try{
      const res=await fetch('/api/mobile/certificate',{headers:{'X-Jarvis-Token':token}});
      if(!res.ok)throw new Error('Certificate download failed');
      const url=URL.createObjectURL(await res.blob()),a=document.createElement('a');
      a.href=url;a.download='JARVIS-Mobile-CA.cer';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(e){setError(e.message);}
  }
  return <div className="panel-stack mobile-pairing">
    <p>{info?.enrollment_url?'Scan to download the certificate on your phone.':'Scan with your phone camera while both devices are on the same trusted Wi-Fi.'}</p>
    {image&&qrUrl&&<img className="pairing-qr" src={image} alt={info?.enrollment_url?'QR code to download the JARVIS certificate':'QR code to pair a phone with JARVIS'}/>}
    {info?.enrollment_url&&<p>Install the downloaded profile or certificate in phone settings. Verify its fingerprint below before trusting it. iPhone also requires full trust in Certificate Trust Settings.</p>}
    {info?.enabled&&!info.url&&!info.enrollment_url&&<p role="status">Phone paired. Create a new code to pair another device.</p>}
    {!info&&busy&&<p role="status">Starting mobile access...</p>}
    {error&&<p role="alert">{error}</p>}
    <div className="panel-actions">
      {info?.enabled?<><button className="subtle" disabled={busy} onClick={()=>change('/api/mobile/new-code')}>New code</button>
        <button className="subtle" disabled={busy} onClick={()=>change('/api/mobile/stop')}>Stop mobile access</button></>:
        <button className="subtle" disabled={busy} onClick={()=>change('/api/mobile/pairing')}>Enable mobile access</button>}
    </div>
    <section className="phone-tls-setup">
      <strong>Phone microphone</strong>
      {!info?.certificate_sha256?<>
        <p>Create a local certificate and show a temporary Wi-Fi download QR for phone installation.</p>
        <button className="subtle" disabled={busy} onClick={()=>change('/api/mobile/tls-setup')}>Set up HTTPS and show QR</button>
      </>:<>
        <p>Scan a certificate QR or transfer the certificate securely. Verify this fingerprint before trusting it.</p>
        <code>SHA-256 {info.certificate_sha256}</code>
        <div className="panel-actions">
          <button className="subtle" disabled={busy} onClick={()=>change(info.enrollment_url?'/api/mobile/enrollment/stop':'/api/mobile/enrollment')}>
            {info.enrollment_url?'Close certificate QR':'Show certificate QR'}</button>
          <button className="subtle" onClick={downloadCertificate}>Download certificate</button>
          <button className="subtle" disabled={busy} onClick={()=>change(info.https?'/api/mobile/http':'/api/mobile/https')}>
            {info.https?'Use HTTP':'Certificate installed · Use HTTPS'}</button>
        </div>
        <small>The certificate QR uses unencrypted Wi-Fi. Check the certificate fingerprint in phone settings against this value. If you cannot verify it, use a secure transfer instead.</small>
        <small>Switching connections disconnects paired phones. Scan the new pairing QR afterward.</small>
      </>}
    </section>
    <small>{info?.https?'HTTPS is enabled.':'HTTP is unencrypted.'} Paired devices can control JARVIS. Stopping mobile access disconnects all phones.</small>
  </div>;
}

function App(){
  const [picker,setPicker]=useState(false),[snapshot,setSnapshot]=useState(false);
  const [state,setState]=useState({engine:'loading'}),[log,setLog]=useState({notices:[]}),
    [error,setError]=useState(''),[connected,setConnected]=useState(false);
  const [connectionLost,setConnectionLost]=useState(false);
  useEffect(()=>{
    document.documentElement.dataset.jarvisMode=state.freefall?'freefall':'normal';
    return()=>{delete document.documentElement.dataset.jarvisMode;};
  },[state.freefall]);
  const [browserSpeaking,setBrowserSpeaking]=useState(false);
  const [mobileSpeak,setMobileSpeak]=useState(false),mobileSpeakRef=useRef(false);
  const [view,setView]=useState({id:null,rows:[],items:[],before:null,next:null});
  const cursor=useRef(0),audio=useRef(null),audioAbort=useRef(null),voiceReplies=useRef(false),errorTimer=useRef(null);
  const previewTabs=useRef(new Map());
  const report=useCallback(msg=>{setError(msg);clearTimeout(errorTimer.current);errorTimer.current=setTimeout(()=>setError(''),6000);},[]);
  useEffect(()=>{
    if(!state.chat_id)return;
    let alive=true;const id=state.chat_id;
    Promise.all([api('/api/chats'),api('/api/chat?id='+encodeURIComponent(id))]).then(([list,chat])=>{
      if(!alive)return;
      setView(old=>{
        const same=old.id===id&&old.workspace===state.workspace;
        const rows=mergeById(same?old.rows:[],chat.items);
        const loadedOlder=same&&old.rows.length&&chat.items.length&&old.rows[0].id<chat.items[0].id;
        const items=same?[...new Map([...old.items,...list.items].map(c=>[c.id,c])).values()]
          .sort((a,b)=>b.updated-a.updated||b.id.localeCompare(a.id)):list.items;
        return {id,workspace:state.workspace,rows,items,before:loadedOlder?old.before:chat.before,
          current:list.current,next:same&&old.items.length>list.items.length?old.next:list.next};
      });
    }).catch(e=>{if(alive)report(e.message);});
    return()=>{alive=false;};
  },[state.chat_id,state.chat_revision,state.workspace,report]);
  const olderTurns=useCallback(async()=>{
    if(!view.before)return;
    try{
      const id=view.id,data=await api('/api/chat?id='+encodeURIComponent(id)+'&before='+view.before);
      setView(old=>old.id===id?{...old,rows:mergeById(data.items,old.rows),before:data.before}:old);
    }catch(e){report(e.message);}
  },[view.id,view.before,report]);
  const moreChats=useCallback(async()=>{
    if(!view.next)return;
    try{
      const data=await api('/api/chats?before='+encodeURIComponent(view.next));
      setView(old=>({...old,items:[...new Map([...old.items,...data.items].map(c=>[c.id,c])).values()],next:data.next}));
    }catch(e){report(e.message);}
  },[view.next,report]);
  const stopAudio=useCallback(()=>{audioAbort.current?.abort();audio.current?.pause();audio.current=null;
    setBrowserSpeaking(false);if(window.speechSynthesis)window.speechSynthesis.cancel();},[]);
  const speak=useCallback(async text=>{
    if(!voiceReplies.current||!text)return;
    stopAudio();const clean=text.replace(/```[\s\S]*?```/g,' Code is in the command stream. ').slice(0,500);
    try{
      const ctl=new AbortController();audioAbort.current=ctl;
      const data=await api('/api/speech-audio',{text:clean},ctl.signal);
      if(ctl.signal.aborted)return;
      const player=new Audio('data:audio/wav;base64,'+data.audio);audio.current=player;
      player.onplay=()=>{if(audio.current===player)setBrowserSpeaking(true);};
      player.onended=player.onerror=()=>{if(audio.current===player)setBrowserSpeaking(false);};
      await player.play();
    }catch(e){if(e.name!=='AbortError'&&window.speechSynthesis){
      const voice=window.speechSynthesis.getVoices().find(v=>v.localService&&v.lang.startsWith('en'));
        if(voice){const u=new SpeechSynthesisUtterance(clean);u.voice=voice;
          u.onstart=()=>setBrowserSpeaking(true);u.onend=u.onerror=()=>setBrowserSpeaking(false);
          window.speechSynthesis.speak(u);}
    }}
  },[stopAudio]);
  const transcribe=useCallback(async blob=>{
    const data=await new Promise((resolve,reject)=>{
      const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);
      reader.onerror=()=>reject(new Error('Could not read recording'));reader.readAsDataURL(blob);
    });
    const result=await api('/api/phone/transcribe',{audio:data});return result.text;
  },[]);
  const sendPhone=useCallback(async(text,request_id)=>{
    if(previewTask(text))previewTabs.current.set(request_id,null);
    try{const result=await api('/api/task',{text,request_id,source:'phone'});
      if(result.ignored)previewTabs.current.delete(request_id);return result;}
    catch(error){previewTabs.current.delete(request_id);throw error;}
  },[]);
  const synthesize=useCallback(async text=>(await api('/api/speech-audio',{text})).audio,[]);
  const phoneVoice=usePhoneConversation({enabled:!!state.mobile_access,available:!!state.mobile_mic_available,
    busy:!!state.busy,continuous:!!state.freefall,transcribe,send:sendPhone,synthesize});
  useEffect(()=>{
    if(state.mobile_access&&state.mobile_mic_available&&window.isSecureContext)
      api('/api/phone/warmup',{}).catch(()=>{});
  },[state.mobile_access,state.mobile_mic_available]);
  useEffect(()=>{
    let alive=true,timer,first=true,interval=1000,failures=0;
    async function poll(){
      try{
        const s=await api('/api/events?after='+cursor.current);
        if(!alive)return;
        voiceReplies.current=s.mobile_access?mobileSpeakRef.current:!!s.speak_replies;
        for(const e of s.events){
          if(e.kind==='user')stopAudio();
          if(e.kind==='answer'&&previewTabs.current.has(e.data.request_id)){
            const tab=previewTabs.current.get(e.data.request_id);
            const url=e.data.preview_url;
            previewTabs.current.delete(e.data.request_id);
            if(!url?.startsWith('/preview/'))tab?.close();
            else if(tab&&!tab.closed){
              try{
                if(tab.location.href==='about:blank'){
                  tab.opener=null;
                  tab.location.replace(new URL(url,window.location.origin).href);
                }
              }catch(_){/* The user may have navigated the tab. */}
            }else if(!tab)window.open(url,'_blank','noopener,noreferrer');
          }
          if(e.kind==='answer'&&s.mobile_access&&e.data.source==='phone')phoneVoice.onAnswer(e.data);
          if(!first&&e.kind==='progress_update'&&!s.mobile_access&&!s.native_audio)speak(e.data.text);
          if(!first&&e.kind==='answer'&&((s.mobile_access&&e.data.source==='text'&&!phoneVoice.isActive())||
              (!s.mobile_access&&!s.native_audio&&['native','browser'].includes(e.data.source))))speak(e.data.text);
        }
        if(s.events.length)setLog(old=>reduceEvents(old,s.events));
        cursor.current=s.last_id;first=false;voiceReplies.current=s.mobile_access?mobileSpeakRef.current:!!s.speak_replies;
          failures=0;setConnectionLost(false);
          setState(s);setConnected(true);interval=s.speaking||s.voice==='hearing'?110:
            s.mobile_access&&phoneVoice.isWaiting()?200:s.busy?500:['listening','waiting'].includes(s.voice)?250:750;
      }catch(error){
        if(!alive)return;
        if(++failures>=3){setConnected(false);setConnectionLost(true);}
        // A restarted server has a new session token. Reload only when the
        // server actually serves a different token.
        if(error.status===403)try{
          const page=await fetch('/',{cache:'no-store'});
          if(page.ok){
            const doc=new DOMParser().parseFromString(await page.text(),'text/html');
            const fresh=doc.querySelector('meta[name="jarvis-token"]')?.content;
            if(fresh&&fresh!==token){window.location.reload();return;}
          }
        }catch(_){}
        interval=1000;
      }
      if(alive)timer=setTimeout(poll,interval);
    }
    poll();return()=>{alive=false;clearTimeout(timer);stopAudio();};
  },[speak,stopAudio,phoneVoice.onAnswer,phoneVoice.isActive,phoneVoice.isWaiting]);
  const act=useCallback(async(path,data)=>{
    if(path==='/api/speech'&&!data.enabled){voiceReplies.current=false;stopAudio();}
    if(path==='/api/stop'){stopAudio();setState(old=>({...old,stopping:true,stage:'Stopping'}));}
    try{await api(path,data);}catch(e){
      if(path==='/api/stop')setState(old=>({...old,stopping:false}));
      report(e.message);
    }
  },[report,stopAudio]);
  const closePicker=useCallback(()=>setPicker(false),[]);
  const closeSnapshot=useCallback(()=>setSnapshot(false),[]);
  const selectWorkspace=useCallback(async path=>{await api('/api/workspace',{path});},[]);
  const submit=useCallback(async text=>{
    stopAudio();
    let request_id;
    if(previewTask(text)){
      request_id=Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('');
      previewTabs.current.set(request_id,reservePreviewTab());
    }
    try{await api('/api/task',{text,source:'text',request_id});}
    catch(e){previewTabs.current.get(request_id)?.close();previewTabs.current.delete(request_id);report(e.message);}
  },[report,stopAudio]);
  function voiceAction(){
    if(state.voice==='hearing'&&state.neural){act('/api/finish-listening',{});return;}
    if(state.busy)return;
    if(state.neural)act('/api/talk',{enabled:true});
    else act('/api/voice',{enabled:['off','error'].includes(state.voice)});
  }
  const panels=[
    ...(!state.mobile_access?[{id:'mobile-pairing',title:'Mobile QR pairing',content:<MobilePairing/>}]:[]),
    ...(state.freefall&&!state.mobile_access?[{id:'freefall-control',title:'Freefall control',content:<FreefallControl state={state} act={act}/>}]:[]),
    {id:'chat',title:'Current chat',content:<ChatWindow state={state} view={view} act={act}
      moreChats={moreChats} olderTurns={olderTurns} notices={log.notices}/>},
    {id:'live',title:'Live dashboard',compact:true,content:<LiveDashboard state={state} act={act}/>},
    {id:'activity',title:'Activity and major updates',content:<MissionRail state={state} api={api} Icon={Icon} Spark={Spark}/>},
    {id:'monitor',title:'System monitor',wide:true,content:<MonitorWindow state={state} report={report}/>},
    ...(!state.mobile_access?[{id:'developer',title:'Developer console',wide:true,
      content:<DeveloperPanel state={state} act={act} api={api}/>}]:[]),
    {id:'tools',title:'Capabilities',wide:true,content:<Capabilities api={api} busy={state.busy}/>},
    {id:'workspace',title:'Workspace',content:<div className="panel-stack"><code>{state.workspace||'Loading'}</code>
      <div className="panel-actions"><button className="subtle" disabled={state.busy} onClick={()=>setSnapshot(true)}>Save changes</button>
      <button className="subtle" disabled={state.busy} onClick={()=>setPicker(true)}>Change directory</button></div></div>},
    ...(state.source_view?[{id:'source',title:'Live source',wide:true,content:<SourcePane view={state.source_view}/>}]:[]),
    ...((state.preview||state.draft_url)?[{id:'preview',title:'Live preview',wide:true,
      content:<LivePreview url={state.preview?.url||state.draft_url} live={!!state.draft_url}/>}]:[]),
    ...(state.desktop_frame?[{id:'desktop',title:'Desktop view',wide:true,content:<DesktopFrame revision={state.desktop_frame}/>}]:[]),
    ...(state.visuals||[]).map(item=>({id:'visual-'+item.id,title:item.title,wide:true,content:<VisualWindow item={item}/>})),
  ];
  return <>
    <OrbWorkspace state={{...state,speak_replies:state.mobile_access?mobileSpeak:state.speak_replies,speaking:state.speaking||browserSpeaking||phoneVoice.phase==='speaking'}} items={panels} submit={text=>{if(state.mobile_access&&!state.freefall)phoneVoice.stop();submit(text);}} voiceAction={voiceAction}
      stopTask={()=>{phoneVoice.interrupt();act('/api/stop',{});}} resumeTasks={()=>act('/api/tasks/resume',{})}
      cancelTask={id=>act('/api/tasks/cancel',{id})}
      phoneVoice={{...phoneVoice,start:()=>{stopAudio();phoneVoice.start();}}} connected={connected} disconnected={connectionLost}
      onMute={()=>{if(state.mobile_access){const next=!mobileSpeakRef.current;mobileSpeakRef.current=next;setMobileSpeak(next);if(!next)stopAudio();}
        else act('/api/speech',{enabled:!state.speak_replies});}}
      audioControls={<div className="panel-stack"><VoicePanel state={state} act={act}/><VoiceControls state={state} act={act}/></div>}/>
    {!connectionLost&&<>
      <Approval request={state.approval} act={act}/>
      {snapshot&&<SaveSnapshot api={api} close={closeSnapshot}/>}
      {picker&&<WorkspacePicker path={state.workspace} api={api} close={closePicker} select={selectWorkspace}/>}
      {error&&<div className="toast" role="alert">{error}</div>}
    </>}
  </>;
}
createRoot(document.getElementById('root')).render(<App/>);
