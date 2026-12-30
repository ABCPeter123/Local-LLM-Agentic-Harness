import React, {useCallback, useEffect, useRef, useState} from 'react';
import {PhoneVoiceButton} from './phone_mic.jsx';
import {loadWindowPosition,saveWindowPosition} from './window_layout.js';

const clamp=(v,lo,hi)=>Math.max(lo,Math.min(v,Math.max(lo,hi)));
const narrowQuery='(max-width: 700px), (pointer: coarse) and (max-height: 600px)';

function speedLabel(state){
  const current=state.metrics?.decode_tps,last=state.last_decode;
  const valid=n=>typeof n==='number'&&Number.isFinite(n)&&n>0;
  const format=(n,estimated)=>(estimated?'~':'')+n.toFixed(1)+' t/s';
  if(state.busy&&valid(current))return 'Decode '+format(current,state.metrics.decode_estimated!==false);
  if(state.busy&&/processing prompt|reading the screen|preparing the model/i.test(state.stage||''))return 'Waiting for tokens';
  if(valid(last?.value))return 'Last '+format(last.value,last.estimated);
  return 'No speed recorded yet';
}

const orbColors={
  normal:{glow:'255,119,27',halo:'255,94,10',ring:'255,137,49',tick:'255,151,63',
    arc:'255,159,65',light:'255,215,147',mid:'255,125,32',dark:'131,44,4',
    edge:'255,100,10',wave:'255,173,83',particle:'255,192,105',shadow:'#ff8a28'},
  freefall:{glow:'52,132,255',halo:'35,102,245',ring:'74,144,255',tick:'86,161,255',
    arc:'105,175,255',light:'188,224,255',mid:'62,135,255',dark:'20,48,128',
    edge:'47,106,255',wave:'115,185,255',particle:'153,205,255',shadow:'#438cff'},
  offline:{glow:'115,15,25',halo:'88,9,20',ring:'116,20,27',tick:'139,28,36',
    arc:'130,24,34',light:'176,49,51',mid:'112,18,28',dark:'45,4,12',
    edge:'84,9,19',wave:'158,34,43',particle:'170,45,48',shadow:'#70131c'}
};
const rgba=(rgb,alpha)=>'rgba('+rgb+','+alpha+')';

function OrbCanvas({mode,level,theme,offline}){
  const canvas=useRef(null),signal=useRef({mode,level,theme,offline});
  signal.current={mode,level,theme,offline};
  useEffect(()=>{
    const el=canvas.current,ctx=el.getContext('2d');
    if(!ctx)return;
    let size=0,scale=1,raf=0,last=0,power=0;
    const reduced=window.matchMedia('(prefers-reduced-motion: reduce)');
    function resize(){
      size=el.getBoundingClientRect().width;
      scale=Math.min(window.devicePixelRatio||1,2);
      el.width=Math.round(size*scale);el.height=Math.round(size*scale);
    }
    const observer=new ResizeObserver(resize);observer.observe(el);resize();
    function draw(time){
      raf=requestAnimationFrame(draw);
      if(!size||document.hidden||time-last<(reduced.matches?100:25))return;
      last=time;
      const {mode,level,theme,offline}=signal.current,t=reduced.matches?0:time*.001;
      const ink=orbColors[offline?'offline':theme]||orbColors.normal;
      const pulse=offline?(.75+.20*Math.sin(t*2.8)):1;
      const target=mode==='speaking'?.68+.23*Math.sin(t*13)*Math.sin(t*7):
        mode==='listening'?Math.max(.25,Math.min(1,level||0)):mode==='working'?.45:.12;
      power+=(target-power)*.23;
      const c=size/2,r=size*.265,phase=t*.32;
      ctx.setTransform(scale,0,0,scale,0,0);ctx.clearRect(0,0,size,size);
      const glow=ctx.createRadialGradient(c,c,0,c,c,size*.49);
      glow.addColorStop(0,rgba(ink.glow,(.19+power*.17)*pulse));
      glow.addColorStop(.48,rgba(ink.halo,.19*pulse));glow.addColorStop(1,rgba(ink.halo,0));
      ctx.fillStyle=glow;ctx.fillRect(0,0,size,size);
      ctx.save();ctx.translate(c,c);
      for(let ring=0;!offline&&ring<3;ring++){
        const rr=size*(.37+ring*.037);
        ctx.beginPath();ctx.arc(0,0,rr,0,Math.PI*2);
        ctx.strokeStyle=rgba(ink.ring,.09-ring*.018);ctx.lineWidth=1;ctx.stroke();
        const count=ring===0?100:60;
        for(let i=0;i<count;i++){
          const a=i/count*Math.PI*2+phase*(ring%2?-.35:.25);
          const len=i%5===0?4:1.4;
          ctx.beginPath();ctx.moveTo(Math.cos(a)*rr,Math.sin(a)*rr);
          ctx.lineTo(Math.cos(a)*(rr+len),Math.sin(a)*(rr+len));
          ctx.strokeStyle=rgba(ink.tick,i%5===0?.36:.16);ctx.stroke();
        }
      }
      for(let i=0;!offline&&i<4;i++){
        ctx.beginPath();ctx.arc(0,0,size*(.395+i%2*.035),phase*.5+i*1.57,phase*.5+i*1.57+.5);
        ctx.strokeStyle=rgba(ink.arc,.64);ctx.lineWidth=1.5;ctx.stroke();
      }
      ctx.restore();
      const core=ctx.createRadialGradient(c-r*.23,c-r*.27,r*.02,c,c,r*1.12);
      core.addColorStop(0,rgba(ink.light,.54*pulse));core.addColorStop(.22,rgba(ink.mid,.42*pulse));
      core.addColorStop(.7,rgba(ink.dark,.23*pulse));core.addColorStop(1,rgba(ink.edge,.07*pulse));
      ctx.beginPath();ctx.arc(c,c,r*1.08,0,Math.PI*2);ctx.fillStyle=core;ctx.fill();
      function project(lat,lon){
        const base=.015+power*.025;
        const speech=mode==='speaking'&&!reduced.matches
          ?(.055+.045*power)*Math.sin(lon*5+lat*7-t*15)+.035*Math.sin(lat*12+t*11):0;
        const wave=1+base*Math.sin(lon*5+lat*4+t*2.1)+speech;
        const x=Math.cos(lat)*Math.cos(lon+phase)*wave;
        const y=Math.sin(lat)*wave,z=Math.cos(lat)*Math.sin(lon+phase)*wave;
        const tilt=.24*Math.sin(t*.23)+.2;
        const yy=y*Math.cos(tilt)-z*Math.sin(tilt),zz=y*Math.sin(tilt)+z*Math.cos(tilt);
        return [c+x*r,c+yy*r,zz];
      }
      const strands=Array.from({length:5},()=>new Path2D());
      function strand(points){
        for(let j=1;j<points.length;j++){
          const a=points[j-1],b=points[j],depth=(a[2]+b[2])*.5;
          const path=strands[Math.min(4,Math.max(0,Math.floor((depth+1)*2.5)))];
          path.moveTo(a[0],a[1]);path.lineTo(b[0],b[1]);
        }
      }
      for(let i=1;i<19;i++){
        const lat=-Math.PI/2+i*Math.PI/19,pts=[];
        for(let j=0;j<=72;j++)pts.push(project(lat,j/72*Math.PI*2));
        strand(pts);
      }
      for(let i=0;i<26;i++){
        const pts=[];
        for(let j=0;j<=42;j++)pts.push(project(-Math.PI/2+j/42*Math.PI,i/26*Math.PI*2));
        strand(pts);
      }
      strands.forEach((path,i)=>{
        const rgb=offline?ink.mid:theme==='freefall'?[65+i*10,135+i*14,255].join(','):[255,121+i*12,57].join(',');
        ctx.strokeStyle=rgba(rgb,(.12+i*.105)*pulse);
        ctx.lineWidth=i>2?.9:.55;ctx.stroke(path);
      });
      if(offline){
        // Brightness ripples travel through the orb without moving the window.
        for(let i=0;i<3;i++){
          const cycle=reduced.matches?i/3:(t*.38+i/3)%1;
          ctx.beginPath();ctx.arc(c,c,r*(.12+cycle*.87),0,Math.PI*2);
          ctx.strokeStyle=rgba(ink.wave,.28*Math.sin(cycle*Math.PI)*pulse);
          ctx.lineWidth=2;ctx.stroke();
        }
      }else if(mode==='speaking'){
        for(let i=0;i<3;i++){
          const cycle=reduced.matches?i/3:(t*1.35+i/3)%1;
          const radius=r*(.48+cycle*.56);
          ctx.beginPath();ctx.arc(c,c,radius,0,Math.PI*2);
          ctx.strokeStyle=rgba(ink.wave,.36*Math.sin(cycle*Math.PI));
          ctx.lineWidth=1.3;ctx.stroke();
        }
      }
      ctx.shadowColor=ink.shadow;ctx.shadowBlur=9;
      for(let i=0;i<115;i++){
        const lat=Math.asin(2*((i*.61803398875)%1)-1),lon=i*2.39996323;
        const p=project(lat,lon);
        if(p[2]<0)continue;
        ctx.beginPath();ctx.arc(p[0],p[1],.55+Math.max(0,p[2])*1.15,0,Math.PI*2);
        ctx.fillStyle=rgba(ink.particle,(.28+Math.max(0,p[2])*.62)*pulse);ctx.fill();
      }
      ctx.shadowBlur=0;
    }
    raf=requestAnimationFrame(draw);
    return()=>{cancelAnimationFrame(raf);observer.disconnect();};
  },[]);
  return <canvas ref={canvas} className="orb-canvas" aria-hidden="true"/>;
}

function FloatingPanel({item,index,focus,close,report,scope,mobile,persistent}){
  const box=useRef(null),drag=useRef(null),position=useRef(null);
  const [pos,setPos]=useState(()=>loadWindowPosition(scope,item.id)||({
    x:item.id==='live'?Math.max(8,window.innerWidth-326):clamp(index%2===0?window.innerWidth*.58:window.innerWidth*.04,8,window.innerWidth-320),
    y:item.id==='live'?18:clamp(55+index*35,8,window.innerHeight-170)
  }));
  position.current=pos;
  const move=useCallback((x,y)=>{
    const r=box.current?.getBoundingClientRect();if(!r)return;
    const next={x:clamp(x,8,window.innerWidth-r.width-8),
                y:clamp(y,8,window.innerHeight-Math.min(r.height,80)-84)};
    position.current=next;
    setPos(old=>Math.abs(old.x-next.x)<.5&&Math.abs(old.y-next.y)<.5?old:next);
  },[]);
  useEffect(()=>{
    const el=box.current;if(!el||mobile)return;
    const update=()=>{
      const r=el.getBoundingClientRect();
      report(item.id,{x:r.left,y:r.top,w:r.width,h:r.height});
    };
    const observer=new ResizeObserver(update);observer.observe(el);
    update();
    const resize=()=>{const r=el.getBoundingClientRect();move(r.left,r.top);update();};
    window.addEventListener('resize',resize);
    return()=>{observer.disconnect();window.removeEventListener('resize',resize);report(item.id,null);};
  },[item.id,move,report,mobile]);
  useEffect(()=>{
    if(mobile)return;
    const r=box.current?.getBoundingClientRect();
    if(r){report(item.id,{x:r.left,y:r.top,w:r.width,h:r.height});move(r.left,r.top);}
  },[pos,report,item.id,move,mobile]);
  function down(e){
    if(mobile||e.button!==0||e.target.closest('button'))return;
    const r=box.current.getBoundingClientRect();
    drag.current={x:e.clientX-r.left,y:e.clientY-r.top};
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function finish(){
    if(drag.current){saveWindowPosition(scope,item.id,position.current);drag.current=null;}
  }
  return <section ref={box} className={'orbit-window '+(item.wide?'wide':'')+(item.compact?' compact':'')}
    style={{left:pos.x,top:pos.y,zIndex:10+index,maxHeight:'calc(100dvh - '+(pos.y+84)+'px)'}}
    aria-label={item.title} onPointerDown={()=>focus(item.id)}>
    <header className="orbit-window-head" tabIndex={0} onPointerDown={down}
      onPointerMove={e=>{if(drag.current)move(e.clientX-drag.current.x,e.clientY-drag.current.y);}}
      onPointerUp={finish} onLostPointerCapture={finish}
      onKeyDown={e=>{
        const d={ArrowLeft:[-12,0],ArrowRight:[12,0],ArrowUp:[0,-12],ArrowDown:[0,12]}[e.key];
        if(d&&e.target===e.currentTarget){e.preventDefault();move(pos.x+d[0],pos.y+d[1]);saveWindowPosition(scope,item.id,position.current);}
        if(e.key==='Escape'&&e.target===e.currentTarget)close(item.id);
      }}>
      <span className="window-grip" aria-hidden="true">⠿</span><strong>{item.title}</strong>
      {!persistent&&<button onClick={()=>close(item.id)} aria-label={'Close '+item.title}>×</button>}
    </header>
    <div className="orbit-window-body">{item.content}</div>
  </section>;
}

function Tether({rects}){
  const cx=window.innerWidth*.5,cy=window.innerHeight*.46;
  return <svg className="tethers" width="100%" height="100%" aria-hidden="true">
    <defs><linearGradient id="tether-glow"><stop stopColor="var(--jarvis-accent)" stopOpacity=".65"/>
      <stop offset="1" stopColor="var(--jarvis-accent)" stopOpacity=".2"/></linearGradient></defs>
    {Object.entries(rects).map(([id,r])=>{
      const right=r.x+r.w/2>cx,tx=right?r.x:r.x+r.w,ty=r.y+28;
      const sx=cx+(right?1:-1)*Math.min(75,window.innerWidth*.08);
      return <g key={id}><path d={'M '+sx+' '+cy+' C '+(sx+(right?70:-70))+' '+cy+' '+(tx+(right?-55:55))+' '+ty+' '+tx+' '+ty}
        stroke="url(#tether-glow)" strokeWidth="1.2" fill="none" strokeDasharray="4 5"/>
        <circle cx={tx} cy={ty} r="3" fill="var(--jarvis-accent)"/></g>;
    })}
  </svg>;
}

export function Chart({item}){
  const values=item.values,labels=item.labels,n=values.length;
  const min=Math.min(0,...values),max=Math.max(0,...values),range=max-min||1;
  const y=v=>190-(v-min)/range*162,x=i=>42+(i+.5)*310/n;
  const points=values.map((v,i)=>x(i)+','+y(v)).join(' ');
  return <div className="chart-display">
    <svg viewBox="0 0 370 225" role="img" aria-label={item.title}>
      {[0,1,2,3,4].map(i=><g key={i}><line x1="40" x2="356" y1={28+i*40.5} y2={28+i*40.5} stroke="#6d4127" strokeOpacity=".6"/>
        <text x="35" y={32+i*40.5} textAnchor="end">{Number((max-i*range/4).toPrecision(3))}</text></g>)}
      <line x1="40" x2="356" y1={y(0)} y2={y(0)} stroke="var(--jarvis-accent)"/>
      {item.kind==='line'?<polyline points={points} fill="none" stroke="var(--jarvis-accent)" strokeWidth="2.4" strokeLinejoin="round"/>:
        values.map((v,i)=><rect key={i} x={x(i)-Math.min(20,100/n)} y={Math.min(y(v),y(0))}
          width={Math.min(40,200/n)} height={Math.max(1,Math.abs(y(v)-y(0)))} rx="2" fill="var(--jarvis-accent)"/>)}
      {labels.map((label,i)=>n<=10?<text key={i} x={x(i)} y="211" textAnchor="middle">{label.slice(0,8)}</text>:null)}
    </svg>
    <details><summary>Data values</summary><table><tbody>{labels.map((label,i)=><tr key={i}><td>{label}</td><td>{values[i]}</td></tr>)}</tbody></table></details>
  </div>;
}

export function OrbWorkspace({state,items,submit,voiceAction,phoneVoice,connected,disconnected,onMute,audioControls,stopTask,resumeTasks,cancelTask}){
  const workspace=useRef(null);
  const [narrow,setMobile]=useState(()=>window.matchMedia(narrowQuery).matches);
  const phone=!!state.mobile_access,mobile=phone||narrow;
  useEffect(()=>{
    const q=window.matchMedia(narrowQuery),update=()=>setMobile(q.matches);
    q.addEventListener('change',update);update();return()=>q.removeEventListener('change',update);
  },[]);
  useEffect(()=>{
    if(!mobile||!workspace.current)return;
    const el=workspace.current,v=window.visualViewport,update=()=>{
      el.style.setProperty('--mobile-height',(v?.height||window.innerHeight)+'px');
      el.style.setProperty('--mobile-top',(v?.offsetTop||0)+'px');
    };
    update();window.addEventListener('resize',update);v?.addEventListener('resize',update);v?.addEventListener('scroll',update);
    return()=>{window.removeEventListener('resize',update);v?.removeEventListener('resize',update);v?.removeEventListener('scroll',update);
      el.style.removeProperty('--mobile-height');el.style.removeProperty('--mobile-top');};
  },[mobile]);
  const [open,setOpen]=useState([]),[order,setOrder]=useState([]),[rects,setRects]=useState({}),[menu,setMenu]=useState(false),[audioMenu,setAudioMenu]=useState(false);
  const [text,setText]=useState(''),input=useRef(null),previous=useRef(null);
  const available=new Map(items.map(i=>[i.id,i]));
  const show=useCallback(id=>{
    setOpen(old=>old.includes(id)?old:[...old,id]);
    setOrder(old=>old.at(-1)===id?old:[...old.filter(x=>x!==id),id]);
    setMenu(false);setAudioMenu(false);
  },[]);
  const focus=useCallback(id=>{
    setOrder(old=>old.at(-1)===id?old:[...old.filter(x=>x!==id),id]);
  },[]);
  const close=useCallback(id=>{
    setOpen(old=>old.filter(x=>x!==id));
    setOrder(old=>old.filter(x=>x!==id));
  },[]);
  const report=useCallback((id,r)=>setRects(old=>{
    const prev=old[id];
    if(!r){if(!prev)return old;const next={...old};delete next[id];return next;}
    if(prev&&['x','y','w','h'].every(k=>Math.abs(prev[k]-r[k])<.5))return old;
    return {...old,[id]:r};
  }),[]);
  useEffect(()=>{if(mobile&&!phone&&state.mobile_access===false)show('chat');},[mobile,phone,state.mobile_access,show]);
  useEffect(()=>{if(state.mobile_access===false&&new URLSearchParams(window.location.search).has('mobile-qr'))show('mobile-pairing');},[state.mobile_access,show]);
  useEffect(()=>{
    const old=previous.current,visual=(state.visuals||[]).at(-1)?.id;
    if(!phone&&state.mobile_access===false&&((state.busy&&(!old?.busy||old.started!==state.started))||
       (old&&state.started&&old.started!==state.started)||
       (state.voice==='hearing'&&old?.voice!=='hearing')))show('chat');
    if(!mobile&&state.busy&&(!old?.busy||old.started!==state.started))show('live');
    if(!mobile&&old&&visual&&old.visual!==visual)show('visual-'+visual);
    previous.current={busy:state.busy,started:state.started,voice:state.voice,visual};
  },[state.busy,state.started,state.voice,state.visuals,state.mobile_access,show,mobile,phone]);
  useEffect(()=>{
    const key=e=>{if(e.key==='Escape'){setMenu(false);setAudioMenu(false);}};
    window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key);
  },[]);
  useEffect(()=>{
    const ids=new Set(items.map(i=>i.id));
    setOpen(old=>{const next=old.filter(id=>ids.has(id));return next.length===old.length?old:next;});
    setOrder(old=>{const next=old.filter(id=>ids.has(id));return next.length===old.length?old:next;});
  },[items]);
  const chatOpen=open.includes('chat');
  const toggleChat=()=>chatOpen?close('chat'):show('chat');
  const modeSwitch=!state.mobile_access&&((/\b(?:free\s*fall|freeful)\b/i.test(text)&&
    /\b(?:on|off|enable|disable|activate|deactivate|start|stop|run|launch|open|close|enter|exit|switch)\b/i.test(text))||
    /\b(?:switch back to|return to|normal)\s+jarvis\b/i.test(text));
  const canSend=(!state.busy||state.freefall||state.stopping||modeSwitch)&&!state.pending_prompt;
  function send(){if(canSend&&text.trim()){submit(text.trim());setText('');show('chat');}}
  const mode=phone?(phoneVoice.phase==='speaking'?'speaking':phoneVoice.phase==='listening'?'listening':
    ['transcribing','thinking'].includes(phoneVoice.phase)||state.busy?'working':'idle'):
    state.speaking?'speaking':state.voice==='hearing'?'listening':state.busy?'working':'idle';
  const status=phone&&phoneVoice.phase==='connecting'?'Connecting microphone':
    phone&&phoneVoice.phase==='transcribing'?'Transcribing':mode==='speaking'?'Speaking':
    mode==='listening'?'Listening':mode==='working'?'Working':
    !connected?'Disconnected':phone?'Standing by':state.voice==='off'?'Microphone off':'Standing by';
  if(disconnected)return <div ref={workspace} className="orb-workspace offline-workspace" data-connection="offline">
    <div className="orb-stage offline-stage" aria-label="JARVIS disconnected">
      <div className="orb-trigger"><OrbCanvas mode="idle" level={0} theme="offline" offline/></div>
    </div>
    <span className="screen-reader-only" role="status">JARVIS disconnected. Reconnecting.</span>
  </div>;
  const theme=state.freefall?'freefall':'normal';
  return <div ref={workspace} className={'orb-workspace'+(state.freefall?' freefall-workspace':'')+(mobile?' mobile-layout':'')+(phone?' phone-chat-layout':'')+(phone&&chatOpen?' phone-chat-open':'')} >
    <div className="ambient-grid" aria-hidden="true"/>
    <Tether rects={rects}/>
    <div className={'orb-stage '+mode}>
      <button className="orb-trigger" onClick={toggleChat} aria-label={phone?(chatOpen?'Close current chat':'Open current chat'):'Toggle current chat'} aria-expanded={chatOpen}>
        <OrbCanvas mode={mode} level={state.level} theme={theme}/>
      </button>
      <div className="orb-status" role="status" aria-live="polite"><i className={mode}/><span>J.A.R.V.I.S.</span><small>{status}</small></div>
      {!mobile&&<div className="orb-speed" title="Output tokens per second. ~ indicates an estimate.">{speedLabel(state)}</div>}
    </div>
    {(mobile?order.slice(-1):open).map(id=>{
      if(!available.has(id))return null;
      const zIndex=order.indexOf(id);
      return <FloatingPanel key={(state.workspace||'')+':'+id} item={available.get(id)}
        index={zIndex<0?open.indexOf(id):zIndex}
        scope={state.workspace} focus={focus} close={close} report={report} mobile={mobile}/>;
    })}
    <div className="command-dock">
      {state.freefall_available!==false&&<div className="freefall-task-controls">
        <button type="button" className="freefall-mode-toggle" aria-label="Freefall mode"
          aria-pressed={!!state.freefall} onClick={()=>submit(state.freefall?'Freefall off':'Freefall on')}>
          Freefall {state.freefall?'on':'off'}
        </button>
        {state.freefall&&<button type="button" onClick={()=>show('freefall-control')}>Control · {state.freefall_autonomous?'Autonomous':'Supervised'}</button>}
      </div>}
      {state.freefall&&(state.busy||state.background_tasks?.length>0||state.queued_tasks?.length>0)&&
        <div className="freefall-task-controls" aria-label="Freefall tasks">
          {(state.busy||state.background_tasks?.length>0)&&<button type="button" className="freefall-stop"
            disabled={state.stopping} onClick={stopTask}>{state.stopping?'Stopping…':'■ Stop current task'}</button>}
          {!!state.queued_tasks?.length&&<span>{state.queued_tasks.length} queued</span>}
          {state.task_paused&&!!state.queued_tasks?.length&&<button type="button" onClick={resumeTasks}>Resume queue</button>}
          {!!state.background_tasks?.length&&<span title={state.background_tasks.map(t=>t.text+' — '+t.stage).join('\n')}>
            {state.background_tasks.length} background</span>}
          {!!(state.background_tasks?.length||state.queued_tasks?.length)&&<details className="freefall-task-list">
            <summary>Tasks</summary>
            <div>
              {(state.background_tasks||[]).map(t=><section key={t.id}><span><b>Background</b> {t.text}<small>{t.stage}</small></span>
                <button type="button" onClick={()=>cancelTask(t.id)}>Stop</button></section>)}
              {(state.queued_tasks||[]).map(t=><section key={t.id}><span><b>Queued</b> {t.text}</span>
                <button type="button" onClick={()=>cancelTask(t.id)}>Remove</button></section>)}
            </div>
          </details>}
        </div>}
      {menu&&<div className="dock-menu" aria-label="Available windows">
        <div className="dock-menu-title">Windows</div>
        {items.map(item=><button key={item.id} onClick={()=>show(item.id)}>
          <span>{item.title}</span><small>{open.includes(item.id)?'Open':'Show'}</small></button>)}
      </div>}
      {audioMenu&&<section className="dock-audio-panel" aria-label="Audio settings">
        <header><strong>Audio settings</strong><button type="button" onClick={()=>setAudioMenu(false)} aria-label="Close audio settings">×</button></header>
        {audioControls}
      </section>}
      <form className={'dock-input'+(state.mobile_access?' remote-dock':'')} onSubmit={e=>{e.preventDefault();send();}}>
        <button type="button" className="dock-menu-button" aria-label="Show windows" aria-expanded={menu}
          onClick={()=>{setMenu(!menu);setAudioMenu(false);}}>▦</button>
        {!state.mobile_access&&<button type="button" className="dock-mobile-button" onClick={()=>show('mobile-pairing')}
          title="Mobile QR pairing" aria-label="Mobile QR pairing">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h3v3h-3z M20 14v4 M14 20h4 M20 20h2"/>
          </svg>
        </button>}
        {phone&&<button type="button" className="phone-chat-button" onClick={toggleChat}
          aria-label={phone?(chatOpen?'Close current chat':'Open current chat'):'Toggle current chat'} aria-expanded={chatOpen}>
          <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
            <path d="M3 4h18v13H9l-6 4z M7 9h10 M7 13h7"/></svg>
        </button>}
        {(!phone||chatOpen)&&<input ref={input} value={text} onChange={e=>setText(e.target.value)} placeholder="Message Jarvis"
          maxLength={12000} aria-label="Message Jarvis"/>}
        {(!phone||phoneVoice.phase==='idle')&&<button type="button" className="dock-audio" onClick={onMute} aria-pressed={!state.speak_replies}
          title={state.speak_replies?'Mute Jarvis':'Unmute Jarvis'} aria-label={state.speak_replies?'Mute Jarvis':'Unmute Jarvis'}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 9h4l5-4v14l-5-4H3z"/>
            {state.speak_replies?<path d="M16 9c2 2 2 4 0 6 M19 6c4 4 4 8 0 12"/>:<path d="m16 9 5 6m0-6-5 6"/>}</svg>
        </button>}
        {phone&&<PhoneVoiceButton voice={phoneVoice}/>}
        {!phone&&<><button type="button" className="dock-mic" onClick={voiceAction} title="Talk to Jarvis" aria-label="Talk to Jarvis">◉</button>
        <button type="button" className="dock-audio-settings-button" onClick={()=>{setAudioMenu(!audioMenu);setMenu(false);}}
          aria-label="Audio settings" aria-expanded={audioMenu} title="Audio settings">⚙</button></>}
        {(!phone||chatOpen)&&<button className="dock-send" disabled={!canSend||!text.trim()} aria-label="Send message">↑</button>}
      </form>
    </div>
  </div>;
}
