"use strict";
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="jarvis-token"]').content;
let cursor=0,initialized=false,state={engine:"loading",voice:"off",busy:false};
let recognition=null,browserListening=false,errorTimer,polling=false,toolCount=0;
let card=null,activeTool=null,previewUrl="",playing=null,audioAbort=null,audioGeneration=0;
const Recognition=window.SpeechRecognition || window.webkitSpeechRecognition;

async function api(path,data,signal) {
  const options={headers:{"X-Jarvis-Token":token},signal};
  if(data!==undefined){options.method="POST";options.headers["Content-Type"]="application/json";options.body=JSON.stringify(data);}
  const response=await fetch(path,options),result=await response.json();
  if(!response.ok)throw new Error(result.error || "Request failed");
  return result;
}
function error(message) {
  $("error").textContent=message;$("error").hidden=false;clearTimeout(errorTimer);
  errorTimer=setTimeout(()=>{$("error").hidden=true;},6000);
}
function stopAudio() {
  audioGeneration++;
  if(audioAbort)audioAbort.abort();
  if(playing){playing.pause();playing=null;}
  if("speechSynthesis" in window)window.speechSynthesis.cancel();
}
async function speak(text) {
  if(!$("speak").checked || !text)return;
  stopAudio();const generation=audioGeneration;
  const clean=text.replace(/```[\s\S]*?```/g," Code is in the task view. ").replace(/[#*_]/g,"").slice(0,500);
  try {
    if(state.neural) {
      audioAbort=new AbortController();
      const result=await api("/api/speech-audio",{text:clean},audioAbort.signal);
      if(generation!==audioGeneration || !$("speak").checked)return;
      playing=new Audio("data:audio/wav;base64,"+result.audio);
      await playing.play();
    } else if("speechSynthesis" in window && generation===audioGeneration) {
      const voices=window.speechSynthesis.getVoices().filter(v=>v.localService);
      if(!voices.length)return;
      const u=new SpeechSynthesisUtterance(clean);u.voice=voices.find(v=>v.lang.startsWith("en")) || voices[0];
      window.speechSynthesis.speak(u);
    }
  } catch (_) {}
}
function inline(parent,text) {
  const parts=text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  for(const part of parts) {
    if(part.startsWith("**") && part.endsWith("**")){const el=document.createElement("strong");el.textContent=part.slice(2,-2);parent.append(el);}
    else if(part.startsWith("`") && part.endsWith("`")){const el=document.createElement("code");el.textContent=part.slice(1,-1);parent.append(el);}
    else parent.append(document.createTextNode(part));
  }
}
function formatted(parent,text) {
  const lines=String(text).split("\n");let code=null,ul=null;
  for(const line of lines) {
    if(line.trim().startsWith("```")) {
      if(code){code=null;}else{const pre=document.createElement("pre");code=document.createElement("code");pre.append(code);parent.append(pre);}
      ul=null;continue;
    }
    if(code){code.textContent+=line+"\n";continue;}
    const bullet=line.match(/^\s*[-*]\s+(.+)/);
    if(bullet){if(!ul){ul=document.createElement("ul");parent.append(ul);}const li=document.createElement("li");inline(li,bullet[1]);ul.append(li);continue;}
    ul=null;if(!line.trim())continue;
    const heading=line.match(/^#{1,4}\s+(.+)/);
    const el=document.createElement(heading?"h3":"p");inline(el,heading?heading[1]:line);parent.append(el);
  }
}
function message(who,text,isUser,status) {
  $("welcome")?.remove();
  const box=document.createElement("div");box.className="message"+(isUser?" user":"");
  const label=document.createElement("span");label.className="who";label.textContent=who+(status?" · "+status:"");
  const body=document.createElement("div");body.className="message-body";
  if(isUser)body.textContent=text;else formatted(body,text);
  box.append(label,body);$("messages").append(box);scrollChat();
}
function scrollChat() {$("messages").scrollTop=$("messages").scrollHeight;}
function makeCard() {
  const el=document.createElement("article");el.className="task-card";
  const head=document.createElement("div");head.className="task-card-head";
  const tag=document.createElement("span");tag.className="eyebrow";tag.textContent="JARVIS / TASK TRACE";
  const stage=document.createElement("strong");stage.textContent="Preparing request";
  head.append(tag,stage);
  const actions=document.createElement("div");actions.className="trace-actions";
  const draft=document.createElement("details");draft.className="draft";draft.hidden=true;
  const summary=document.createElement("summary");summary.textContent="Generated source";
  const pre=document.createElement("pre");draft.append(summary,pre);
  const preview=document.createElement("div");preview.className="site-preview";preview.hidden=true;
  el.append(head,actions,draft,preview);$("messages").append(el);scrollChat();
  return {el,stage,actions,draft,pre,preview};
}
const verbs={read_file:"Inspecting file",write_file:"Creating file",edit_file:"Updating file",
  search:"Searching source",locate:"Finding relevant code",list_files:"Inspecting folder",
  verify:"Checking changes",run_command:"Running command",web_search:"Searching the web",
  web_fetch:"Reading web page",set_plan:"Recording plan",system_info:"Checking system"};
function activity(text) {
  $("activity").querySelector(".empty")?.remove();
  const p=document.createElement("p");p.textContent=text;$("activity").prepend(p);
  while($("activity").children.length>40)$("activity").lastElementChild.remove();
}
function toolStart(d) {
  if(!card)return;
  const box=document.createElement("details");box.className="trace-step";
  const title=document.createElement("summary");
  title.textContent=(verbs[d.name] || d.name)+(d.target?" · "+d.target:"");
  const pre=document.createElement("pre");pre.textContent="Running";
  box.append(title,pre);card.actions.append(box);activeTool={name:d.name,box,pre};
  card.stage.textContent=title.textContent;activity(title.textContent);scrollChat();
}
function toolResult(d) {
  if(activeTool && activeTool.name===d.name) {
    activeTool.pre.textContent=d.result || "No output";
    activeTool.box.dataset.done="true";activeTool=null;
  } else if(card) {
    const box=document.createElement("details");box.className="trace-step";
    const title=document.createElement("summary");title.textContent=(verbs[d.name] || d.name)+" · complete";
    const pre=document.createElement("pre");pre.textContent=d.result || "No output";box.append(title,pre);card.actions.append(box);
  }
}
function showPreview(s) {
  if(!card || !s || !s.url || s.url===previewUrl)return;
  previewUrl=s.url;card.preview.hidden=false;card.preview.replaceChildren();
  const title=document.createElement("div");title.className="preview-head";
  const label=document.createElement("strong");label.textContent="Live website preview";
  const path=document.createElement("span");path.textContent=s.path;title.append(label,path);
  const frame=document.createElement("iframe");frame.setAttribute("sandbox","allow-scripts");
  frame.setAttribute("referrerpolicy","no-referrer");frame.title="Generated website preview";frame.src=s.url;
  card.preview.append(title,frame);
}
function showDraft(url) {
  if(!card || !url || previewUrl)return;
  let frame=card.preview.querySelector("iframe");
  if(!frame) {
    card.preview.hidden=false;
    const title=document.createElement("div");title.className="preview-head";
    const label=document.createElement("strong");label.textContent="Rendering website draft";
    title.append(label);frame=document.createElement("iframe");
    frame.setAttribute("sandbox","allow-scripts");frame.setAttribute("referrerpolicy","no-referrer");
    frame.title="Live website draft";card.preview.replaceChildren(title,frame);
    frame.dataset.refresh="0";
  }
  if(Date.now()-Number(frame.dataset.refresh)>2500) {
    frame.dataset.refresh=String(Date.now());frame.src=url+"?v="+frame.dataset.refresh;
  }
}
function drawSphere() {
  const group = $("sphere-lines"), ns = "http://www.w3.org/2000/svg";
  function project(lat,lon) {
    const x=Math.cos(lat)*Math.cos(lon), y=Math.sin(lat), z=Math.cos(lat)*Math.sin(lon);
    const a=.32, b=.45, y1=y*Math.cos(a)-z*Math.sin(a), z1=y*Math.sin(a)+z*Math.cos(a);
    return [190+56*(x*Math.cos(b)+z1*Math.sin(b)),126+56*y1];
  }
  function line(points) {
    const path=document.createElementNS(ns,"path");
    path.setAttribute("d",points.map((p,i)=>(i?"L":"M")+p[0].toFixed(1)+" "+p[1].toFixed(1)).join(" "));
    group.append(path);
  }
  for(let j=-5;j<=5;j++) {const pts=[];for(let k=0;k<=72;k++)pts.push(project(j*Math.PI/12,k*Math.PI/36));line(pts);}
  for(let j=0;j<18;j++) {const pts=[];for(let k=0;k<=48;k++)pts.push(project(-Math.PI/2+k*Math.PI/48,j*Math.PI/9));line(pts);}
}
function dot(el,cls){el.className=cls;}
function clock() {
  const seconds=state.busy && state.started?Math.max(0,Math.floor(Date.now()/1000-state.started)):0;
  $("elapsed").textContent=String(Math.floor(seconds/60)).padStart(2,"0")+":"+String(seconds%60).padStart(2,"0");
}
function render(s) {
  state=s;
  document.body.dataset.freefall=String(!!s.freefall);
  if(typeof s.speak_replies==="boolean")$("speak").checked=s.speak_replies;
  const engines={loading:"Loading model",ready:s.busy?"Working":"Model ready",error:"Model unavailable"};
  $("engine-label").textContent=engines[s.engine] || s.engine;
  dot($("engine-dot"),s.engine==="error"?"bad":s.engine==="loading" || s.busy?"wait":"live");
  const labels={off:"Off",starting:"Starting",listening:s.freefall?"Conversation listening":"Listening for wake phrase",waiting:"Conversation listening",hearing:"Hearing command",
    working:"Working",error:"Unavailable"};
  $("voice-label").textContent=browserListening?"Browser listening":labels[s.voice] || s.voice;
  dot($("voice-dot"),browserListening || ["listening","hearing"].includes(s.voice)?"live":
    ["starting","working"].includes(s.voice)?"wait":s.voice==="error"?"bad":"");
  const push=s.voice_mode==="push" && ["starting","hearing","working"].includes(s.voice);
  $("native").textContent=push?"Enable wake word":["starting","listening","hearing","working"].includes(s.voice)?"Turn off wake word":"Enable wake word";
  const help={off:"Use Talk or enable wake listening.",starting:"Loading the local speech engine.",
    listening:s.freefall?"Freefall conversation is active. Speak directly.":"Say "+(s.wake || "Hey Jarvis")+". The mic will capture your request.",
    waiting:s.freefall?"Freefall is listening. No wake word needed.":"Listening.",
    hearing:"Wake detected. Listening for your request.",working:"Voice request is running.",
    error:"Speech could not start. Check the operation log."};
  $("voice-help").textContent=browserListening?"Speak now.":help[s.voice] || "";
  if(push && s.voice==="hearing")$("voice-help").textContent="Speak now. Local microphone is active.";
  const level=Math.round((s.level || 0)*100);
  $("meter-fill").style.width=level+"%";$("level-label").textContent=level+"%";
  $("stage").textContent=s.busy?s.stage || "Working":s.engine==="loading"?"Loading model":"Idle";
  $("backend").textContent=s.backend || "Voice backend initializing";
  $("hud").dataset.active=String(!!s.busy || s.voice==="hearing");
  $("core-label").textContent=s.busy?"PROCESSING":s.voice==="hearing"?"AUDIO INPUT":"SYSTEM CORE";
  const m=s.metrics || {};
  $("token-count").textContent=String(m.tokens || 0);
  const speed=v=>typeof v==="number" && Number.isFinite(v)?v.toFixed(1):"-";
  $("token-speed").textContent=(m.decode_estimated && m.decode_tps!=null?"~":"")+speed(m.decode_tps);
  $("prefill-speed").textContent=speed(m.prefill_tps);
  $("request-speed").textContent=speed(m.request_tps);
  if(card && s.busy) {
    card.stage.textContent=s.stage || "Working";
    if(s.draft){card.draft.hidden=false;card.pre.textContent=s.draft;}
    if(s.draft_url && !s.preview)showDraft(s.draft_url);
  }
  if(s.preview)showPreview(s.preview);
  clock();
  $("send").disabled=s.busy || s.engine!=="ready";
  $("talk").textContent=push || browserListening?"■ Stop mic":"◉  Talk";
  $("mic-hint").textContent=s.neural?"Local microphone":"Browser microphone";
  $("talk").disabled=!browserListening && (s.busy || s.engine==="error");
  document.querySelectorAll("[data-prompt]").forEach(b=>b.disabled=s.busy || s.engine!=="ready");
}
function handle(e,replay) {
  const d=e.data;
  if(e.kind==="user"){
    stopAudio();toolCount=0;activeTool=null;previewUrl="";$("tool-count").textContent="0";
    message("You",d.text,true);card=makeCard();
    if(d.source==="native")activity("Voice command recognized.");
  }
  if(e.kind==="answer"){
    if(card){card.stage.textContent="Task "+d.status;card.el.dataset.done="true";}
    message("Jarvis",d.text || "No answer returned.",false,d.status);
    activity("Task "+d.status);
    if(!replay && (d.source==="native" || d.source==="browser"))speak(d.text);
  }
  if(e.kind==="wake")activity("Wake phrase confirmed. Hearing your command.");
  if(e.kind==="notice")activity(d.text);
  if(e.kind==="model_start" && card)card.stage.textContent="Generating response";
  if(e.kind==="verify_start" && card){card.stage.textContent="Checking changed files";activity("Checking changed files");}
  if(e.kind==="tool_start"){$("tool-count").textContent=String(++toolCount);toolStart(d);}
  if(e.kind==="tool_result")toolResult(d);
  if(e.kind==="preview")showPreview(d);
}
async function poll() {
  if(polling)return;
  polling=true;
  try {
    const s=await api("/api/events?after="+cursor);
    for(const e of s.events)handle(e,!initialized);
    cursor=s.last_id;initialized=true;render(s);
  } catch (_) {$("engine-label").textContent="Disconnected";dot($("engine-dot"),"bad");}
  finally{polling=false;}
}
async function submit(text,source="text") {
  if(!text.trim())return false;
  stopAudio();
  try {await api("/api/task",{text,source});$("prompt").value="";await poll();return true;}
  catch(e){error(e.message);return false;}
}
$("composer").addEventListener("submit",e=>{e.preventDefault();submit($("prompt").value);});
$("prompt").addEventListener("keydown",e=>{
  if(e.key==="Enter" && !e.shiftKey && !e.isComposing){e.preventDefault();if(!$("send").disabled)$("composer").requestSubmit();}
});
document.querySelectorAll("[data-prompt]").forEach(b=>b.addEventListener("click",()=>submit(b.dataset.prompt)));
$("native").addEventListener("click",async()=>{
  if(browserListening){error("Stop browser listening first.");return;}
  const enabled=state.voice_mode==="push" || !["starting","listening","hearing","working"].includes(state.voice);
  try{await api("/api/voice",{enabled});await poll();}catch(e){error(e.message);}
});
$("speak").addEventListener("change",async()=>{
  if(!$("speak").checked)stopAudio();
  try{await api("/api/speech",{enabled:$("speak").checked});}catch(e){error(e.message);}
});
function stopBrowser() {
  browserListening=false;recognition=null;$("talk").classList.remove("active");render(state);
}
$("talk").addEventListener("click",async()=>{
  stopAudio();
  if(state.neural) {
    const active=state.voice_mode==="push" && ["starting","hearing","working"].includes(state.voice);
    try{await api("/api/talk",{enabled:!active});await poll();}catch(e){error(e.message);}
    return;
  }
  if(browserListening){if(recognition)recognition.stop();return;}
  if(!Recognition){error("Browser speech recognition is unavailable. Use Chrome or Edge, or install local speech.");return;}
  try {
    if(state.voice!=="off" && state.voice!=="error"){await api("/api/voice",{enabled:false});await poll();}
    const r=new Recognition();recognition=r;r.lang=navigator.language || "en-US";
    r.interimResults=true;r.continuous=false;let submitted=false;
    r.onstart=()=>{browserListening=true;$("talk").classList.add("active");render(state);};
    r.onresult=e=>{
      let interim="",finalText="";
      for(let i=e.resultIndex;i<e.results.length;i++){
        if(e.results[i].isFinal)finalText+=e.results[i][0].transcript;else interim+=e.results[i][0].transcript;
      }
      if(interim)$("mic-hint").textContent=interim;
      if(finalText.trim() && !submitted){submitted=true;submit(finalText.trim(),"browser");r.stop();}
    };
    r.onerror=e=>error("Microphone: "+e.error+". Check browser microphone permissions.");
    r.onend=stopBrowser;r.start();
  }catch(e){stopBrowser();error(e.message || "Could not start microphone.");}
});
drawSphere();poll();setInterval(poll,700);setInterval(clock,250);
