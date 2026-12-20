const key='jarvis.window-layout.v1';
const memory=new Map();
const idFor=(scope,id)=>JSON.stringify([scope||'default',id]);

function read(){
  try{
    const saved=JSON.parse(window.localStorage.getItem(key)||'{}');
    if(saved&&typeof saved==='object'&&!Array.isArray(saved))return saved;
  }catch(_){}
  return Object.fromEntries(memory);
}

export function loadWindowPosition(scope,id){
  const row=read()[idFor(scope,id)]||memory.get(idFor(scope,id));
  return row&&Number.isFinite(row.x)&&Number.isFinite(row.y)?{x:row.x,y:row.y}:null;
}

export function saveWindowPosition(scope,id,pos){
  if(!Number.isFinite(pos?.x)||!Number.isFinite(pos?.y))return;
  const name=idFor(scope,id),row={x:Math.round(pos.x),y:Math.round(pos.y),time:Date.now()};
  memory.set(name,row);
  const saved={...read(),[name]:row};
  const entries=Object.entries(saved).sort((a,b)=>(b[1]?.time||0)-(a[1]?.time||0)).slice(0,200);
  try{window.localStorage.setItem(key,JSON.stringify(Object.fromEntries(entries)));}catch(_){}
}
