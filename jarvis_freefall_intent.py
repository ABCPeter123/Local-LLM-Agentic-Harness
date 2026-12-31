"""Resolve Freefall action intent without spending a separate model turn."""
import re
from jarvis_freefall_conversation import clean_lead

_DEMO=re.compile(r'\b(?:demonstrate|show(?: me)?|try out|test|prove)\b.*\b(?:capabilities|abilities|what you can do|what you.re capable of|your tools)\b',re.I)
_CONTINUE=re.compile(r'^(?:yes|yeah|yep|sure|ok(?:ay)?|go ahead|continue|keep going|try again|(?:just\s+)?(?:fucking\s+)?(?:do|run|execute|finish|complete)\s+(?:it|that|this|the (?:task|request|whole thing))|retry (?:the |my )?(?:last|previous) (?:prompt|task|request))(?:[,.!\s]+(?:stop asking.*|without asking.*|already|now|please))*[.!?\s]*$',re.I)
_DESKTOP=re.compile(r'\b(?:screen|desktop|windows?|browser|chrome|edge|tabs?|mouse|cursor|keyboard|button|form|application page|google\s+maps?|on my google|on my laptop|on my computer|on the page|on this page)\b',re.I)
_ACT=re.compile(r'^(?:open|launch|navigate|go to|go on|click|double.?click|right.?click|scroll|drag|press|type|fill|select|switch|close|focus|move|toggle|expand|collapse|maximize|minimize|restore|play|submit|enter|show me|bring up|pull up|take me|get me)\b',re.I)
_PROMISE=re.compile(r'\b(?:would you like|shall i|should i|can i proceed|let me know|i (?:can|will|am going to)|let.s begin|i am now)\b',re.I)

def demonstration(text):
    return bool(_DEMO.search(clean_lead(text)))

def continuation(text):
    return bool(_CONTINUE.fullmatch(clean_lead(text).strip()))

def desktop_intent(text):
    phrase=clean_lead(text)
    if demonstration(phrase):return True
    if re.match(r'^(?:how (?:do|can|should|would) i|how does|why|what is a|explain|teach me)\b',phrase,re.I):return False
    if re.match(r'^(?:click|double.?click|right.?click|scroll|drag|press|type|fill|focus|toggle|expand|collapse|maximize|minimize|restore|bring up|pull up|take me to)\b',phrase,re.I):return True
    if _DESKTOP.search(phrase):
        # Pure informational questions still use the read-only screen route.
        from jarvis_freefall_browser import maps_navigation_request
        if maps_navigation_request(phrase):
            return True
        return bool(_ACT.search(phrase) or re.search(r'\b(?:fill|enter|click|select|open|navigate|switch|type|apply|submit)\b',phrase,re.I))
    if named_destination(phrase) and re.search(r'\b(?:and(?: then)?|then|after that)\s+(?:plot|direct|guide|take|click|play|type|enter|scroll|select|fill|submit|drag|toggle|expand|collapse|press|search|find|get|check|navigate)\b',phrase,re.I):
        return True
    return bool(_ACT.search(phrase) and re.search(r'\b(?:it|that|this|there|the first|the second|the next)\b',phrase,re.I))

def resolve_continuation(text,history):
    """Recover the latest unresolved explicit goal, not a model-invented subtask."""
    if not continuation(text) or not history:return None
    latest=history[-1]
    if latest.get('status') not in ('incomplete','failed','interrupted','completed_unverified') and not _PROMISE.search(str(latest.get('answer',''))):
        return None
    for turn in reversed(list(history)[-6:]):
        request=str(turn.get('request','')).strip()
        if not request or continuation(request):continue
        # Never replay a completed concrete mutation on a bare affirmative.
        if turn.get('status') in ('completed','verified','completed_unverified') and not demonstration(request):
            if not _PROMISE.search(str(turn.get('answer',''))):return None
        from jarvis_freefall_chat import route
        if demonstration(request) or desktop_intent(request) or route(request)=='agent':
            return request
        return None
    return None

def detailed(text):
    return bool(re.search(r'\b(?:in detail|detailed|comprehensive|step.by.step|thoroughly|explain fully|long answer)\b',text,re.I))


def named_destination(text):
    """Extract an explicit named destination, never a generic page or personal file."""
    phrase=clean_lead(text)
    match=re.match(r'^(?:open|launch|go to|go on|navigate to)\s+(.+?)(?=\s+(?:and|then|after that)\b|$)',phrase,re.I)
    if not match:return ''
    name=match[1].strip(' .!?')
    name=re.sub(r'\s+(?:in|using|on) (?:my |the )?(?:browser|chrome|google chrome|edge|firefox)$','',name,flags=re.I)
    name=re.sub(r'^(?:my|the)\s+','',name,flags=re.I)
    if (not 2<=len(name)<=70 or re.search(r'\b(?:my|this|that|current|the|a|an|file|folder|document|application|page|browser|tab|window|google search)\b',name,re.I)
            or re.search(r'[\\/@]',name)):return ''
    return name


def destination_matches(name,title):
    """A search-engine results page is not the named destination itself."""
    if not name or not title:return False
    if re.search(r'\b(?:google search|bing search|search results)\b',title,re.I) and not re.search(r'\bsearch\b',name,re.I):return False
    normalize=lambda s:' '.join(re.findall(r'[a-z0-9]+',s.casefold()))
    target=normalize(name);current=normalize(title)
    return bool(target and (' '+target+' ') in (' '+current+' '))
