"""Run explicit instructions in order and record their observed results."""
import copy
import json
import re

from jarvis_freefall_conversation import clean_lead
from jarvis_freefall_tasks import trace_event


def semantic_route(api, job):
    """Choose a handler without letting model output become an executable instruction."""
    from jarvis_inference import SharedModelAPI
    if not callable(getattr(api, 'request', None)):
        return None
    history = getattr(job, 'history', []) or []
    context = [str(row)[:450] for row in history[-3:]]
    prompt = (
        'Classify the latest user request into exactly one label: '
        'native, desktop, workspace, research, screen, or chat.\n'
        '- native: a single built-in command: open/launch one app, website, or settings page ("Open Notepad", "Fire up Spotify", "Open gmail", "Bring up google docs", "Open wifi settings"), '
        'simple arithmetic ("Calculate 17*23", "Start Calculator and compute 45*19", "What is 1250 + 375?"), '
        'system status or controls (battery level, disk space, volume, "make it a bit quieter", "turn off the sound", mute, minimize windows, list open windows, tray icons), '
        'direct single-path file commands ("Find the 5 largest files in <path>", "Rename <path> to <name>", "Delete the folder <path>", "Create a file hello.txt on my desktop"), '
        'searching on one named site ("open reddit and search for keyboards", "search github for llama.cpp", "go to wikipedia and look up X", "search YouTube for X", "open youtube and find me music"), '
        'playing one YouTube video, playing chess against a bot/computer, or Google Maps open/place search/directions.\n'
        '- desktop: multi-step or interactive GUI/browser automation: typing into an app, interacting inside Google Docs/Sheets/Drive/Gmail/Calendar (e.g. "open gmail and reply", "open google docs and type..."), '
        'YouTube actions beyond playing one result (like/comment/subscribe), complex Maps routes (via/avoid tolls/avoid highways/multiple stops), '
        'closing/maximizing/clicking UI controls, or requests referring to earlier UI items.\n'
        '- workspace: coding, git, unit tests, running local scripts ("run my script hello.py"), reading/summarizing/searching/counting lines/editing local project files or CSV/data files ("check how many lines are in jarvis.py", "summarize the columns in report.csv", "search my workspace for api_key"), or organizing/moving local files by type ("organize my downloads folder by file type", "move all pdf files...").\n'
        '- research: looking up current/live facts online (weather, news, sports scores, stock/crypto prices, product recommendations, release notes) '
        'or general web searches NOT naming a single site like YouTube/Reddit/Amazon/Wikipedia/GitHub/Google Maps.\n'
        '- screen: describing or reading what is currently visible on the user\'s screen or active window.\n'
        '- chat: conversation, advice, time/date questions ("what time is it?"), timeless general-knowledge facts ("What is the capital of Australia?"), '
        'explanations ("Why is..."), recipes, math word problems, translations, haikus/jokes, '
        'prohibitions/negations ("do not open youtube", "never search youtube", "never open chrome", "do not delete my files"), '
        'and any "how do I / how to / how would I / can you tell me how / if I wanted to" or hypothetical questions (even if they mention apps, volume, battery, or websites).\n'
        'If a native shortcut would only complete part of a multi-step task (e.g. "Calculate 2+3 and enter it in the doc"), choose desktop.\n'
        'Examples:\n'
        '"open gmail" -> native\n'
        '"bring up google docs" -> native\n'
        '"open stack overflow and search for asyncio" -> native\n'
        '"make it a bit quieter" -> native\n'
        '"what is 1250 + 375?" -> native\n'
        '"open chess.com and play against the computer" -> native\n'
        '"play chess against a bot" -> native\n'
        '"open google maps and search for coffee shops" -> native\n'
        '"directions to CN Tower" -> native\n'
        '"open gmail and reply to Alex" -> desktop\n'
        '"run my script hello.py" -> workspace\n'
        '"check how many lines are in jarvis.py" -> workspace\n'
        '"summarize the columns in report.csv" -> workspace\n'
        '"organize the files in my downloads folder by file type" -> workspace\n'
        '"move all pdf files into a pdfs subfolder" -> workspace\n'
        '"rename C:\\tmp\\a.txt to b.txt" -> native\n'
        '"create a file notes.txt on my desktop saying hi" -> native\n'
        '"do not open youtube" -> chat\n'
        '"never search youtube" -> chat\n'
        '"can you tell me how to set volume to 50" -> chat\n'
        '"what time is it?" -> chat\n'
        '"what is the capital of France?" -> chat\n'
        '"what is the weather in Toronto right now?" -> research\n'
        '"check git status" -> workspace\n'
        'Return only the single lowercase label.'
    )
    payload = {
        'model': 'local-agent', 'temperature': 0, 'max_tokens': 12,
        'chat_template_kwargs': {'enable_thinking': False},
        'messages': [{'role': 'system', 'content': prompt},
                     {'role': 'user', 'content': json.dumps(
                         {'history': context, 'request': job.text}, ensure_ascii=False)}],
    }
    try:
        if isinstance(api, SharedModelAPI):
            with api.inference(30, job.cancel) as timeout:
                result = api.api.request('/v1/chat/completions', payload, timeout=timeout)
        else:
            result = api.request('/v1/chat/completions', payload, timeout=30)
        if job.cancel.is_set():
            raise InterruptedError('Stopped')
        label = result['choices'][0]['message']['content'].strip().lower()
    except InterruptedError:
        raise
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None
    return label if label in {'native', 'desktop', 'workspace', 'research', 'screen', 'chat'} else None

_VERB = (r'open|go to|go on|navigate to|launch|play|search|research|look up|find|read|'
         r'check|inspect|click|type|press|scroll|run|execute|test|create|write|'
         r'edit|fix|save|send|reply|close|switch|select|move|download|fill|submit|copy|organize|focus|toggle|expand|collapse|upload|maximize|minimize|restore|schedule|reschedule|book|export|import|'
         r'mute|unmute|turn|set|adjust|raise|lower|increase|decrease|rename|delete|remove|get|show|tell me|calculate|compute')
_SEPARATOR = re.compile(
    r'\s+(?:and then|after that|then|also|and)\s+(?:(?:like|um|uh|please|just)\s+)*(?=(?:'+_VERB+r')\b)', re.I)


def linearize(text):
    """Split explicit action clauses while leaving ordinary conjunctions intact."""
    phrase=clean_lead(text).strip()
    if not re.match(r'^(?:please\s+)?(?:'+_VERB+r')\b',phrase,re.I):return [text]
    # Keep single-handler paired system shortcuts intact.
    if re.fullmatch(r'(?:open|launch|start)\s+(?:the\s+)?calculator\s+and\s+(?:compute|calculate)\s+.+',phrase,re.I):
        return [text]
    if re.fullmatch(r'minimize\s+(?:everything|all(?:\s+windows)?)\s+(?:and\s+(?:then\s+)?|then\s+)restore(?:\s+(?:it|them|everything|all(?:\s+windows)?))?[?.!]*',phrase,re.I):
        return [text]
    if re.fullmatch(r'(?:check|show|get|tell me)\s+(?:my\s+)?battery(?:\s+level)?\s+and\s+(?:free\s+)?disk\s+space(?:\s+on\s+[a-z]:)?[?.!]*',phrase,re.I):
        return [text]
    # Do not split an instruction embedded in a quoted literal (text to type,
    # a filename, or a search query). Contractions are not quote boundaries.
    quoted=[m.span() for m in re.finditer(r'"[^"\n]*"|(?<!\w)\'[^\'\n]*\'(?!\w)',phrase)]
    parts=[];start=0
    for separator in _SEPARATOR.finditer(phrase):
        if any(lo<=separator.start()<hi for lo,hi in quoted):continue
        parts.append(phrase[start:separator.start()].strip(' ,.'));start=separator.end()
    parts.append(phrase[start:].strip(' ,.'))
    parts=[p for p in parts if p]
    # A vague follow-up such as "play around with it" is a goal modifier,
    # not a separate task that should lose the app context.
    combined=[]
    for part in parts:
        if combined and re.fullmatch(r'(?:please\s+)?(?:play|mess) around with (?:it|that|this)(?:\s+a (?:bit|little))?',part,re.I):
            combined[-1]+=' and '+part
        else:combined.append(part)
    parts=combined
    return parts if len(parts)>1 else [text]


def run_plan(mode,api,job,hub,steps,run_step):
    """Run one step at a time and stop if a step reports failure."""
    results=[]
    history=list(getattr(job,'history',[]) or [])
    browser_opened=False
    unverified=False
    for index,step in enumerate(steps,1):
        if job.cancel.is_set() or hub.stop.is_set():raise InterruptedError('Stopped')
        label=f'{index}/{len(steps)}'
        for phase in ('understanding','acknowledged','performing'):
            trace_event(hub,job,phase,label)
            if hasattr(hub,'progress'):
                hub.progress('phase',{'name':{'understanding':'Understanding','acknowledged':'Ready for',
                    'performing':'Performing'}[phase]+' step '+label})
        current=copy.copy(job)
        current.text=step
        current.history=list(history)
        current.browser_opened=browser_opened
        result=run_step(api,current,hub)
        trace_event(hub,job,'monitoring',label)
        if hasattr(hub,'progress'):hub.progress('phase',{'name':'Checking step '+label})
        answer=str(result.get('answer','')).strip()
        results.append(answer)
        if result.get('status') not in ('completed','verified','completed_unverified'):
            return {**result,'answer':'\n'.join(x for x in results if x)}
        unverified=unverified or result.get('status')=='completed_unverified'
        from jarvis_freefall_browser import browser_request
        if browser_request(step):browser_opened=True
        history.append({'request':step,'answer':answer,'status':result.get('status')})
        trace_event(hub,job,'step_completed',label)
    return {**result,'status':'completed_unverified' if unverified else result['status'],
            'answer':'\n'.join(x for x in results if x)}
