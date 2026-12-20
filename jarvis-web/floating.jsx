import React, {useEffect, useRef, useState} from 'react';

function clamp(pos,width,height){
  return {x:Math.max(0,Math.min(pos.x,window.innerWidth-width)),
          y:Math.max(0,Math.min(pos.y,window.innerHeight-height))};
}

function FloatingWindow({title,index,close,children}){
  const box=useRef(null),drag=useRef(null);
  const [position,setPosition]=useState(null);
  useEffect(()=>{
    function place(){
      const rect=box.current?.getBoundingClientRect();
      if(!rect)return;
      setPosition(old=>clamp(old||{x:window.innerWidth-rect.width-20-index*26,y:92+index*48},rect.width,rect.height));
    }
    place();
    window.addEventListener('resize',place);
    return()=>window.removeEventListener('resize',place);
  },[index]);
  function move(x,y){
    const rect=box.current?.getBoundingClientRect();
    if(rect)setPosition(clamp({x,y},rect.width,rect.height));
  }
  function down(e){
    if(e.button!==0||e.target.closest('button'))return;
    const rect=box.current.getBoundingClientRect();
    drag.current={x:e.clientX-rect.left,y:e.clientY-rect.top};
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function up(){drag.current=null;}
  return <section ref={box} className="float-window" aria-label={title}
    style={position?{left:position.x,top:position.y}:{right:20,top:92+index*48}}>
    <div className="float-head" tabIndex={0} onPointerDown={down}
      onPointerMove={e=>{if(drag.current)move(e.clientX-drag.current.x,e.clientY-drag.current.y);}}
      onPointerUp={up} onPointerCancel={up} onLostPointerCapture={up}
      onKeyDown={e=>{
        const shifts={ArrowLeft:[-12,0],ArrowRight:[12,0],ArrowUp:[0,-12],ArrowDown:[0,12]};
        if(e.key==='Escape'){close();return;}
        if(shifts[e.key]&&position){e.preventDefault();const [x,y]=shifts[e.key];move(position.x+x,position.y+y);}
      }}>
      <span className="float-grip" aria-hidden="true">⠿</span><strong>{title}</strong>
      <button onClick={close} aria-label={'Close '+title}>×</button>
    </div>
    <div className="float-body">{children}</div>
  </section>;
}

export function FloatingWorkspace({state,source,preview,desktop}){
  const [closed,setClosed]=useState(new Set());
  useEffect(()=>{setClosed(new Set());},[state.started]);
  if(!state.busy)return null;
  const windows=[
    {id:'activity',title:'Working now',content:<div className="float-activity">
      <span className="live-mark"/><div><strong>{state.stage||'Preparing context'}</strong>
      <small>{state.tool_actions||0} tool calls · {state.model_calls||0} model calls</small></div></div>},
    ...(state.source_view?[{id:'source',title:'Live source',content:source(state.source_view)}]:[]),
    ...((state.preview||state.draft_url)?[{id:'preview',title:'Live preview',content:preview(state.preview?.url||state.draft_url)}]:[]),
    ...(state.desktop_frame?[{id:'desktop',title:'Desktop view',content:desktop(state.desktop_frame)}]:[])
  ];
  function hide(id){setClosed(old=>new Set([...old,id]));}
  function show(id){setClosed(old=>{const next=new Set(old);next.delete(id);return next;});}
  return <>
    {windows.map((w,i)=>!closed.has(w.id)&&<FloatingWindow key={w.id} title={w.title} index={i}
      close={()=>hide(w.id)}>{w.content}</FloatingWindow>)}
    {windows.some(w=>closed.has(w.id))&&<div className="float-dock" aria-label="Restore live windows">
      {windows.filter(w=>closed.has(w.id)).map(w=><button key={w.id} onClick={()=>show(w.id)}>{w.title}</button>)}
    </div>}
  </>;
}
