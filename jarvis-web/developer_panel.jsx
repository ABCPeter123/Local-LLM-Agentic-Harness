import React,{useEffect,useMemo,useRef,useState} from 'react';

const names={
  user:'Prompt received',answer:'Response',tool_start:'Action started',tool_result:'Action finished',
  phase:'Progress',notice:'System notice',model_start:'Model request',model_metrics:'Model timing',
  progress_update:'Spoken update',subagent_start:'Research started',subagent_done:'Research finished',
  subagent_model:'Research model',subagent_tool:'Research action',state:'Runtime state',workspace:'Workspace'
};
const tools={
  desktop_inspect:'Read screen',desktop_look:'Inspect screen',desktop_action:'Screen action',
  desktop_query:'Read page',desktop_control:'Control page',desktop_read_text:'Read screen text',
  desktop_fill_fields:'Fill fields',desktop_wait:'Wait for page',desktop_windows:'Inspect windows',
  web_search:'Web search',web_fetch:'Read web page',open_url:'Open page',read_file:'Read file',
  edit_file:'Edit file',write_file:'Write file',write_files:'Write files',run_command:'Run command',
  run_powershell:'Run PowerShell',verify:'Verify result',mcp_call:'Connected tool'
};
const groups={
  All:e=>!['state','model_first_token','speech_preview'].includes(e.kind),
  Actions:e=>['tool_start','tool_result','subagent_tool'].includes(e.kind),
  Model:e=>['model_start','model_metrics','subagent_model','progress_update'].includes(e.kind),
  System:e=>!['tool_start','tool_result','subagent_tool','model_start','model_metrics','subagent_model'].includes(e.kind)
};
function timeLabel(value){
  if(typeof value!=='number')return '--:--:--.---';
  const d=new Date(value*1000);
  const base=d.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'});
  return `${base}.${String(d.getMilliseconds()).padStart(3,'0')}`;
}
function durationLabel(ms){
  if(typeof ms!=='number'||!Number.isFinite(ms)||ms<0)return '';
  return ms>=1000?`${(ms/1000).toFixed(2)}s`:`${Math.round(ms)}ms`;
}
function resultSummary(value){
  if(!value)return 'Finished';
  const raw=String(value);
  if(/^ERROR/i.test(raw))return raw.replace(/^ERROR:\s*(?:ValueError:\s*)+/i,'Error: ');
  try{
    const data=JSON.parse(raw);
    if(data.window&&Array.isArray(data.controls)){
      const labels=data.controls.map(c=>c.name).filter(Boolean).slice(0,8);
      return `${data.window}: ${labels.length?labels.join(' · '):'No matching controls'}`;
    }
    if(data.window&&data.text)return `${data.window}: ${data.text}`;
    if(Array.isArray(data.windows))return `Found ${data.windows.length} windows: `+data.windows.map(w=>w.title).filter(Boolean).slice(0,5).join(' · ');
    if(Array.isArray(data.tabs))return `Found ${data.tabs.length} tabs: `+data.tabs.map(t=>t.title).filter(Boolean).slice(0,5).join(' · ');
    if(data.selected)return `Selected ${data.selected}${data.verified?' (confirmed)':''}`;
    if(data.operation)return `${data.operation.replaceAll('_',' ')}${data.control?`: ${data.control}`:''}${data.verified?' (confirmed)':''}`;
    if(data.ok)return data.verified?'Completed and confirmed':'Action sent, checking result';
  }catch(_){/* Plain tool output. */}
  return raw.replace(/```(?:json)?/g,'').trim();
}
function eventText(event){
  const d=event.data||{};
  if(event.kind==='tool_start')return [tools[d.name]||d.name||'Tool action',d.target].filter(Boolean).join(' · ');
  if(event.kind==='tool_result')return resultSummary(d.result);
  if(event.kind==='model_metrics'){
    const values=[];
    if(typeof d.tokens==='number')values.push(`${d.tokens} tokens`);
    if(typeof d.decode_tps==='number')values.push(`${d.decode_tps.toFixed(1)} t/s`);
    if(typeof d.seconds==='number')values.push(`${d.seconds.toFixed(1)} sec`);
    return values.join(' · ')||'Model metrics updated';
  }
  if(event.kind==='model_start')return 'Preparing a local model response';
  if(event.kind==='progress_update')return d.text||d.stage||'Progress update';
  if(event.kind==='answer')return d.text||d.status||'Response completed';
  if(event.kind==='user')return d.text||'Prompt received';
  if(event.kind==='phase')return d.name||'Task phase changed';
  if(event.kind==='notice')return d.text||'JARVIS notice';
  if(event.kind==='workspace')return d.path||'Workspace changed';
  if(event.kind==='subagent_start')return `Research worker ${d.index??''} started`.trim();
  if(event.kind==='subagent_done')return `Research worker ${d.index??''} finished`.trim();
  return Object.values(d).filter(v=>typeof v==='string'||typeof v==='number').join(' · ')||'Runtime event';
}
function eventDetail(event){
  const d=event.data||{};
  return Object.entries(d).filter(([,value])=>value!==null&&value!==undefined&&value!=='')
    .map(([key,value])=>`${key}: ${typeof value==='object'?JSON.stringify(value):String(value)}`).join('\n');
}

export function DeveloperPanel({state,act,api}){
  const [events,setEvents]=useState([]),[filter,setFilter]=useState('All'),[search,setSearch]=useState('');
  const [error,setError]=useState(''),[settings,setSettings]=useState(null);
  const cursor=useRef(0),list=useRef(null),follow=useRef(true);
  useEffect(()=>{
    let active=true,timer;
    async function poll(){
      try{
        const result=await api('/api/dev/logs?after='+cursor.current+'&limit=100');
        if(!active)return;
        if(result.items?.length)setEvents(old=>[...old,...result.items].slice(-240));
        if(typeof result.last_id==='number')cursor.current=result.last_id;
        setSettings(result.settings||null);setError('');
      }catch(e){if(active)setError(e.message);}
      if(active)timer=setTimeout(poll,1000);
    }
    poll();return()=>{active=false;clearTimeout(timer);};
  },[api]);
  useEffect(()=>{if(follow.current&&list.current)list.current.scrollTop=list.current.scrollHeight;},[events,filter,search]);
  const visible=useMemo(()=>events.filter(e=>groups[filter](e)&&
    (!search||`${names[e.kind]||e.kind} ${eventText(e)} ${eventDetail(e)}`.toLowerCase().includes(search.toLowerCase()))),
    [events,filter,search]);
  const profile=state.profile||{},launch=profile.settings||{};
  const model=profile.model?String(profile.model).split(/[\\/]/).pop():'Waiting for model';
  return <div className="dev-panel">
    <div className="dev-overview">
      <div className="dev-status"><i className={state.engine==='ready'?'online':''}/><span><small>ENGINE</small><b>{state.engine||'Loading'}</b></span></div>
      <div className="dev-status"><i className={state.busy?'working':''}/><span><small>SESSION</small><b>{state.busy?(state.freefall?'Freefall task':'Working'):'Ready'}</b></span></div>
      <div className="dev-status"><i className={state.freefall?'freefall':''}/><span><small>MODE</small><b>{state.freefall?'Freefall':'JARVIS'}</b></span></div>
    </div>

    <details className="dev-section dev-settings-section">
      <summary className="dev-section-head"><div><span className="dev-eyebrow">RUNTIME CONTROLS</span><h2>Settings</h2></div><span>Show controls</span></summary>
      <div className="dev-settings">
        <label className="dev-setting"><span><b>Voice replies</b><small>Let JARVIS speak its responses.</small></span>
          <input type="checkbox" checked={!!state.speak_replies} onChange={e=>act('/api/speech',{enabled:e.target.checked})}/></label>
        <label className="dev-setting"><span><b>Spoken progress</b><small>Short updates during longer tasks.</small></span>
          <select value={state.progress_updates||settings?.progress_updates||'brief'} onChange={e=>act('/api/progress-updates',{mode:e.target.value})}>
            <option value="off">Off</option><option value="brief">Brief</option><option value="detailed">Detailed</option>
          </select></label>
        <label className="dev-setting"><span><b>Acknowledgements</b><small>Speak a brief confirmation when work starts.</small></span>
          <input type="checkbox" checked={!!state.ack_enabled} onChange={e=>act('/api/ack',{enabled:e.target.checked})}/></label>
        <label className="dev-setting"><span><b>Headphone interruption</b><small>Allow speech to interrupt voice playback.</small></span>
          <input type="checkbox" checked={!!state.barge_enabled} onChange={e=>act('/api/barge',{enabled:e.target.checked})}/></label>
      </div>
      <div className="dev-profile">
        <div><small>LOCAL MODEL</small><b title={profile.model||''}>{model}</b></div>
        <div><small>GPU LAYERS</small><b>{profile.gpu_layers_requested??launch['--n-gpu-layers']??'--'}</b></div>
        <div><small>CONTEXT</small><b>{launch['--ctx-size']?`${launch['--ctx-size']} tokens`:'--'}</b></div>
        <p>Model launch settings come from the active inference profile. Change those in the profile and restart JARVIS.</p>
      </div>
    </details>

    <section className="dev-section dev-log-section">
      <div className="dev-section-head"><div><span className="dev-eyebrow">LIVE EVENT STREAM</span><h2>Logs <span>{visible.length}</span></h2></div>
        <button className="subtle" type="button" onClick={()=>setEvents([])}>Clear view</button></div>
      <label className="dev-search"><span aria-hidden="true">⌕</span><input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Filter messages and tools" aria-label="Filter developer logs"/></label>
      <div className="dev-filters" role="tablist" aria-label="Log categories">
        {Object.keys(groups).map(name=><button type="button" role="tab" aria-selected={filter===name} className={filter===name?'selected':''} key={name} onClick={()=>setFilter(name)}>{name}</button>)}
      </div>
      <div className="dev-log-list" ref={list} onScroll={e=>{const el=e.currentTarget;follow.current=el.scrollHeight-el.scrollTop-el.clientHeight<50;}}>
        {!visible.length&&!error&&<div className="dev-empty">{events.length?'No events match this filter.':'Waiting for JARVIS activity.'}</div>}
        {visible.map(event=><article className={'dev-log-card '+event.kind.replace(/[^a-z_]/g,'')+(/^ERROR/i.test(String(event.data?.result||''))?' failed':'')} key={event.id}>
          <div className="dev-log-meta"><span className="dev-log-type">{names[event.kind]||event.kind.replaceAll('_',' ')}</span>
            {event.data?.name&&<span className="dev-log-tool">{tools[event.data.name]||event.data.name.replaceAll('_',' ')}</span>}
            {typeof event.data?.duration_ms==='number'&&<span className="dev-log-tool">{durationLabel(event.data.duration_ms)}</span>}
            {typeof event.data?.elapsed_ms==='number'&&<span className="dev-log-tool">+{durationLabel(event.data.elapsed_ms)}</span>}
            <time title={event.timestamp||''}>{timeLabel(event.time)}</time></div>
          <p className="dev-log-message">{eventText(event)}</p>
          {eventDetail(event)&&<details className="dev-raw"><summary>Technical details</summary><pre>{eventDetail(event)}</pre></details>}
        </article>)}
      </div>
      {error&&<p className="dev-error" role="status">Log connection: {error}</p>}
    </section>
  </div>;
}
