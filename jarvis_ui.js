"use strict";
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="jarvis-token"]').content;
let cursor = 0, initialized = false, state = {engine:"loading",voice:"off",busy:false};
let recognition = null, browserListening = false, errorTimer, polling = false;
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;

async function api(path, data) {
  const options = {headers:{"X-Jarvis-Token":token}};
  if (data !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Request failed");
  return result;
}
function error(message) {
  $("error").textContent = message;
  $("error").hidden = false;
  clearTimeout(errorTimer);
  errorTimer = setTimeout(() => {$("error").hidden = true;}, 6000);
}
function speak(text) {
  if (!$("speak").checked || !("speechSynthesis" in window) || !text) return;
  const voices = window.speechSynthesis.getVoices().filter(v => v.localService);
  const voice = voices.find(v => v.lang.toLowerCase().startsWith("en")) || voices[0];
  const clean = text.replace(/```[\s\S]*?```/g," Code is in the conversation. ")
    .replace(/[#*_`]+/g,"").slice(0,500);
  try {
    const utterance = new SpeechSynthesisUtterance(clean);
    if (voice) {utterance.voice = voice; utterance.lang = voice.lang;}
    window.speechSynthesis.speak(utterance);
  } catch (_) {}
}
function message(who, text, isUser, status) {
  $("welcome")?.remove();
  const box = document.createElement("div");
  box.className = "message" + (isUser ? " user" : "");
  const label = document.createElement("span");
  label.className = "who"; label.textContent = who + (status ? " · " + status : "");
  const body = document.createElement("div"); body.textContent = text;
  box.append(label, body); $("messages").append(box);
  $("messages").scrollTop = $("messages").scrollHeight;
}
function activity(text) {
  $("activity").querySelector(".empty")?.remove();
  const p = document.createElement("p"); p.textContent = text;
  $("activity").prepend(p);
  while ($("activity").children.length > 60) $("activity").lastElementChild.remove();
}
function dot(el, cls) { el.className = cls; }
function render(s) {
  state = s;
  if (typeof s.speak_replies === "boolean") $("speak").checked = s.speak_replies;
  const engines = {loading:"Loading model",ready:s.busy?"Working":"Model ready",error:"Model unavailable"};
  $("engine-label").textContent = engines[s.engine] || s.engine;
  dot($("engine-dot"), s.engine === "error" ? "bad" : s.engine === "loading" || s.busy ? "wait" : "live");
  const labels = {off:"Off",starting:"Starting",listening:"Listening for wake word",hearing:"Hearing command",
    working:"Working",error:"Unavailable"};
  $("voice-label").textContent = browserListening ? "Browser listening" : labels[s.voice] || s.voice;
  dot($("voice-dot"), browserListening || s.voice === "listening" || s.voice === "hearing" ? "live" :
    s.voice === "starting" || s.voice === "working" ? "wait" : s.voice === "error" ? "bad" : "");
  $("native").textContent = ["starting","listening","hearing","working"].includes(s.voice) ? "Turn off wake word" : "Enable wake word";
  const help = {off:"Wake word is off. Use Talk or enable Windows listening.",starting:"Starting Windows speech.",
    listening:"Say Jarvis, wait for Yes, then speak your request.",hearing:"Wake word heard. Speak your request now.",
    working:"Voice request is running.",error:"Windows speech could not start. Use Talk or check the activity log."};
  $("voice-help").textContent = browserListening ? "Speak now. Your words will appear in the conversation." : help[s.voice] || "";
  $("send").disabled = s.busy || s.engine === "error";
  $("talk").disabled = !browserListening && (s.busy || s.engine === "error");
  document.querySelectorAll("[data-prompt]").forEach(b => b.disabled = s.busy || s.engine === "error");
}
function handle(e, replay) {
  const d = e.data;
  if (e.kind === "user") { message("You",d.text,true); if (d.source === "native") activity("Voice command recognized."); }
  if (e.kind === "answer") {
    message("Jarvis",d.text || "No answer returned.",false,d.status);
    activity("Task " + d.status);
    if (!replay && d.source !== "native") speak(d.text);
  }
  if (e.kind === "wake") activity("Wake word heard. Waiting for command.");
  if (e.kind === "notice") activity(d.text);
  if (e.kind === "tool_start") activity("Running " + d.name);
  if (e.kind === "tool_result") activity(d.name + " finished");
}
async function poll() {
  if (polling) return;
  polling = true;
  try {
    const s = await api("/api/events?after=" + cursor);
    for (const e of s.events) handle(e,!initialized);
    cursor = s.last_id; initialized = true; render(s);
  } catch (_) {
    $("engine-label").textContent = "Disconnected"; dot($("engine-dot"),"bad");
  } finally {polling = false;}
}
async function submit(text,source="text") {
  if (!text.trim()) return false;
  try {
    await api("/api/task",{text,source});
    $("prompt").value = ""; await poll(); return true;
  } catch (e) {error(e.message); return false;}
}
$("composer").addEventListener("submit", e => {e.preventDefault(); submit($("prompt").value);});
$("prompt").addEventListener("keydown",e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {e.preventDefault(); if (!$("send").disabled) $("composer").requestSubmit();}
});
document.querySelectorAll("[data-prompt]").forEach(b => b.addEventListener("click",() => submit(b.dataset.prompt)));
$("native").addEventListener("click",async () => {
  if (browserListening) {error("Stop browser listening first."); return;}
  const enabled = !["starting","listening","hearing","working"].includes(state.voice);
  try {await api("/api/voice",{enabled}); await poll();} catch (e) {error(e.message);}
});
$("speak").addEventListener("change",async () => {
  try {await api("/api/speech",{enabled:$("speak").checked});}
  catch (e) {error(e.message);}
});
function stopBrowser() {
  browserListening = false; recognition = null;
  $("talk").textContent = "◉  Talk"; $("talk").classList.remove("active");
  $("mic-hint").textContent = "Browser microphone"; render(state);
}
$("talk").addEventListener("click",async () => {
  if (browserListening) { if (recognition) recognition.stop(); return; }
  if (!Recognition) {error("Browser speech recognition is unavailable. Use Chrome or Edge, Windows wake word, or typing."); return;}
  try {
    if (state.voice !== "off" && state.voice !== "error") {
      await api("/api/voice",{enabled:false}); await poll();
    }
    const r = new Recognition(); recognition = r; r.lang = navigator.language || "en-US";
    r.interimResults = true; r.continuous = false; let submitted = false;
    r.onstart = () => {
      browserListening = true; $("talk").textContent = "■  Stop";
      $("talk").classList.add("active"); $("mic-hint").textContent = "Listening now";
      render(state);
    };
    r.onresult = e => {
      let interim = "", finalText = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        if (e.results[i].isFinal) finalText += e.results[i][0].transcript;
        else interim += e.results[i][0].transcript;
      }
      if (interim) $("mic-hint").textContent = interim;
      if (finalText.trim() && !submitted) {
        submitted = true;
        $("mic-hint").textContent = "Heard: " + finalText;
        speak("I heard you.");
        submit(finalText.trim(),"browser");
        r.stop();
      }
    };
    r.onerror = e => error("Microphone: " + e.error + ". Check browser microphone permissions.");
    r.onend = stopBrowser;
    r.start();
  } catch (e) {stopBrowser(); error(e.message || "Could not start microphone.");}
});
if (!Recognition) $("mic-hint").textContent = "Browser speech unavailable";
poll(); setInterval(poll,700);
