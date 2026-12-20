import React,{useEffect,useRef,useState} from 'react';
import './conversations.css';

function dateLabel(seconds){
  const date=new Date(seconds*1000),today=new Date();
  if(date.toDateString()===today.toDateString())return 'Today';
  return date.toLocaleDateString(undefined,{month:'short',day:'numeric',year:date.getFullYear()===today.getFullYear()?undefined:'numeric'});
}

export function ConversationPicker({state,view,act,api}){
  const [open,setOpen]=useState(false),[query,setQuery]=useState(''),[rows,setRows]=useState([]),
    [next,setNext]=useState(null),[loading,setLoading]=useState(false),[error,setError]=useState('');
  const root=useRef(null),search=useRef(null),generation=useRef(0);
  const disabled=!!state.busy||!!state.recovery||!state.chat_id;
  const current=(view.current?.id===state.chat_id?view.current:null)||(view.items||[]).find(c=>c.id===state.chat_id);
  useEffect(()=>{
    if(!open)return;
    search.current?.focus();
    const outside=e=>{if(!root.current?.contains(e.target))setOpen(false);};
    const key=e=>{if(e.key==='Escape'){setOpen(false);root.current?.querySelector('.conversation-trigger')?.focus();}};
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',key);
    return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',key);};
  },[open]);
  useEffect(()=>{
    if(!open)return;
    const id=++generation.current;
    setRows([]);setNext(null);setError('');setLoading(true);
    const timer=setTimeout(()=>{
      api('/api/chats?q='+encodeURIComponent(query)+'&limit=40').then(data=>{
        if(generation.current===id){setRows(data.items||[]);setNext(data.next);}
      }).catch(e=>{if(generation.current===id)setError(e.message);})
        .finally(()=>{if(generation.current===id)setLoading(false);});
    },query?180:0);
    return()=>{clearTimeout(timer);generation.current++;};
  },[open,query,api]);
  async function more(){
    if(!next||loading)return;
    const id=generation.current;setLoading(true);
    try{
      const data=await api('/api/chats?q='+encodeURIComponent(query)+'&limit=40&before='+encodeURIComponent(next));
      if(id===generation.current){setRows(old=>[...old,...(data.items||[])]);setNext(data.next);}
    }catch(e){if(id===generation.current)setError(e.message);}
    finally{if(id===generation.current)setLoading(false);}
  }
  function toggle(){setQuery('');setOpen(!open);}
  return <div className="conversation-picker" ref={root}>
    <div className="conversation-actions">
      <button className="conversation-trigger" disabled={disabled} onClick={toggle} aria-expanded={open}
        aria-label="Choose conversation">
        <span className="conversation-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M4 5h16v11H9l-5 4z M8 9h8 M8 12h5"/></svg></span>
        <span className="conversation-caption"><small>Conversation</small><strong>{current?.title||'Current chat'}</strong></span>
        <span className="conversation-chevron" aria-hidden="true">⌄</span>
      </button>
      <button className="conversation-new" disabled={disabled} onClick={()=>{setOpen(false);act('/api/chats/new',{});}}
        title="New conversation" aria-label="New conversation">＋</button>
    </div>
    {open&&<section className="conversation-list" aria-label="Conversation history">
      <div className="conversation-list-head"><strong>Conversations</strong><span>History</span></div>
      <label className="conversation-search"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 4a6 6 0 1 0 0 12 6 6 0 0 0 0-12 M15 15l5 5"/></svg>
        <input ref={search} value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search conversations" maxLength={100}/></label>
      <div className="conversation-results">
        {rows.map(c=><button className={'conversation-row '+(c.id===state.chat_id?'selected':'')} key={c.id}
          onClick={()=>{setOpen(false);act('/api/chats/select',{id:c.id});}}>
          <span><strong>{c.title}</strong><small>{dateLabel(c.updated)}</small></span>
          {c.id===state.chat_id&&<b aria-label="Selected">✓</b>}
        </button>)}
        {!rows.length&&<p className="conversation-empty">{loading?'Loading conversations':error||'No matching conversations'}</p>}
      </div>
      {next&&<button className="conversation-more" disabled={loading} onClick={more}>{loading?'Loading':'More conversations'}</button>}
      {error&&rows.length>0&&<p role="alert" className="conversation-empty">{error}</p>}
    </section>}
  </div>;
}
