"""Run explicit instructions in order and record their observed results."""
import copy
import re

from jarvis_freefall_conversation import clean_lead
from jarvis_freefall_tasks import trace_event

_VERB = (r'open|go to|go on|navigate to|launch|play|search|research|look up|find|read|'
         r'check|inspect|click|type|press|scroll|run|execute|test|create|write|'
         r'edit|fix|save|send|reply|close|switch|select|move|download|fill|submit|copy|organize|focus|toggle|expand|collapse|upload|maximize|minimize|restore|schedule|reschedule|book|export|import')
_SEPARATOR = re.compile(
    r'\s+(?:and then|after that|then|also|and)\s+(?:(?:like|um|uh|please|just)\s+)*(?=(?:'+_VERB+r')\b)', re.I)


def linearize(text):
    """Split explicit action clauses while leaving ordinary conjunctions intact."""
    phrase=clean_lead(text).strip()
    if not re.match(r'^(?:please\s+)?(?:'+_VERB+r')\b',phrase,re.I):return [text]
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
