import React,{useCallback,useEffect,useRef,useState} from 'react';

// Keep a short pre-roll so the first syllable survives speech detection.
export class SpeechTurn {
  constructor(rate){this.rate=rate;this.noise=.003;this.reset();}
  reset(){this.pre=[];this.preSamples=0;this.frames=[];this.started=false;this.consecutive=0;
    this.voiced=0;this.quiet=0;this.total=0;}
  push(frame){
    let energy=0;for(const v of frame)energy+=v*v;
    const rms=Math.sqrt(energy/frame.length),threshold=Math.max(.009,this.noise*3.2);
    const speech=rms>threshold;
    if(!this.started){
      this.pre.push(frame);this.preSamples+=frame.length;
      while(this.pre.length>1&&this.preSamples-this.pre[0].length>=this.rate*.32)
        this.preSamples-=this.pre.shift().length;
      this.consecutive=speech?this.consecutive+1:0;
      if(!speech)this.noise=Math.max(.001,Math.min(.025,this.noise*.98+rms*.02));
      if(this.consecutive<2)return null;
      this.started=true;this.frames=this.pre.slice();
      this.total=this.frames.reduce((n,f)=>n+f.length,0);this.voiced=frame.length*2;return null;
    }
    this.frames.push(frame);this.total+=frame.length;
    if(speech){this.voiced+=frame.length;this.quiet=0;}else this.quiet+=frame.length;
    if(this.quiet>=this.rate*.72||this.total>=this.rate*25){
      const result=this.voiced>=this.rate*.18?this.frames:null;
      this.reset();return result;
    }
    return null;
  }
}

export function turnWav(frames,rate){
  const length=frames.reduce((n,f)=>n+f.length,0),samples=new Float32Array(length);
  let offset=0;for(const frame of frames){samples.set(frame,offset);offset+=frame.length;}
  const outRate=16000,count=Math.floor(length*outRate/rate);
  const buffer=new ArrayBuffer(44+count*2),view=new DataView(buffer);
  function tag(pos,value){for(let i=0;i<value.length;i++)view.setUint8(pos+i,value.charCodeAt(i));}
  tag(0,'RIFF');view.setUint32(4,36+count*2,true);tag(8,'WAVE');tag(12,'fmt ');
  view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);
  view.setUint32(24,outRate,true);view.setUint32(28,outRate*2,true);view.setUint16(32,2,true);
  view.setUint16(34,16,true);tag(36,'data');view.setUint32(40,count*2,true);
  for(let i=0;i<count;i++){
    const start=Math.floor(i*rate/outRate),end=Math.max(start+1,Math.floor((i+1)*rate/outRate));
    let value=0;for(let j=start;j<end&&j<length;j++)value+=samples[j];
    value=Math.max(-1,Math.min(1,value/(end-start)));
    view.setInt16(44+i*2,value<0?value*32768:value*32767,true);
  }
  return new Blob([buffer],{type:'audio/wav'});
}

function requestId(){
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('');
}
export function speechParts(text){
  let rest=String(text||'').replace(/```[\s\S]*?```/g,' Code is available in chat. ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g,'$1').replace(/[*_#`]/g,'').trim();
  const parts=[];
  while(rest.length>(parts.length?300:120)){
    const limit=parts.length?300:120;
    let cut=Math.max(rest.lastIndexOf('. ',limit),rest.lastIndexOf('! ',limit),
      rest.lastIndexOf('? ',limit),rest.lastIndexOf('\n',limit));
    if(cut<limit*.35)cut=rest.lastIndexOf(' ',limit);
    if(cut<1)cut=limit;else cut++;
    parts.push(rest.slice(0,cut).trim());rest=rest.slice(cut).trim();
  }
  if(rest)parts.push(rest);return parts;
}
function dispose(s){
  if(!s)return;s.active=false;
  try{s.player?.stop();}catch(_){}
  s.stream?.getTracks().forEach(t=>t.stop());
  try{s.node?.disconnect();s.input?.disconnect();s.gain?.disconnect();}catch(_){}
  if(s.context&&s.context.state!=='closed')s.context.close().catch(()=>{});
}

export function usePhoneConversation({enabled,available,busy,continuous=false,transcribe,send,synthesize}){
  const session=useRef(null),mounted=useRef(true);
  const [phase,setPhase]=useState('idle'),[error,setError]=useState('');
  const isActive=useCallback(()=>!!session.current,[]);
  const isWaiting=useCallback(()=>['transcribing','thinking'].includes(session.current?.phase),[]);
  const stop=useCallback((message='')=>{
    const s=session.current;session.current=null;dispose(s);
    if(mounted.current){setPhase('idle');setError(message);}
  },[]);
  const status=useCallback((s,next)=>{
    if(session.current!==s||!s.active)return false;
    s.phase=next;if(mounted.current)setPhase(next);return true;
  },[]);
  const listen=useCallback(s=>{
    if(!status(s,'listening'))return;
    s.id=null;s.detector.reset();s.stream.getAudioTracks().forEach(t=>t.enabled=true);
  },[status]);
  const playAnswers=useCallback(async s=>{
    if(s.playing||!s.active||!s.answers?.length)return;
    s.playing=true;
    try{
      while(s.active&&!s.interrupted&&s.answers.length){
        const data=s.answers.shift();
        if(!status(s,'speaking'))return;
        s.stream.getAudioTracks().forEach(t=>t.enabled=false);
        const parts=speechParts(data.text);
        const prepare=part=>synthesize(part).then(value=>({value}),error=>({error}));
        let pending=parts.length?prepare(parts[0]):null;
        for(let i=0;i<parts.length;i++){
          const result=await pending;
          if(!s.active||s.interrupted)return;
          if(result.error)throw result.error;
          pending=i+1<parts.length?prepare(parts[i+1]):null;
          const bytes=Uint8Array.from(atob(result.value),c=>c.charCodeAt(0));
          const buffer=await s.context.decodeAudioData(bytes.buffer);
          if(!s.active||s.interrupted)return;
          if(s.context.state==='suspended')await s.context.resume();
          if(!s.active||s.interrupted)return;
          await new Promise((resolve,reject)=>{
            const player=s.context.createBufferSource();s.player=player;
            player.buffer=buffer;player.connect(s.context.destination);
            player.onended=()=>{player.disconnect();if(s.player===player)s.player=null;resolve();};
            try{player.start();}catch(e){reject(e);}
          });
          if(!s.active||s.interrupted)return;
        }
      }
      if(s.active&&!s.interrupted)listen(s);
    }catch(e){if(s.active)stop(e.message||'Could not play the reply.');}
    finally{s.playing=false;s.interrupted=false;
      if(s.active&&s.answers.length)Promise.resolve().then(()=>playAnswers(s));}
  },[synthesize,status,listen,stop]);
  useEffect(()=>{
    mounted.current=true;
    const hidden=()=>{if(document.hidden&&session.current)stop('Voice conversation stopped in the background.');};
    document.addEventListener('visibilitychange',hidden);
    return()=>{mounted.current=false;document.removeEventListener('visibilitychange',hidden);
      dispose(session.current);session.current=null;};
  },[stop]);
  useEffect(()=>{if(!enabled&&session.current)stop();},[enabled,stop]);
  useEffect(()=>{if(session.current&&session.current.continuous!==continuous)stop();},[continuous,stop]);
  useEffect(()=>{
    const s=session.current;
    if(busy&&s?.phase==='listening'&&!s.continuous)stop('JARVIS is busy with another request. Start voice again when ready.');
  },[busy,stop]);
  const start=useCallback(async()=>{
    if(session.current)return;
    if(!available){setError('Install the JARVIS voice pack on the PC first.');return;}
    if(busy&&!continuous){setError('JARVIS is busy. Start voice when it is ready.');return;}
    const AudioContextClass=window.AudioContext||window.webkitAudioContext;
    if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia||!AudioContextClass){
      setError('Voice conversation needs HTTPS. Set it up from the desktop QR window.');return;
    }
    const s={active:true,phase:'connecting',continuous,pending:new Set(),answers:[]};
    session.current=s;setError('');setPhase('connecting');
    try{
      s.context=new AudioContextClass();
      const media=navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}})
        .then(stream=>{
          if(!s.active){stream.getTracks().forEach(t=>t.stop());throw new Error('Voice stopped');}
          s.stream=stream;return stream;
        });
      await Promise.all([s.context.resume(),media]);
      if(!s.active)return;
      s.detector=new SpeechTurn(s.context.sampleRate);
      s.input=s.context.createMediaStreamSource(s.stream);
      s.gain=s.context.createGain();s.gain.gain.value=0;s.gain.connect(s.context.destination);
      async function utterance(frames){
        if(!status(s,'transcribing'))return;
        s.stream.getAudioTracks().forEach(t=>t.enabled=false);
        try{
          const text=await transcribe(turnWav(frames,s.context.sampleRate));
          if(!s.active)return;
          if(!text?.trim()){listen(s);playAnswers(s);return;}
          s.id=requestId();const id=s.id;
          s.pending.add(id);status(s,'thinking');
          const response=await send(text.trim(),id);
          if(!s.active)return;
          if(response?.ignored)s.pending.delete(id);
          if((s.continuous||response?.ignored)&&!s.playing){listen(s);playAnswers(s);}
        }catch(e){if(s.active)stop(e.message||'Voice request failed.');}
      }
      function frame(samples){
        if(!s.active||s.phase!=='listening')return;
        const turn=s.detector.push(samples);
        if(turn)utterance(turn);
      }
      if(s.context.audioWorklet&&window.AudioWorkletNode){
        try{
          await s.context.audioWorklet.addModule('/phone-audio-worklet.js');
          if(!s.active)return;
          s.node=new AudioWorkletNode(s.context,'jarvis-phone-capture',
            {numberOfInputs:1,numberOfOutputs:1,outputChannelCount:[1]});
          s.node.port.onmessage=e=>frame(e.data);
        }catch(_){if(!s.active)return;}
      }
      if(!s.node){
        s.node=s.context.createScriptProcessor(1024,1,1);
        s.node.onaudioprocess=e=>frame(e.inputBuffer.getChannelData(0).slice());
      }
      s.input.connect(s.node);s.node.connect(s.gain);listen(s);
    }catch(e){
      if(s.active)stop(e.name==='NotAllowedError'?'Microphone permission was denied.':
        e.message||'Could not start voice conversation.');
    }
  },[available,busy,continuous,transcribe,send,status,listen,stop,playAnswers]);
  const onAnswer=useCallback(async data=>{
    const s=session.current;
    if(!s||!s.pending.has(data.request_id))return;
    s.pending.delete(data.request_id);s.answers.push(data);
    if(s.phase==='listening'||s.phase==='thinking')await playAnswers(s);
  },[playAnswers]);
  const interrupt=useCallback(()=>{
    const s=session.current;if(!s)return;
    s.answers.length=0;
    if(s.playing){s.interrupted=true;try{s.player?.stop();}catch(_){} listen(s);}
  },[listen]);
  return {phase,error,start,stop,interrupt,onAnswer,isActive,isWaiting,dismiss:()=>setError('')};
}

export function PhoneVoiceButton({voice}){
  const active=voice.phase!=='idle';
  return <>
    <button type="button" className={'phone-mic-button '+(active?'recording':'')}
      aria-label={active?'End voice conversation':'Start voice conversation'} aria-pressed={active}
      title={active?'End voice conversation':'Start voice conversation'} onClick={()=>active?voice.stop():voice.start()}>
      {active?<span aria-hidden="true">■</span>:<svg viewBox="0 0 24 24" width="21" height="21" fill="none"
        stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
        <path d="M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0z M5 11v1a7 7 0 0 0 14 0v-1 M12 19v3"/></svg>}
    </button>
    {voice.error&&<div className="phone-mic-help" role="status">
      {voice.error}
      {voice.error&&<button type="button" className="subtle" onClick={voice.dismiss}>Dismiss</button>}
    </div>}
  </>;
}
