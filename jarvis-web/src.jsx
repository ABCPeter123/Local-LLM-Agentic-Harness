import React, {useCallback, useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';
import {WorkspacePicker,FileMap,GitGraph,MissionRail,SaveSnapshot,Capabilities} from './views.jsx';

const token = document.querySelector('meta[name="jarvis-token"]').content;
async function api(path, data, signal) {
  const options={headers:{'X-Jarvis-Token':token},signal};
  if(data!==undefined){options.method='POST';options.headers['Content-Type']='application/json';options.body=JSON.stringify(data);}
  const response=await fetch(path,options), result=await response.json();
  if(!response.ok)throw new Error(result.error || 'Request failed');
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
const Orb=React.memo(function Orb({active=false,level=0}){
  const lat=Array.from({length:13},(_,i)=>-65+i*10);
  const lon=Array.from({length:12},(_,i)=>i*15);
  return <div className={'orb-wrap '+(active?'active':'')} style={{'--voice-level':Math.min(1,level||0)}} aria-hidden="true">
    <svg viewBox="0 0 280 280" className="orb">
      <defs>
        <radialGradient id="halo"><stop stopColor="#55e9ff" stopOpacity=".32"/><stop offset=".55" stopColor="#2779ff" stopOpacity=".15"/><stop offset="1" stopColor="#143eab" stopOpacity="0"/></radialGradient>
        <radialGradient id="ball" cx=".36" cy=".30" r=".78"><stop stopColor="#34c5e6" stopOpacity=".38"/><stop offset=".55" stopColor="#0a5c9e" stopOpacity=".26"/><stop offset="1" stopColor="#03234e" stopOpacity=".75"/></radialGradient>
        <radialGradient id="core"><stop stopColor="#e6ffff"/><stop offset=".20" stopColor="#64efff" stopOpacity=".9"/><stop offset="1" stopColor="#29aaff" stopOpacity="0"/></radialGradient>
        <linearGradient id="ring"><stop stopColor="#76f4ff"/><stop offset=".55" stopColor="#2079df"/><stop offset="1" stopColor="#7e78ff"/></linearGradient>
        <clipPath id="orbclip"><circle cx="140" cy="140" r="62"/></clipPath>
      </defs>
      <circle cx="140" cy="140" r="130" fill="url(#halo)"/>
      <g className="orb-ring" fill="none" stroke="url(#ring)">
        <circle cx="140" cy="140" r="108" strokeWidth=".65" opacity=".45"/>
        <circle cx="140" cy="140" r="101" strokeWidth="2.3" strokeDasharray="2 6" opacity=".75"/>
        <path d="M50 100 A99 99 0 0 1 111 46 M230 180 A99 99 0 0 1 169 234" strokeWidth="3.5"/>
      </g>
      <g className="orb-ring reverse" fill="none" stroke="#5dc8ff">
        <circle cx="140" cy="140" r="88" strokeWidth="1" strokeDasharray="32 9 3 9" opacity=".7"/>
        <path d="M55 140a85 85 0 0 1 32-67 M225 140a85 85 0 0 1-32 67" strokeWidth="2.5"/>
      </g>
      <circle cx="140" cy="140" r="76" fill="none" stroke="#2987bd" opacity=".6"/>
      <circle cx="140" cy="140" r="62" fill="url(#ball)" stroke="#7de6ff" strokeWidth="1.3"/>
      <g clipPath="url(#orbclip)" stroke="#5bdcff" strokeWidth=".7" fill="none" opacity=".65">
        {lat.map(y=><ellipse key={y} cx="140" cy={140+y*.86} rx={Math.sqrt(62*62-(y*.86)**2)} ry={8+Math.abs(y)*.12}/>)}
        {lon.map(a=><ellipse key={a} cx="140" cy="140" rx={Math.max(2,62*Math.sin(a*Math.PI/180))} ry="62"/>)}
      </g>
      <circle cx="127" cy="125" r="31" fill="url(#core)" opacity=".85" className="orb-light"/>
      <g stroke="#70ddff" opacity=".6" fill="none">
        <path d="M18 127v-15h13 M249 112h13v15 M18 153v15h13 M249 168h13v-15 M140 12v12 M140 256v12"/>
        <path d="M30 140h10 M240 140h10"/>
      </g>
    </svg>
  </div>
});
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
function LivePreview({url,live}){
  const [revision,setRevision]=useState(0);
  useEffect(()=>{if(!live)return;const timer=setInterval(()=>setRevision(n=>n+1),4000);return()=>clearInterval(timer);},[live]);
  return <iframe key={revision} title="Generated project preview" src={url} sandbox="allow-scripts"/>;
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
const Trace=React.memo(function Trace({task,preview,draftUrl,draft,stage,sourceView,desktopFrame}){
  const [open,setOpen]=useState(true),[source,setSource]=useState(false);
  if(task.done&&!task.steps.length&&!preview&&!draftUrl&&!draft&&!sourceView&&!desktopFrame)return null;
  return <article className="trace">
    <button className="trace-head" onClick={()=>setOpen(!open)}><span className={'trace-indicator '+(task.done?'done':'running')}/><span className="trace-title">Recent changes and checks</span><Icon name="arrow" size={15}/></button>
    {open&&<div className="trace-body">
      {!task.done&&<div className="trace-stage"><span className="live-mark"/> {stage||'Preparing context'}</div>}
      {task.steps.length?task.steps.slice(-2).map((s,i)=><details className="trace-step" key={i}>
        <summary><span className={'step-dot '+(s.error?'bad':s.finished?'ok':'')}/><span>{s.label}</span>{s.target&&<code>{s.target}</code>}</summary>
        {s.result&&<pre>{s.result}</pre>}
      </details>):<p className="muted">{stage==='Request received'?'Request received. Preparing the workspace.':stage||'Preparing context'}</p>}
      {sourceView&&<SourcePane view={sourceView}/>}
      {desktopFrame&&<DesktopFrame revision={desktopFrame}/>}
      {(preview||draftUrl)&&<div className="preview"><div className="mini-label">LIVE PREVIEW</div><LivePreview url={preview?.url||draftUrl} live={!preview&&!!draftUrl}/></div>}
      {draft&&<><button className="subtle" onClick={()=>setSource(!source)}>{source?'Hide':'Show'} generated source</button>{source&&<pre className="source">{draft}</pre>}</>}
    </div>}
  </article>
});
function VoicePanel({state,act}){
  const voice=state.voice||'off';
  const labels={listening:'Wake listening',hearing:'Listening to command',working:'Processing request',starting:'Starting audio',off:'Microphone off',error:'Audio unavailable'};
  return <div className="hero-panel voice-panel">
    <div className="panel-kicker"><Icon name="mic" size={15}/> AUDIO INPUT</div>
    <div className="panel-title">{labels[voice]||voice}</div>
    <p>{voice==='listening'?'Say “'+(state.wake||'Hey Jarvis')+'” to start.':voice==='hearing'?'Speak your request now.':'Local voice control'}</p>
    <svg className="audio-bars" viewBox="0 0 240 28" role="img" aria-label="Microphone signal">{Array.from({length:30},(_,i)=>{const h=8+Math.sin(i*1.7)**2*16;return <rect key={i} x={i*8} y={(28-h)/2} width="4" height={h} rx="2" className={i/30<(state.level||0)?'lit':''}/>;})}</svg>
    <div className="panel-actions"><button className="subtle" onClick={()=>act('/api/voice',{enabled:voice==='off'||voice==='error'})}>{voice==='off'||voice==='error'?'Enable wake':'Mute mic'}</button>
    {state.neural&&<button className="subtle" disabled={state.busy} onClick={()=>act('/api/talk',{enabled:true})}>Talk once</button>}</div>
  </div>
}
function SpeedPanel({state}){
  const m=state.metrics||{};
  const last=state.last_decode,rate=m.decode_tps??last?.value,estimated=m.decode_tps!=null?m.decode_estimated:last?.estimated;
  const elapsed=state.busy&&state.started?Math.max(0,Math.floor(Date.now()/1000-state.started)):0;
  return <div className="hero-panel speed-panel">
    <div className="panel-kicker"><Icon name="pulse" size={15}/> INFERENCE</div>
    <div className="speed-value">{estimated&&rate!=null?'~':''}{fmt(rate??0)} <small>tok/s</small></div>
    <p>{m.decode_tps!=null?'Decode speed':last?'Last measured speed':'No speed sample yet'}</p>
    <div className="mini-metrics"><span>Prefill <b>{metric(m.prefill_tps,' t/s')}</b></span><span>Request <b>{metric(m.request_tps,' t/s')}</b></span>
      <span>Tokens <b>{m.tokens||0}</b></span><span>Elapsed <b>{Math.floor(elapsed/60)}:{String(elapsed%60).padStart(2,'0')}</b></span></div>
  </div>
}
function Hero({state,act}){
  return <section className="hud hero">
    <div className="hero-grid"/>
    <VoicePanel state={state} act={act}/>
    <div className="core-area"><Orb active={state.busy||state.voice==='hearing'||state.speaking||(state.level||0)>.08} level={state.level}/><div className="core-caption"><i/> {state.busy?'CORE ACTIVE':'SYSTEM CORE'} <i/></div></div>
    <SpeedPanel state={state}/>
  </section>
}
function Composer({busy,submit,suggestion}){
  const [text,setText]=useState('');const input=useRef(null);
  useEffect(()=>{if(suggestion){setText(suggestion.text);input.current?.focus();}},[suggestion]);
  function send(){if(!busy&&text.trim()){submit(text.trim());setText('');}}
  return <form className="composer" onSubmit={e=>{e.preventDefault();send();}}>
    <div className="composer-label"><Icon name="command" size={15}/> NEW REQUEST</div>
    <textarea ref={input} value={text} maxLength={12000} placeholder="Give Jarvis a task…" onChange={e=>setText(e.target.value)}
      onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();send();}}}/>
    <div className="composer-foot"><span>Enter to send · Shift + Enter for a new line</span><button className="send" disabled={busy||!text.trim()} type="submit"><Icon name="send" size={17}/> Send</button></div>
  </form>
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
function Command({state,tasks,notices,act,submit}){
  const end=useRef(null),[suggestion,setSuggestion]=useState(null);
  const count=tasks.reduce((n,t)=>n+t.steps.length,0);
  useEffect(()=>{if(tasks.length)end.current?.scrollIntoView({behavior:'smooth',block:'nearest'});},[count,tasks.length,state.busy]);
  const last=tasks[tasks.length-1];
  return <>
    <Hero state={state} act={act}/>
    <section className="workspace">
      <div className="section-heading"><div><div className="eyebrow">WORKSPACE / 01</div><h1>Command stream</h1></div>
        <VoiceControls state={state} act={act}/></div>
      {state.recovery&&!state.busy&&<div className="recovery-banner"><div><strong>Saved task</strong><p>{state.recovery.task}</p>
        <small>{state.recovery.reason||'Resume from the last checkpoint.'}</small></div>
        <div><button className="subtle" disabled={!state.recovery.can_resume} onClick={()=>act('/api/resume',{})}>Resume</button>
        <button className="subtle" onClick={()=>act('/api/discard',{})}>Discard</button></div></div>}
      <div className="command-layout">
        <div className="command-console">
          <div className="stream">
            {!tasks.length&&<div className="welcome">
              <div className="welcome-art" aria-hidden="true"><svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="40"/><circle cx="50" cy="50" r="29" strokeDasharray="2 4"/><path d="M50 15v12 M50 73v12 M15 50h12 M73 50h12 M37 43l11 7-11 7 M53 58h12"/></svg></div>
              <div><div className="eyebrow">COMMAND UPLINK</div><h2>What are we working on?</h2>
                <p>Give Jarvis a goal. Source reads, edits and verification appear as they happen.</p>
                <div className="quick-prompts">{['Inspect this project','Find performance bottlenecks','Run focused checks'].map(t=>
                  <button key={t} onClick={()=>setSuggestion({text:t})}>{t} <Icon name="arrow" size={12}/></button>)}</div></div>
            </div>}
            {tasks.map((t,i)=><div className="task" key={t.id}>
              <div className="message user-message"><Identity user/><div className="message-content"><div className="message-meta"><b>You</b><span>REQUEST</span></div><p>{t.text}</p></div></div>
              <div className="message assistant-message"><Identity/><div className="message-content">
                <div className="message-meta"><b>Jarvis</b><span>{t.done?(t.status||'complete').replace(/_/g,' '):'LIVE SESSION'}</span></div>
                <Trace task={t} stage={i===tasks.length-1?state.stage:''} preview={i===tasks.length-1?state.preview:null} draftUrl={i===tasks.length-1?state.draft_url:''} draft={i===tasks.length-1?state.draft:''} sourceView={i===tasks.length-1?state.source_view:null}
                  desktopFrame={i===tasks.length-1?state.desktop_frame:null}/>
                {t.answer&&<div className="answer"><RichText text={t.answer}/></div>}
              </div></div>
            </div>)}
            {notices.map((n,i)=><div className="notice" key={i}>{n}</div>)}<div ref={end}/>
          </div>
          {state.voice==='hearing'&&<div className="live-transcript"><span className="live-mark"/>
            <div><small>Live transcription</small><p>{state.transcript||({warming:'Preparing live text',finalizing:'Finishing transcription',reconnecting:'Reconnecting microphone',unavailable:'Live text unavailable, final transcription will continue'}[state.transcript_status]||'Listening')}</p></div></div>}
          <Composer busy={state.busy||!!state.recovery} submit={submit} suggestion={suggestion}/>
          {state.busy&&<div className="stop-row"><span>Task persists until completed or stopped.</span><button className="subtle" onClick={()=>act('/api/stop',{})}>Stop and save</button></div>}
        </div>
        <MissionRail state={state} task={last} Icon={Icon} Spark={Spark}/>
      </div>
    </section>
  </>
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
          <span>GPU layers requested <b>{profile.gpu_layers_requested??'--'}</b></span><span>MTP depth <b>{profile.mtp_depth??'--'}</b></span></div>
        {profile.acceleration&&<div className="profile-metrics">
          <span>Profile <b>{profile.acceleration.mode}</b></span>
          <span>CPU threads <b>{profile.settings?.['--threads']} / {profile.settings?.['--threads-batch']} batch</b></span>
          <span>RAM cache <b>{profile.settings?.['--cache-ram']} MiB</b></span>
          <span>Disk cache <b>{profile.disk_cache?.enabled?(profile.disk_cache.kind==='slot'?'Slot snapshots, '+(profile.disk_cache.state||'ready'):profile.disk_cache.limit_mib+' MiB'):'Unavailable'}</b></span>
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
const majorActions=new Set(['edit_file','write_file','verify','send_email','set_plan','delegate_research']);
function reduceEvents(previous,events){
  let tasks=previous.tasks.map(t=>({...t,steps:[...t.steps]})),notices=[...previous.notices];
  for(const e of events){
    const d=e.data||{},last=()=>tasks[tasks.length-1];
    if(e.kind==='workspace'){tasks=[];notices=[];}
    else if(e.kind==='user'){tasks=[{id:e.id,text:d.text,steps:[],done:false}];notices=[];}
    else if(e.kind==='tool_start'&&last()&&majorActions.has(d.name)){
      const steps=last().steps;
      steps.push({name:d.name,label:labels[d.name]||d.name,target:d.target,finished:false});
      if(steps.length>2)steps.shift();
    }
    else if(e.kind==='tool_result'&&last()&&majorActions.has(d.name)){
      const steps=last().steps,idx=steps.findLastIndex(s=>!s.finished&&s.name===d.name);
      const row={name:d.name,label:labels[d.name]||d.name,target:d.target,result:d.result,finished:true,error:/^(ERROR|exit=(?!0\b)|Patch rejected)/.test(d.result||'')};
      if(idx>=0){
        const previous=steps.slice(0,idx).find(s=>s.finished&&!s.error&&s.name===row.name&&s.target===row.target&&s.result===row.result);
        if(previous&&!row.error)steps.splice(idx,1);
        else steps[idx]=row;
      }else {steps.push(row);if(steps.length>2)steps.shift();}
    } else if(e.kind==='answer'&&last()){last().answer=d.text;last().status=d.status;last().done=true;}
    else if(e.kind==='notice'&&d.text&&!notices.includes(d.text))notices.push(d.text);

  }
  return {tasks,notices:notices.slice(-1)};
}
function App(){
  const [picker,setPicker]=useState(false),[snapshot,setSnapshot]=useState(false);
  const [page,setPage]=useState('Command'),[state,setState]=useState({engine:'loading'}),[log,setLog]=useState({tasks:[],notices:[]}),
    [monitor,setMonitor]=useState({}),[error,setError]=useState(''),[connected,setConnected]=useState(false);
  const cursor=useRef(0),audio=useRef(null),audioAbort=useRef(null),voiceReplies=useRef(false),errorTimer=useRef(null);
  const report=useCallback(msg=>{setError(msg);clearTimeout(errorTimer.current);errorTimer.current=setTimeout(()=>setError(''),6000);},[]);
  const stopAudio=useCallback(()=>{audioAbort.current?.abort();audio.current?.pause();audio.current=null;if(window.speechSynthesis)window.speechSynthesis.cancel();},[]);
  const speak=useCallback(async text=>{
    if(!voiceReplies.current||!text)return;
    stopAudio();const clean=text.replace(/```[\s\S]*?```/g,' Code is in the command stream. ').slice(0,500);
    try{
      const ctl=new AbortController();audioAbort.current=ctl;
      const data=await api('/api/speech-audio',{text:clean},ctl.signal);
      if(ctl.signal.aborted)return;
      audio.current=new Audio('data:audio/wav;base64,'+data.audio);await audio.current.play();
    }catch(e){if(e.name!=='AbortError'&&window.speechSynthesis){
      const voice=window.speechSynthesis.getVoices().find(v=>v.localService&&v.lang.startsWith('en'));
      if(voice){const u=new SpeechSynthesisUtterance(clean);u.voice=voice;window.speechSynthesis.speak(u);}
    }}
  },[stopAudio]);
  useEffect(()=>{
    let alive=true,timer,first=true,interval=1000;
    async function poll(){
      try{
        const s=await api('/api/events?after='+cursor.current);
        if(!alive)return;
        voiceReplies.current=!!s.speak_replies;
        for(const e of s.events){
          if(e.kind==='user')stopAudio();
          if(!first&&!s.native_audio&&e.kind==='answer'&&['native','browser'].includes(e.data.source))speak(e.data.text);
        }
        if(s.events.length)setLog(old=>reduceEvents(old,s.events));
        cursor.current=s.last_id;first=false;voiceReplies.current=!!s.speak_replies;
        setState(s);setConnected(true);interval=s.voice==='hearing'?180:s.busy?400:1000;
      }catch(_){if(alive)setConnected(false);}
      if(alive)timer=setTimeout(poll,interval);
    }
    poll();return()=>{alive=false;clearTimeout(timer);stopAudio();};
  },[speak,stopAudio]);
  const refresh=useCallback(async()=>{try{setMonitor(await api('/api/monitor?refresh=1'));}catch(e){report(e.message);}},[report]);
  useEffect(()=>{
    if(page!=='Monitor')return;
    let alive=true,timer;
    async function poll(){try{const m=await api('/api/monitor');if(alive)setMonitor(m);}catch(e){if(alive)report(e.message);}
      if(alive)timer=setTimeout(poll,3000);}
    poll();return()=>{alive=false;clearTimeout(timer);};
  },[page,report,state.workspace]);
  const act=useCallback(async(path,data)=>{try{await api(path,data);if(path==='/api/speech'&&!data.enabled)stopAudio();}catch(e){report(e.message);}},[report,stopAudio]);
  const closePicker=useCallback(()=>setPicker(false),[]);
  const closeSnapshot=useCallback(()=>setSnapshot(false),[]);
  const selectWorkspace=useCallback(async path=>{await api('/api/workspace',{path});},[]);
  const submit=useCallback(async text=>{stopAudio();try{await api('/api/task',{text,source:'text'});}catch(e){report(e.message);}},[report,stopAudio]);
  return <div className="shell">
    <header className="top"><div className="brand"><div className="brand-mark"><span/></div><div><strong>J.A.R.V.I.S.</strong><small>LOCAL COMMAND CENTER</small></div></div>
      <nav aria-label="Main navigation">{['Command','Monitor','Capabilities'].map((p,i)=><button key={p} className={page===p?'selected':''} onClick={()=>setPage(p)}><Icon name={i===0?'command':i===1?'monitor':'chip'} size={17}/>{p}</button>)}</nav>
      <div className="connection"><i className={connected&&state.engine==='ready'?'online':''}/><span>{!connected?'Disconnected':state.busy?'Processing':state.engine==='ready'?'System online':state.engine}</span><b>{state.version?'V '+state.version:connected?'Unknown build':'...'}</b></div>
    </header>
    <main><div className="workspace-bar"><div className="workspace-path"><Icon name="folder" size={17}/><span>WORKSPACE</span><code title={state.workspace}>{state.workspace||'Loading'}</code></div>
      <div className="workspace-actions"><button className="subtle" disabled={state.busy} onClick={()=>setSnapshot(true)}>Save changes</button>
      <button className="subtle" disabled={state.busy} onClick={()=>setPicker(true)}>Change directory</button></div></div>
      {page==='Command'?<Command state={state} tasks={log.tasks} notices={log.notices} act={act} submit={submit}/>:
      page==='Monitor'?<Monitor state={state} monitor={monitor} refresh={refresh}/>:
      <Capabilities api={api} busy={state.busy}/>}</main>
    <Approval request={state.approval} act={act}/>
    {snapshot&&<SaveSnapshot api={api} close={closeSnapshot}/>}
    {picker&&<WorkspacePicker path={state.workspace} api={api} close={closePicker} select={selectWorkspace}/>}
    {error&&<div className="toast" role="alert">{error}</div>}
    <footer>LOCAL SYSTEM <span>·</span> J.A.R.V.I.S. COMMAND CENTER</footer>
  </div>
}
createRoot(document.getElementById('root')).render(<App/>);
