"""Persistent Freefall mode for the JARVIS request loop."""
import json
from datetime import datetime, timezone
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time


def control_command(text):
    words = re.sub(r"[^a-z0-9 ]", " ", str(text).lower()).split()
    phrase = " ".join(words)
    # Parakeet sometimes renders the mode name as "freeful".
    phrase = re.sub(r"\b(?:free fall|free full|freeful)\b", "freefall", phrase)
    # Speech recognition may put a filler before the polite request or wake name.
    # Consume only known leading phrases, then match the entire command below.
    while True:
        cleaned = re.sub(r'^(?:(?:please|uh|um|erm|hmm|well)\s+|'
                         r'(?:hey )?jarvis\s+|(?:can|could|would|will) you\s+|'
                         r'i want you to\s+)', '', phrase)
        if cleaned == phrase:break
        phrase = cleaned
    phrase = re.sub(r'(?:\s+(?:please|thanks|thank you|uh|um|right now|now))+$', '', phrase)
    if phrase in {"turn on","turn off","switch on","switch off","freefall mode"}:
        return "clarify"
    if phrase in {"freefall on", "freefall mode on", "turn on freefall", "turn on freefall mode",
                  "turn freefall on", "turn freefall mode on", "switch on freefall", "switch on freefall mode",
                  "enable freefall", "enable freefall mode", "activate freefall", "activate freefall mode",
                  "start freefall", "start freefall mode", "run freefall", "run freefall mode",
                  "launch freefall", "launch freefall mode", "open freefall", "open freefall mode",
                  "open the freefall mode", "enter freefall", "switch to freefall", "switch to freefall mode"}:
        return "freefall_on"
    if phrase in {"freefall off", "freefall mode off", "turn off freefall", "turn off freefall mode",
                  "turn freefall off", "turn freefall mode off", "switch off freefall", "switch off freefall mode",
                  "disable freefall", "disable freefall mode", "deactivate freefall mode",
                  "stop freefall", "stop freefall mode", "close freefall", "close freefall mode",
                  "exit freefall", "exit freefall mode",
                  "switch back to jarvis", "return to jarvis", "normal jarvis mode"}:
        return "freefall_off"
    if phrase in {"is freefall on", "is freefall mode on", "is freefall active", "freefall status",
                  "is freefall enabled", "is freefall mode enabled", "is freefall mode active",
                  "are you in freefall", "are you in freefall mode", "are we in freefall",
                  "are we in freefall mode", "what mode are you in", "which mode are you in",
                  "are you running freefall", "are you running freefall mode",
                  "you have freefall open", "you have freefall on", "freefall is on",
                  "freefall is active", "freefall mode is on"} or re.fullmatch(
            r'are you (?:still|currently) in freefall(?: mode)?',phrase) or re.fullmatch(
            r'(?:you are|you re|we are|i am) in freefall(?: mode)?',phrase):
        return "freefall_status"
    if (re.match(r'^(?:turn|switch|enable|disable|activate|deactivate|start|stop|run|launch|enter|exit)\b',phrase)
            and re.search(r'\bfreefall\b',phrase)):
        return "freefall_clarify"
    if phrase in {"voice on", "turn on voice", "turn your voice on", "turn on your voice",
                  "turn the voice on", "enable voice", "speak aloud", "unmute yourself"}:
        return "voice_on"
    if phrase in {"voice off", "turn off voice", "turn your voice off", "turn off your voice",
                  "turn the voice off", "disable voice", "text only", "mute yourself"}:
        return "voice_off"
    if phrase in {"microphone on", "mic on", "unmute microphone", "unmute mic"}:
        return "mic_on"
    if phrase in {"microphone off", "mic off", "mute microphone", "mute mic",
                  "turn off microphone", "turn off mic"}:
        return "mic_off"
    return None


def jarvis_system_prompt(prompt,autonomous=False):
    """Keep the assistant identity in the upstream screen-agent prompt."""
    prompt=prompt.replace('You are Freefall', 'You are Jarvis in Freefall mode', 1)
    control=('The user enabled autonomous control for this session. The host handles approval requests. '
             'Stay within the requested task and report actual results.\n\n' if autonomous else '')
    return (control+'Your name is Jarvis. Freefall is an active mode of Jarvis. '
            'The runtime has already enabled this mode. Use the available screen tools and follow '
            'their approval rules. Report only actions that actually ran. '
            'When the user says Jarvis, they mean you.\n\n'+prompt)


def screen_max_edge(context):
    """Choose the screen image size independently of the model context."""
    value=os.environ.get('JARVIS_FREEFALL_MAX_EDGE')
    # A full-size desktop can spend a minute in multimodal prefill on the
    # laptop GPU before producing its first token. Start with a smaller frame.
    if value is None:return 768
    try:edge=int(value)
    except ValueError as exc:raise ValueError('JARVIS_FREEFALL_MAX_EDGE must be an integer') from exc
    if not 512<=edge<=1280:raise ValueError('JARVIS_FREEFALL_MAX_EDGE must be between 512 and 1280')
    return edge


def planner_max_edge(text, context):
    """Use smaller frames for simple pointer moves and retain an explicit override."""
    if 'JARVIS_FREEFALL_MAX_EDGE' in os.environ:return screen_max_edge(context)
    if re.search(r'\b(?:move|point|circle)\b.*\b(?:mouse|cursor|pointer)\b',text,re.I):return 512
    return 640


class FreefallMode:
    def __init__(self, state, *, allow_control=True, popen=subprocess.Popen):
        self.state = Path(state) / "freefall"
        self.popen = popen
        self.allow_control = allow_control
        self.autonomous=False
        self.tool_runner=None
        self.tool_options={}
        self.workspace_lock=threading.Lock()
        self.enabled = False
        self.lock = threading.RLock()
        from jarvis_freefall_tasks import DesktopAccess
        from jarvis_freefall_browser import shared_browser
        self.desktop=DesktopAccess()
        self.browser=shared_browser()

    def set_autonomous(self,enabled):
        if type(enabled) is not bool:raise ValueError('Invalid control mode')
        with self.lock:
            if enabled and (not self.enabled or not self.allow_control):
                raise ValueError('Freefall desktop control must be enabled first')
            self.autonomous=enabled

    def control(self, text):
        command = control_command(text)
        if not command:
            return None
        with self.lock:
            if command == "freefall_on":
                self.enabled = True
                return "Freefall mode is on."
            if command == "freefall_off":
                if not self.enabled:
                    return "Freefall is already off. Say “turn on Freefall” to start."
                self.enabled = False
                self.autonomous=False
                return "Freefall mode is off."
            if command == "freefall_status":
                return 'Freefall mode is on.' if self.enabled else 'Freefall mode is off.'
            if command == "freefall_clarify":
                return 'Say “turn on Freefall” or “turn off Freefall”.'
        return command

    def run(self, api, job, hub):
        from jarvis_freefall_plan import linearize,run_plan,semantic_route
        from jarvis_freefall_browser import browser_request
        from jarvis_freefall_tools import retry_request
        from jarvis_freefall_intent import resolve_continuation,continuation,demonstration
        history=getattr(job,'history',[])
        from jarvis_freefall_browser import youtube_mood_request
        mood_request=youtube_mood_request(job.text,history)
        if mood_request:
            if 'answer' in mood_request:return mood_request
            import copy
            mood_job=copy.copy(job)
            from urllib.parse import parse_qs,urlsplit
            query=parse_qs(urlsplit(mood_request['request']['url']).query)['search_query'][0]
            mood_job.text='open youtube and search for '+query
            if mood_request['request']['video']:mood_job.text+=' and play one'
            return self._run_single(api,mood_job,hub,intent='native')
        from jarvis_freefall_tools import direct_request
        previous=resolve_continuation(job.text,history) or retry_request(job.text,history)
        if previous:
            import copy
            job=copy.copy(job);job.text=previous
        elif continuation(job.text) and history:
            return {'status':'incomplete','answer':'Which action should I continue?'}
        if demonstration(job.text):
            # A capability demonstration is a fresh task, not a resumption of a
            # previous job application or another unrelated conversation.
            import copy
            job=copy.copy(job);job.history=[]
        from jarvis_freefall_tools import capability_question,mode_correction
        if capability_question(job.text) or mode_correction(job.text):
            return self._run_single(api,job,hub)
        if re.match(r'^\s*confirm\s+(?:delete|remove)\b',job.text,re.I):
            return direct_request(self,api,job,hub) or {'status':'incomplete','answer':'Specify the file or folder to delete.'}
        from jarvis_freefall_conversation import clean_lead
        phrase=clean_lead(job.text)
        how_question=bool(re.match(r'^how (?:do|can|should|would) i\b',phrase,re.I))
        non_action_chat=bool(
            re.match(r'^how (?:do|can|should|would) (?:i|you|we|someone|one)(?! get from )\b',phrase,re.I)
            or re.match(r'^how to\b',phrase,re.I)
            or re.match(r'^(?:can|could|would) you (?:tell me|explain|show me) how (?:to|i|you|we)\b',phrase,re.I)
            or re.match(r'^(?:explain|tell me) how (?:to|i|you|we)\b',phrase,re.I)
            or re.match(r'^explain (?:why|how|what|the\b)\b',phrase,re.I)
            or re.match(r'^if i (?:want(?:ed)?|need(?:ed)?) to\b.*\bhow (?:would|do|can|should) i\b',phrase,re.I)
            or re.match(r'^(?:why|what makes|explain why)\s+(?:is\s+)?(?:my\s+)?(?:battery|volume|audio|disk|storage|chrome|youtube|windows|computer|laptop|pc)\b',phrase,re.I)
            or re.match(r'^(?:do not|don\'?t|never|please don\'?t)\s+(?:open|launch|go to|navigate|search|play|watch|close|delete|remove|rename|create|make|write|give|show|run|execute|mute|unmute|turn|set|adjust|raise|lower|increase|decrease|change|send|reply|click|type|minimize|maximize)\b',phrase,re.I)
            or re.match(r'^stop\s+(?:opening|launching|deleting|removing|muting|closing|playing|changing|turning|running|sending|renaming)\b',phrase,re.I))
        from jarvis_freefall_browser import direct_maps_route
        if not non_action_chat and not how_question and direct_maps_route(job.text):
            return self._run_single(api,job,hub,intent='desktop')
        intent=semantic_route(api,job)
        from jarvis_freefall_browser import maps_navigation_request
        if non_action_chat:
            intent='chat'
        else:
            if intent in ('desktop','workspace') and (
                    re.match(r'^(?:delete|remove|rename)\s+(?:the\s+)?(?:file|folder|directory|[a-z]:\\)',phrase,re.I)
                    or re.match(r'^(?:create|make|write)\s+(?:a\s+)?(?:new\s+)?(?:text\s+)?file\s+(?:(?:called|named)\s+)?[^\s\\/:]+\s+(?:on|to)\s+(?:my|the)\s+desktop\b',phrase,re.I)):
                intent='native'
            if maps_navigation_request(job.text) and (intent in (None,'research','workspace') or (intent=='chat' and not how_question)):
                intent='desktop'
            if intent=='chat' and not how_question and browser_request(job.text):
                intent='native'
            coding=re.search(r'\b(?:write|create)\b.*\b(?:python|script|function)\b.*\b(?:run|test) it\b',job.text,re.I)
            multi_steps=([] if (coding or browser_request(job.text) or maps_navigation_request(job.text))
                         else linearize(job.text))
            if intent in (None,'native') and len(multi_steps)>1:
                def _run_plan_step(step_api,step_job,step_hub):
                    direct=direct_request(self,step_api,step_job,step_hub)
                    if direct is not None:return direct
                    return self._run_single(step_api,step_job,step_hub)
                return run_plan(self,api,job,hub,multi_steps,_run_plan_step)
            if intent in (None,'native','chat','research','workspace'):
                # Do not hijack workspace/code queries like "check why battery.py fails".
                is_code_file=bool(intent=='workspace' and re.search(r'\b[\w.-]+\.(?:py|js|ts|tsx|jsx|html|css|ps1|json|md|csv|yml|yaml|toml)\b',phrase,re.I))
                if not is_code_file:
                    direct=direct_request(self,api,job,hub)
                    if direct is not None:return direct
        if intent and intent!='native':
            return self._run_single(api,job,hub,intent=intent)
        return self._run_single(api,job,hub)

    def _run_single(self, api, job, hub, *, intent=None):
        from jarvis_inference import SharedModelAPI
        from jarvis_freefall_chat import route
        from jarvis_freefall_pointer import pointer_request
        from jarvis_freefall_browser import browser_request,maps_navigation_request,direct_maps_route,verify_maps_route
        from jarvis_freefall_tools import (tool_request,capability_question,capability_answer,retry_request,
                                           app_request,mode_correction)
        from jarvis_freefall_conversation import clean_lead
        phrase=clean_lead(job.text)
        history=getattr(job,'history',[]) or []
        from jarvis_phone import phone_capability_question, phone_capability_answer
        if phone_capability_question(job.text):
            return phone_capability_answer(self.state.parent)
        from jarvis_remote_alert import is_conversation_request, conversation_answer
        if is_conversation_request(job.text):
            return conversation_answer(self.state.parent)
        if isinstance(api,SharedModelAPI) and not getattr(api,'profile',{}).get('vision'):
            raise RuntimeError('Freefall requires the shared Qwen 4B vision server.')
        previous=retry_request(job.text,getattr(job,'history',[]))
        if previous:
            import copy
            job=copy.copy(job);job.text=previous
        elif mode_correction(job.text):
            return capability_answer(self.tool_options,self.allow_control,bool(self.tool_runner),self.autonomous)
        if capability_question(job.text):
            return capability_answer(self.tool_options,self.allow_control,bool(self.tool_runner),self.autonomous)
        pointer=pointer_request(job.text) if not intent else None
        browser=direct_maps_route(job.text) if intent!='chat' else None
        maps_navigation=intent!='chat' and not browser and maps_navigation_request(job.text)
        if not browser and not maps_navigation and intent!='chat':
            browser=browser_request(job.text)
        app=app_request(job.text) if not intent else None
        from jarvis_freefall_intent import desktop_intent
        route_name='agent' if intent=='desktop' else intent
        if not route_name:
            route_name='agent' if maps_navigation or desktop_intent(job.text) else tool_request(job.text) or route(job.text,getattr(job,'history',[]))
        from jarvis_freefall_tasks import trace_event
        trace_event(hub,job,'route',('browser_'+browser['followup'] if browser and browser.get('followup')
                    else 'browser' if browser else 'app' if app else 'pointer' if pointer else route_name))
        needs_desktop=bool(pointer or browser or app or (route_name=='agent' and not self.tool_runner))
        if needs_desktop:
            if not self.allow_control:
                return {'status':'incomplete','answer':'Desktop control is disabled in read-only mode.'}
            if self.desktop.lock.locked() and hasattr(hub,'progress'):
                hub.progress('phase',{'name':'Waiting for the desktop'})
            if not self.desktop.acquire(getattr(job,'cancel',threading.Event()),
                                        getattr(hub,'stop',threading.Event())):raise InterruptedError('Stopped')
        try:
            if app and not browser:
                from jarvis_freefall_tools import launch_app
                if hasattr(hub,'progress'):hub.progress('phase',{'name':'Opening '+app})
                return launch_app(app,job.cancel,self.popen)
            if browser:
                if hasattr(hub,'progress'):hub.progress('phase',{'name':'Opening the browser'})
                if getattr(job,'browser_opened',False):
                    result=self.browser.navigate(browser,job.cancel)
                else:result=self.browser.run({**browser,'reuse':True},job.cancel)
                if browser.get('route_places') and result.get('status')=='completed_unverified':
                    return verify_maps_route(browser,job.cancel)
                if browser.get('followup')=='chess_bot' and result.get('status')=='completed_unverified':
                    if job.cancel.wait(1) or hub.stop.is_set():raise InterruptedError('Stopped')
                    import copy
                    job=copy.copy(job)
                    job.text=('Start a game against the built-in computer on the open Chess.com page. '
                              'Play the game to completion. Use the existing tab and never enter a human game. '
                              'Report the result shown on the board.')
                    job.browser_opened=True
                    if hasattr(hub,'progress'):hub.progress('phase',{'name':'Playing against the chess bot'})
                    if self.tool_runner:
                        self.desktop.release();needs_desktop=False
                    return self._run_routed(api,job,hub,None,'agent')
                return result
            result=self._run_routed(api,job,hub,pointer,route_name,semantic=bool(intent))
            if maps_navigation and result.get('status') in ('completed','verified','completed_unverified') and not result.get('maps_verified'):
                return {'status':'incomplete','answer':'I could not independently confirm that Google Maps shows the requested route. Please check the starting point, destination, and route on the map.'}
            return result
        finally:
            if needs_desktop:self.desktop.release()

    def _run_routed(self,api,job,hub,pointer,route_name,*,semantic=False):
        from jarvis_inference import SharedModelAPI
        from jarvis_freefall_chat import answer,quick_answer
        if pointer:
            return self._run(api,job,hub,pointer=pointer)
        quick=quick_answer(job.text) if (not semantic or route_name=='chat') else None
        if quick is not None:return quick
        if route_name=='research' and not self.tool_runner:
            from jarvis_freefall_tools import research
            return research(api,job,hub,enabled=self.tool_options.get('web',False),answer=answer)
        if route_name=='research' and not self.tool_options.get('web',False):
            return {'status':'incomplete','answer':'Web search is disabled in this session.'}
        if route_name=='workspace' or (route_name in ('agent','research') and self.tool_runner):
            if not self.tool_runner:
                return {'status':'incomplete','answer':'Workspace tools are unavailable in this session.'}
            from jarvis_freefall_conversation import clean_lead
            phrase=clean_lead(job.text)
            if re.match(r'^(?:run|execute)\b',phrase,re.I) and not self.tool_options.get('commands'):
                return {'status':'incomplete','answer':'Command execution is disabled in this session.'}
            from jarvis_intent import requests_changes
            if requests_changes(phrase) and not self.tool_options.get('write'):
                return {'status':'incomplete','answer':'Workspace editing is disabled in this session.'}
            if self.workspace_lock.locked():hub.progress('phase',{'name':'Waiting for workspace tools'})
            while not self.workspace_lock.acquire(timeout=.1):
                if job.cancel.is_set() or hub.stop.is_set():raise InterruptedError('Stopped')
            try:
                if job.cancel.is_set() or hub.stop.is_set():raise InterruptedError('Stopped')
                return self.tool_runner(api,job,hub)
            finally:self.workspace_lock.release()
        if route_name in ('chat','screen'):
            # Simple conversation needs no screen capture or planner process.
            edge=screen_max_edge(None) if 'JARVIS_FREEFALL_MAX_EDGE' in os.environ else 640
            return answer(api,job,hub,screen=route_name=='screen',edge=edge)
        if isinstance(api,SharedModelAPI):
            from jarvis_freefall_model_proxy import shared_freefall_model
            with shared_freefall_model(api,job.cancel) as proxy:
                return self._run(proxy,job,hub)
        return self._run(api,job,hub)

    def _run(self, api, job, hub, *, pointer=None):
        from jarvis_freefall_conversation import clean_lead
        self.state.mkdir(parents=True, exist_ok=True)
        python = os.environ.get("JARVIS_FREEFALL_PYTHON", sys.executable)
        checkout = os.environ.get("JARVIS_FREEFALL_CHECKOUT", str(Path(__file__).resolve().parent / "vendor" / "freefall"))
        worker = Path(__file__).with_name("jarvis_freefall_worker.py")
        if not Path(python).is_file() or not (Path(checkout) / "src" / "freefall").is_dir():
            raise RuntimeError("Freefall Python or checkout is missing. Check the Freefall settings.")
        env = os.environ.copy()
        env.update(JARVIS_FREEFALL_CHECKOUT=checkout, JARVIS_FREEFALL_STATE=str(self.state),
                   PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        context=getattr(api,'profile',{}).get('settings',{}).get('--ctx-size','8192')
        from jarvis_chats import chat_messages
        history=chat_messages(getattr(job,'history',[]),min(int(context),4096),job.text)
        request = {"text":job.text, "port":api.port, "api_key":api.key,
                   "live":self.allow_control, "history":history,
                   "autonomous":self.autonomous,
                   "max_edge":planner_max_edge(job.text,context)}
        if pointer:request['pointer']=pointer
        rows = queue.Queue()
        replies = []
        summary = error = outcome = denied = execution_error = ""
        executed=False
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        started=time.monotonic()
        if hasattr(hub,'progress'):
            hub.progress('phase',{'name':'Moving the mouse' if pointer else 'Starting Freefall screen planner'})
        with (self.state / "worker-stderr.log").open("a", encoding="utf8") as log:
            proc = self.popen([python, "-B", "-u", str(worker)], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf8", env=env,
                creationflags=flags)
            def send(row):
                if proc.poll() is None:
                    try:
                        proc.stdin.write(json.dumps(row, ensure_ascii=True) + "\n")
                        proc.stdin.flush()
                    except (OSError, ValueError):
                        pass
            def read():
                try:
                    for line in proc.stdout:
                        try: rows.put(json.loads(line))
                        except ValueError: continue
                finally: rows.put(None)
            threading.Thread(target=read, name="jarvis-freefall-output", daemon=True).start()
            send(request)
            cancelled_at = None
            finished = False
            try:
                while True:
                    if job.cancel.is_set() or hub.stop.is_set():
                        if cancelled_at is None:
                            cancelled_at = time.monotonic()
                            send({"kind":"cancel"})
                        elif time.monotonic() - cancelled_at > 1:
                            break
                    try: row = rows.get(timeout=.1)
                    except queue.Empty: continue
                    if row is None:break
                    kind = row.get("kind")
                    if cancelled_at is not None:
                        if kind=="finished":finished=True;break
                        continue
                    if kind == "reply":
                        replies.append(str(row.get("text", "")))
                    elif kind == "summary":summary = str(row.get("text", ""))
                    elif kind == "error":error = str(row.get("text", "Freefall failed."))
                    elif kind == 'denied':denied=str(row.get('text','Action denied.'))[:300]
                    elif kind=='executed':executed=True;execution_error=denied=''
                    elif kind=='execution_error':execution_error=str(row.get('text','Action failed.'))[:300]
                    elif kind == "status":
                        message=str(row.get('text', 'Freefall working'))[:160]
                        if hasattr(hub, 'state'):hub.state(stage=message)
                        if hasattr(hub, 'progress'):
                            if message.startswith('Freefall reading the screen'):
                                hub.progress('phase', {'name':'Freefall reading the screen'})
                                hub.progress('model_start', {})
                            elif message == 'Freefall generating a response':
                                hub.progress('model_first_token', {})
                    elif kind == "metrics" and hasattr(hub, 'progress'):
                        hub.progress('model_metrics', row.get('data', {}))
                    elif kind == 'step' and hasattr(hub,'progress'):
                        phase=row.get('phase','monitoring');action=str(row.get('action','action'))[:60]
                        _performing={
                            'click':'Clicking on the screen','double':'Double-clicking on the screen',
                            'move':'Moving the mouse','drag':'Dragging on the screen',
                            'scroll':'Scrolling the page','type':'Typing text',
                            'press':'Pressing a key','hold':'Holding a key or button',
                            'release':'Releasing a key or button','open':'Opening an app or link',
                            'wait':'Waiting for the screen to settle','done':'Finishing up',
                            'screenshot':'Taking a screenshot',
                        }
                        _monitoring={
                            'click':'Checking the screen after clicking','double':'Checking the screen after double-clicking',
                            'move':'Checking the screen after moving the mouse','drag':'Checking the screen after dragging',
                            'scroll':'Checking the screen after scrolling','type':'Checking the screen after typing',
                            'press':'Checking the screen after pressing a key','hold':'Checking the screen after holding',
                            'release':'Checking the screen after releasing','open':'Checking the screen after opening',
                            'wait':'Checking the screen','done':'Verifying the result',
                            'screenshot':'Checking the screenshot',
                        }
                        default_label=(_performing.get(action,'Working on '+action.replace('_',' '))
                                       if phase=='performing'
                                       else _monitoring.get(action,'Checking screen after '+action.replace('_',' ')))
                        label=str(row.get('text') or default_label)[:80]
                        hub.progress('phase',{'name':label})
                        from jarvis_freefall_tasks import trace_event
                        trace_event(hub,job,phase,action)
                    elif kind == "outcome":outcome = str(row.get("status", ""))
                    elif kind == "confirm":
                        allowed = hub.approve_freefall("Freefall", "screen action",
                            {"action":row.get("text", ""), "reason":row.get("reason", "")}, job.cancel)
                        send({"kind":"confirm", "id":row.get("id"), "approved":allowed})
                    elif kind == "finished":finished=True;break
            finally:
                if proc.poll() is None:
                    if not finished:send({"kind":"cancel"})
                    try:proc.wait(timeout=1 if job.cancel.is_set() else 5)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
                        try:proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait()
                proc.stdin.close()
                proc.stdout.close()
        answer = "\n\n".join(replies).strip() or summary
        from jarvis_freefall_tasks import trace_event
        trace_event(hub,job,'planner_outcome',outcome or 'no_outcome')
        # The planner can repeat a denial as its final answer after calling done.
        if denied and (not executed or re.fullmatch(r'(?:hold\s+)?denied[.!]?',answer,re.I)):outcome='denied'
        if execution_error and outcome=='done':outcome='failed';error=execution_error
        if pointer or denied:
            record={'time':datetime.now(timezone.utc).isoformat(),
                    'kind':pointer.get('kind') if pointer else 'planner',
                    'status':'interrupted' if cancelled_at is not None else outcome or 'failed',
                    'seconds':round(time.monotonic()-started,3)}
            if error or denied:record['reason']=(error or denied)[:300]
            elif pointer and replies and outcome=='stopped':record['reason']=replies[-1][:300]
            try:
                with (self.state/'action-events.jsonl').open('a',encoding='utf8') as log:
                    log.write(json.dumps(record,ensure_ascii=True)+'\n')
            except OSError:pass
        if job.cancel.is_set() or cancelled_at is not None:
            return {"status":"interrupted", "answer":"Freefall stopped."}
        if (not pointer and outcome=='done' and not executed and re.match(
                r'^(?:open|launch|start|click|double.?click|move|drag|type|press|scroll|close|navigate|switch)\b',
                clean_lead(job.text),re.I)):
            return {'status':'incomplete','answer':'No desktop action was executed. '+(error or denied or
                    'Try naming the app, page or target more clearly.')}
        if outcome not in ('done','asked') and (error or denied):
            answer=error or 'Freefall could not complete the action. '+denied
        elif outcome not in ('done','asked'):
            reason={
                'timeout':'Freefall reached the screen-planning time limit before finishing.',
                'max_turns':'Freefall reached the screen-planning step limit before finishing.',
                'stuck':'Freefall could not make further progress on the screen.',
                'unverified':'Freefall could not verify that the action completed.',
                'stopped':'Freefall stopped before finishing.',
                'error':'The Freefall screen planner failed before finishing.',
                'failed':'The Freefall screen planner failed before finishing.',
            }.get(outcome,'The Freefall worker exited without reporting a result.')
            answer=reason+(' '+answer if answer else '')
        if not answer:
            if outcome=='done' and executed:
                return {'status':'completed','answer':'Done.'}
            return {'status':'incomplete','answer':
                    'Freefall finished without providing an answer.'}
        status = "completed" if outcome in ("done", "asked") else "incomplete"
        return {"status":status, "answer":answer}
