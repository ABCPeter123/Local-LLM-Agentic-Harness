"""Open explicit website requests once using the user's browser profile."""
import re
import queue
import os
from pathlib import Path
import subprocess
import time
import threading
import urllib.parse
import urllib.request
import webbrowser

from jarvis_freefall_conversation import clean_lead
from jarvis_knowledge import KNOWN_URLS, SITE_SEARCH_PATTERNS, site_search_url

SITES={**KNOWN_URLS}

_CURRENT_LOCATION=re.compile(r'^(?:my\s+)?(?:current\s+location|present\s+location|location|here|me)$',re.I)
_PERSONAL_PLACE=re.compile(r'^(?:(?:my|the)\s+)?(?:home|house|work|workplace|office|place|apartment|condo|dorm|school)$',re.I)


def maps_navigation_request(text):
    """Keep navigation goals together for the agent to interpret and verify."""
    if direct_maps_route(text):return True
    phrase=clean_lead(text)
    if re.match(r'^(?:how (?:do|can|should|would) i|how does|why|what is|explain|teach me)\b',phrase,re.I):
        return False
    if (re.search(r'\bgoogle\s+maps?\b',phrase,re.I) and
            re.search(r'\b(?:directions?|direct|navigate|route|guide|commute|take|get|drive|walk|way|bike|transit|ride)\b',phrase,re.I)):
        return True
    return bool(re.search(
        r'\b(?:(?:get|give|find|show)\s+(?:me\s+)?(?:(?:the|a)\s+)?(?:(?:walking|driving|transit|biking|cycling)\s+)?directions?\s+(?:from\s+.+?\s+)?to\s+\S+'
        r'|(?:(?:walking|driving|transit|biking|cycling)\s+)?directions?\s+from\s+.+?\s+to\s+\S+)',
        phrase,re.I))


def _maps_dir_url(destination,origin=''):
    params={'api':'1'}
    origin=origin.strip(' .!?')
    if origin and not _CURRENT_LOCATION.fullmatch(origin):
        if _PERSONAL_PLACE.fullmatch(origin) and origin.lower() not in ("home","work"):return None
        params['origin']=origin
    params['destination']=destination
    return 'https://www.google.com/maps/dir/?'+urllib.parse.urlencode(params)


def maps_dir_url_error(url):
    """Detect the Google Maps /maps/dir/<place> bug that fills origin instead of destination."""
    parsed=urllib.parse.urlsplit(str(url or ''))
    host=(parsed.hostname or '').lower()
    if not re.search(r'(?:^|\.)(?:google\.[a-z.]+|maps\.google\.[a-z.]+)$',host):
        return ''
    path=parsed.path or ''
    if not re.match(r'^/maps/dir/',path,re.I):
        return ''
    params=urllib.parse.parse_qs(parsed.query)
    if params.get('destination'):
        return ''
    if params.get('origin') and not params.get('destination'):
        place=params['origin'][0]
        return (
            'Google Maps URL sets origin without destination, leaving the ending point empty. '
            f'To set "{place}" as the destination (defaulting start to current location), '
            'use https://www.google.com/maps/dir/?api=1&destination='
            +urllib.parse.quote_plus(place)
            +' (add &origin=<URL_ENCODED> only if the user gave a starting point).'
        )
    tail=path[len('/maps/dir/'):]
    if not tail or tail.startswith('/'):
        return ''
    segments=[seg for seg in tail.split('/') if seg and not seg.startswith('@') and not seg.startswith('data=')]
    if len(segments)==1:
        place=urllib.parse.unquote_plus(segments[0])
        return (
            'Google Maps /maps/dir/<place> puts the address in the STARTING point (origin) '
            'and leaves the ending point (destination) empty. '
            f'To set "{place}" as the destination (defaulting start to current location), '
            'use https://www.google.com/maps/dir/?api=1&destination='
            +urllib.parse.quote_plus(place)
            +' (add &origin=<URL_ENCODED> only if the user gave a starting point).'
        )
    return ''


def _normalize_maps_phrase(text):
    """Normalize common speech/typing mistakes in Maps direction queries."""
    phrase=re.sub(r'\s+(?:please|right now|for me)$','',clean_lead(text).strip(' .!?'),flags=re.I)
    phrase=re.sub(r'\bdirectfrom\b','direct from',phrase,flags=re.I)
    phrase=re.sub(r'\bgogle\s+maps?\b','google maps',phrase,flags=re.I)
    phrase=re.sub(r'\b(?:dirctions|directons|direcitons)\b','directions',phrase,flags=re.I)
    phrase=re.sub(r'\b((?:take|direct|route|guide|drive|walk|bike|directions?)(?:\s+me)?)\s+form\b',r'\1 from',phrase,flags=re.I)
    phrase=re.sub(r'\b(?:streeet|streat)\b','street',phrase,flags=re.I)
    phrase=re.sub(r'\btornto\b','toronto',phrase,flags=re.I)
    phrase=re.sub(r'\bavenu\b','avenue',phrase,flags=re.I)
    return phrase


_COMPLEX_ROUTE_MOD=re.compile(
    r'\b(?:then|via|avoid\w*|without|stop at|detour|except|no\s+(?:tolls?|highways?|ferries?)|'
    r'and\s+(?:open|tell|show|send|find|book|avoid\w*)|to)\b|[;!?]',re.I)


def direct_maps_route(text):
    """Only shortcut complete requests with unambiguous endpoints."""
    raw_phrase=_normalize_maps_phrase(text)
    if re.match(r'^(?:how (?:do|can|should|would) i(?! get from )|how does|why|what is|explain|teach me)\b',raw_phrase,re.I):
        return None
    if re.search(r'\b(?:not|never|don\'?t|except|delete|send|install|download|via|avoid\w*|without|detour|no\s+(?:tolls?|highways?|ferries?))\b',raw_phrase,re.I):
        return None
    mode_phrase=raw_phrase
    trailing_mode=''
    tm=re.search(r'\s+(on foot|by (?:car|bike|bicycle|cycling|transit|bus|train|subway))\s*$',mode_phrase,re.I)
    if tm:
        trailing_mode=tm[1].lower()
        mode_phrase=mode_phrase[:tm.start()].strip(' .!?')
    named=re.fullmatch(
        r'(?:(?:(?:open|go to|go on|launch)\s+|on\s+|use\s+)?(?:my\s+|the\s+)?google\s+maps?(?:\s+and|\s+to|\s*:)?\s+)?'
        r'(?:(?:get|give|find|show|plot)\s+(?:me\s+)?(?:(?:the|a)\s+)?(?:(?:walking|driving|transit|biking|cycling)\s+)?(?:directions?|route)'
        r'|(?:(?:walking|driving|transit|biking|cycling)\s+)?(?:directions?|route)'
        r'|direct|guide|navigate|route|take|drive|walk|bike|how do i get|set\s*up(?:\s+(?:the\s+)?(?:route|directions))?)'
        r'(?:\s+me)?(?:\s+on\s+google\s+maps?)?\s+from\s+(.+?)\s+to\s+(.+)',
        mode_phrase,re.I)
    reversed_match=False
    if not named:
        named=re.fullmatch(
            r'(?:(?:(?:open|go to|go on|launch)\s+|on\s+|use\s+)?(?:my\s+|the\s+)?google\s+maps?(?:\s+and|\s+to|\s*:)?\s+)?'
            r'(?:(?:get|give|find|show|plot)\s+(?:me\s+)?(?:(?:the|a)\s+)?(?:(?:walking|driving|transit|biking|cycling)\s+)?(?:directions?|route)'
            r'|(?:(?:walking|driving|transit|biking|cycling)\s+)?(?:directions?|route)|navigate|direct|take\s+me)'
            r'(?:\s+on\s+google\s+maps?)?\s+to\s+(.+?)\s+from\s+(.+)',
            mode_phrase,re.I)
        if named:reversed_match=True
    if not named:
        named=re.fullmatch(r'(?:from\s+)?((?:my\s+)?(?:home|work))\s+to\s+(\d+\s+.+)',mode_phrase,re.I)
    if not named:return None
    command=mode_phrase[:named.start(1)]
    if reversed_match:
        destination=named[1].strip(' .!?')
        origin=named[2].strip(' .!?')
    else:
        origin=named[1].strip(' .!?')
        destination=re.sub(r'\s+(?:on|in|using)\s+(?:my\s+)?google\s+maps?$','',named[2],flags=re.I).strip(' .!?')
    places=[]
    for place in (origin,destination):
        saved=re.fullmatch(r'(?:(?:my|the)\s+)?(home|work)',place,re.I)
        if saved:
            place=saved[1].lower()
        elif not place or _CURRENT_LOCATION.fullmatch(place) or _PERSONAL_PLACE.fullmatch(place):
            return None
        elif _COMPLEX_ROUTE_MOD.search(place):
            return None
        elif place.isdigit():
            return None
        elif re.match(r'^\d+\s+',place):
            place=re.sub(r'\bavenu\b','avenue',place,flags=re.I)
            place=re.sub(r'\s+in\s+([^,]+)$',r', \1',place,flags=re.I)
        places.append(place)
    origin,destination=places
    if origin.casefold()==destination.casefold():return None
    url=_maps_dir_url(destination,origin)
    if not url:return None
    modes={'drive':'driving','driving':'driving','walk':'walking','walking':'walking',
           'bike':'bicycling','biking':'bicycling','cycling':'bicycling','transit':'transit',
           'on foot':'walking','by car':'driving','by bike':'bicycling','by bicycle':'bicycling',
           'by cycling':'bicycling','by transit':'transit','by bus':'transit','by train':'transit','by subway':'transit'}
    mode=re.search(r'\b(?:drive|driving|walk|walking|bike|biking|cycling|transit)\b',command,re.I)
    travel=modes[mode[0].lower()] if mode else modes.get(trailing_mode,'')
    if travel:
        url+='&travelmode='+travel
    return {'url':url,'video':False,'route_places':(origin,destination)}


def verify_maps_route(request,cancel):
    import jarvis_desktop
    origin,destination=request['route_places']
    answer=f'Requested directions from {origin} to {destination} in Google Maps.'
    for delay in (1,2,3):
        if cancel.wait(delay):return {'status':'cancelled','answer':'Stopped.'}
        try:
            controls=[]
            offset=0
            for _ in range(10):
                view=jarvis_desktop.semantic('query',{'scope':'content','limit':50,'offset':offset},cancel)
                if 'google maps' not in view.get('window','').lower():break
                controls.extend(view.get('controls',[]))
                next_offset=view.get('next_offset')
                if not isinstance(next_offset,int) or next_offset<=offset:break
                offset=next_offset
        except (ValueError,RuntimeError):
            continue
        except (OSError,subprocess.TimeoutExpired):
            break
        if 'google maps' not in view.get('window','').lower():continue
        def normalize(value):
            value=re.sub(r'\s+',' ',str(value or '').strip().casefold())
            value=re.sub(r'\s*[,;]\s*',' ',value).strip()
            return re.sub(r'\bave\.?(?= |$)','avenue',value)
        def matches_field(role,place):
            wanted=normalize(place)
            is_personal=bool(_PERSONAL_PLACE.fullmatch(place.strip()))
            for row in controls:
                if row.get('type','').lower() not in ('edit','combobox'):continue
                name=normalize(row.get('name',''))
                value=normalize(row.get('value',''))
                value_matches=(value==wanted) or (not is_personal and len(wanted)>=3 and value.startswith(wanted+' '))
                if name==normalize(f'{role} {place}') and (not value or value_matches):return True
                if name in (normalize(role),normalize('choose '+role)) and value_matches:return True
            return False
        if not (matches_field('starting point',origin) and matches_field('destination',destination)):continue
        summary=[]
        for row in controls:
            label=str(row.get('name','') or '')+' '+str(row.get('value','') or '')
            if (re.search(r'\b\d+\s*(?:min(?:ute)?s?|hours?|hr)\b',label,re.I)
                    and re.search(r'\b(?:km|mi|miles?)\b',label,re.I)):
                summary.append(label.strip())
        if summary:
            return {'status':'completed','answer':f'Google Maps shows a route from {origin} to {destination}. {summary[0]}'}
    return {'status':'completed_unverified','answer':answer+' I could not confirm a displayed route.'}


def google_maps_request(phrase):
    """Build a direct Google Maps URL for open, search, or navigation requests."""
    phrase=re.sub(r'\bgogle\s+maps?\b','google maps',phrase,flags=re.I)
    if re.search(r'\b(?:not|never|don.t|except|delete|send|install|download|via|avoid\w*|without|detour|no\s+(?:tolls?|highways?|ferries?))\b',phrase,re.I):return None
    if re.match(r'^(?:how (?:do|can|should|would) i|how does|why|what is|explain|teach me)\b',phrase,re.I):return None
    # Strip trailing filler like "please" / "right now".
    cleaned=re.sub(r'\s+(?:right now|now|for me)$','',phrase).strip(' .!?')
    has_maps=bool(re.search(r'\bgoogle\s+maps?\b',cleaned))
    if not has_maps:
        # Allow unambiguous standalone directions/navigation to a non-personal destination.
        bare=re.fullmatch(
            r'(?:(?:get|give|find|show|plot)\s+(?:me\s+)?(?:(?:the|a)\s+)?(?:(?:walking|driving|transit|biking|cycling)\s+)?directions?'
            r'|(?:(?:walking|driving|transit|biking|cycling)\s+)?directions?|navigate)(?:\s+me)?'
            r'(?:\s+from\s+(.+?))?\s+to\s+(.+)',cleaned,re.I)
        if not bare:return None
        origin=(bare[1] or '').strip(' .!?')
        dest=(bare[2] or '').strip(' .!?')
        if not origin:
            tail=re.match(r'^(.+?)\s+from\s+(.+?)$',dest)
            if tail:
                dest,origin=tail[1].strip(' .!?'),tail[2].strip(' .!?')
        if not dest or _PERSONAL_PLACE.fullmatch(dest) or _CURRENT_LOCATION.fullmatch(dest):return None
        from jarvis_freefall_plan import _SEPARATOR
        for endpoint in (dest, origin):
            if _COMPLEX_ROUTE_MOD.search(endpoint) or _SEPARATOR.search(endpoint):
                return None
            if re.search(r'\b(?:and|also|after that)\s+(?:please\s+)?(?:mute|unmute|turn|change|set|adjust|raise|lower|increase|decrease|remove)\b',endpoint,re.I):
                return None
        if re.search(r'\b(?:the|my|this|that)\s+(?:file|folder|tab|page|window|app|website|repo|code)\b',dest,re.I):return None
        url=_maps_dir_url(dest,origin)
        return {'url':url,'video':False} if url else None
    if re.fullmatch(r'(?:open|go to|go on|navigate to|launch)\s+(?:my\s+|the\s+)?google\s+maps?',cleaned):
        return {'url':SITES['google maps'],'video':False}
    # Directions / navigation: "open/go on my google maps and navigate/direct/directions/route [from X] to Y"
    m=re.fullmatch(
        r'(?:open|go to|go on|navigate to|launch)\s+(?:my\s+|the\s+)?google\s+maps?'
        r'(?:\s+and\s+(?:(?:navigate|direct|guide|take|get(?:\s+me)?\s+directions?|give(?:\s+me)?\s+directions?|'
        r'set (?:a )?directions?|plot (?:the |a )?directions?|'
        r'show (?:me )?(?:how to get|the directions?|directions?|the route|route)|'
        r'find (?:the )?(?:directions?|route)|route|directions?)(?:\s+me)?))?'
        r'(?:\s+from\s+(.+?))?\s+to\s+(.+)',cleaned)
    if not m:
        m=re.fullmatch(
            r'(?:google\s+maps?\s+)?(?:navigate|direct|guide|take|directions?|route|get(?:\s+me)?\s+directions?|give(?:\s+me)?\s+directions?)'
            r'(?:\s+me)?(?:\s+on\s+(?:my\s+)?google\s+maps?)?'
            r'(?:\s+from\s+(.+?))?\s+to\s+(.+)',cleaned)
    if m:
        origin=(m[1] or '').strip(' .!?')
        dest=(m[2] or '').strip(' .!?')
        dest=re.sub(r'\s+(?:on|in|using)\s+(?:my\s+)?google\s+maps?$','',dest).strip(' .!?')
        if not origin:
            tail=re.match(r'^(.+?)\s+from\s+(.+?)$',dest)
            if tail:
                dest,origin=tail[1].strip(' .!?'),tail[2].strip(' .!?')
        if not dest or _PERSONAL_PLACE.fullmatch(dest):return None
        url=_maps_dir_url(dest,origin)
        if url:return {'url':url,'video':False}
        return None
    # Place search: "open google maps and search/find <query>"
    s=re.fullmatch(
        r'(?:open|go to|go on|navigate to|launch)\s+(?:my\s+|the\s+)?google\s+maps?'
        r'\s+and\s+(?:search|find|look\s+up)(?:\s+for)?\s+(.+)',cleaned)
    if s:
        query=s[1].strip(' .!?')
        if query:
            return {'url':'https://www.google.com/maps/search/?'+urllib.parse.urlencode({'api':'1','query':query}),'video':False}
    return None

CHESS_COMPUTER_URL='https://www.chess.com/play/computer'

_MOOD_QUESTION='What mood or vibe should the music match?'
_MOOD_WORDS=r'(?:happy|sad|relaxed|calm|chill|energetic|upbeat|romantic|melancholy|angry|anxious|peaceful|focused|sleepy|nostalgic)'

def youtube_mood_request(text, history=()):
    """Resolve an explicitly stated mood, or ask instead of guessing one."""
    phrase=clean_lead(text).lower().strip(' .!?')
    target=bool(re.search(r'\b(?:youtube|you tube)\b',phrase) and
                re.search(r'\b(?:music|songs?|tracks?|playlist)\b',phrase) and
                re.search(r'\b(?:fits?|match(?:es|ing)?)\s+(?:my|the|this)\s+(?:mood|vibe)\b',phrase) and
                re.search(r'\b(?:open|go|search|find|infd|look|play)\b',phrase) and
                not re.search(r"\b(?:not|never|don.t|do not)\b",phrase))
    latest=history[-1] if history else {}
    followup=latest.get('answer')==_MOOD_QUESTION and bool(re.fullmatch(r'(?:i(?: am|\'m) (?:feeling )?|feeling |(?:the )?(?:mood|vibe) is )?'+_MOOD_WORDS+r'[ .!?]*',phrase))
    if not target and not followup:return None
    original=phrase if target else str(latest.get('request','')).lower()
    if re.search(r'\b(?:and|then)\s+(?:mute|unmute|open|close|set|turn|send|write|delete|create|search)\b',original):
        return {'status':'incomplete','answer':'Please specify the mood and the other action separately so I do not miss a step.'}
    sources=[phrase]
    if target and history:sources.append(str(latest.get('request','')).lower())
    mood=None
    for source in sources:
        if re.search(r"\b(?:not|never|don.t|was|were|yesterday)\b",source):continue
        match=re.search(r'\b(?:i(?: am|\'m) (?:feeling )?|feeling |(?:mood|vibe) (?:is|: )\s*)('+_MOOD_WORDS+r')\b',source)
        if not match and (source==phrase and followup):match=re.fullmatch(r'('+_MOOD_WORDS+r')[ .!?]*',source)
        if match:
            mood=match[1];break
    if not mood:return {'status':'incomplete','answer':_MOOD_QUESTION}
    play=bool(re.search(r'\b(?:play|watch|start|put on)\b',original))
    return {'request':{'url':site_search_url('youtube',mood+' music'),'video':play}}


def chess_computer_request(phrase):
    """Recognize requests to play Chess.com against its computer opponent."""
    target=r'(?:chess(?:\.com)?|(?:a|the) chess game|(?:a|the) game of chess)'
    opponent=r'\s+(?:with|against)\s+(?:(?:a|the)\s+)?(?:bot|computer|ai)'
    if (re.fullmatch(r'(?:open|go to|navigate to|launch)\s+'+target+
            r'(?:\s+and\s+play(?:\s+(?:a|the)\s+game)?)?'+opponent+
            r'(?:\s+and\s+play(?:\s+with\s+it)?)?',phrase)
            or re.fullmatch(r'(?:play|start)\s+(?:(?:a|the)\s+game of\s+)?chess'+opponent,phrase)):
        return {'url':CHESS_COMPUTER_URL,'video':False,'followup':'chess_bot'}
    return None


def browser_request(text):
    if youtube_mood_request(text):return None
    phrase=clean_lead(text).lower().strip(' .!?')
    phrase=re.sub(r'\b(?:uh|um|just|please)\b[ ,]*','',phrase)
    phrase=' '.join(phrase.split())
    phrase=re.sub(r'\bgogle\b','google',phrase)
    phrase=re.sub(r'\byoutub\b|\byou tube\b','youtube',phrase)
    phrase=re.sub(r'\bserach\b','search',phrase)
    phrase=re.sub(r'\bredit\b','reddit',phrase)
    phrase=re.sub(r'^go on\s+', 'open ', phrase)
    site_names='|'.join(re.escape(k) for k in sorted(KNOWN_URLS,key=len,reverse=True) if k not in ('x','docs','drive','sheets','maps','calendar','translate','teams'))
    phrase=re.sub(r'^(?:pull|bring)\s+up\s+(?=(?:my\s+|the\s+)?(?:www\.)?(?:'+site_names+r'|https?://)\b)','open ',phrase)
    phrase=re.sub(r'\s+(?:please|right now|now|for me)$','',phrase)
    chrome=bool(re.search(r'\b(?:in|using|on) (?:google(?: chrome)?|gogole|chrome)\b|'
                          r'^(?:open|launch) (?:google )?chrome\b',phrase))
    phrase=re.sub(r'^(?:open|launch) (?:google )?chrome (?:and|then) (?:go to|open) ', 'open ',phrase)
    phrase=re.sub(r'^(?:open|launch) (?:google )?chrome (?:and|then) (?:search|look up)(?:\s+google)?\s+(?:for\s+)?',
                  'open google and search for ',phrase)
    phrase=re.sub(r'\s+(?:in|using|on) (?:google chrome|google|gogole|chrome)$','',phrase)
    chess=chess_computer_request(phrase)
    if chess:
        if chrome:chess['browser']='chrome'
        return chess
    maps=google_maps_request(phrase)
    if maps:
        if chrome:maps['browser']='chrome'
        return maps
    def request(url,video=False):
        return {'url':url,'video':video,**({'browser':'chrome'} if chrome else {})}
    if re.match(r'^(?:how (?:do|can|should|would|to)\b|why\b|explain\b|teach me\b)',phrase,re.I):return None
    if re.search(r'\b(?:not|never|don.t|except|delete|send|install|download)\b',phrase):return None
    _multistep_tail=re.compile(
        r'(?:,\s*|\s+)(?:and(?:\s+then)?|then|after that)\s+'
        r'(?:leave|post|write|type|add|like|dislike|subscribe|comment|share|reply|save|bookmark|'
        r'click|open|copy|move|sort|fill|submit|edit|create|message|dm|'
        r'put|check|read|summarize|list|rename|schedule|book|buy|order|pay|'
        r'login|log in|sign in|sign up|register|export|import|print|scroll|close|'
        r'maximize|minimize|pause|skip|mute|unmute|turn|set|adjust|raise|lower|increase|decrease|'
        r'upload|download|delete|remove|send|forward|archive|star|pin)\b',re.I)
    def _clean_search_query(raw_q):
        q=raw_q.strip(' .!?')
        q=re.sub(r'^(?:me|us)\s+','',q,flags=re.I)
        q=re.sub(r'^(?:a|some)\s+(?=(?:music|song|songs|video|videos|track|tracks|playlist|playlists|tutorial|tutorials|recipe|recipes)\b)','',q,flags=re.I)
        return q.strip(' .!?')
    phrase=re.sub(r'^(?:search|find|look up) (?:on )?you ?tube(?:\.com)? (?:for )?',
                  'open youtube and search for ',phrase)
    if not _multistep_tail.search(phrase):
        on_youtube_search=re.fullmatch(r'(?:search(?: for)?|find|look up) (.+?) on you ?tube(?:\.com)?',phrase)
        if on_youtube_search and _clean_search_query(on_youtube_search[1]):
            return request(site_search_url('youtube',_clean_search_query(on_youtube_search[1])),False)
    youtube_search=re.fullmatch(
        r'(?:(?:open|go to|navigate to|launch) (?:my |the )?)?(?:www\.)?you ?tube(?:\.com)?'
        r',? (?:and |then )?(?:search(?: for)?|find|look up) (.+)',phrase)
    playback=(
        r'(?:,? (?:and(?: then)?|then)|,) (?:play|watch|start|put on) '
        r'(?:one(?: of (?:them|those))?|it|something|(?:the )?first(?: (?:one|result|video|song))?'
        r'|(?:a|any|a random) (?:one|video|song|track))')
    if youtube_search:
        action=re.fullmatch(r'(.+?)'+playback,youtube_search[1])
        if action and not _multistep_tail.search(action[1]):
            cleaned_q=_clean_search_query(action[1])
            if cleaned_q:return request(site_search_url('youtube',cleaned_q),True)
    play_on_youtube=re.fullmatch(r'(?:play|put on|watch) (.+?) on you ?tube(?:\.com)?',phrase)
    if play_on_youtube and not _multistep_tail.search(play_on_youtube[1]):
        cleaned_q=_clean_search_query(play_on_youtube[1])
        if cleaned_q:return request(site_search_url('youtube',cleaned_q),True)
    _search_sites='|'.join(re.escape(k) for k in sorted(SITE_SEARCH_PATTERNS,key=len,reverse=True)
                          if k not in ('google maps','google map','maps','google translate'))
    # Standalone named-site search: "search reddit for X", "look up X on wikipedia", etc.
    if not _multistep_tail.search(phrase):
        direct_site=re.fullmatch(r'(?:search|look up)\s+(?:on\s+)?('+_search_sites+r')(?:\.(?:com|org|net|io|tv|so|ai))?\s+(?:for\s+)?(.+)',phrase)
        if direct_site:
            cleaned_q=_clean_search_query(direct_site[2])
            if cleaned_q:
                target_url=site_search_url(direct_site[1],cleaned_q)
                if target_url:return request(target_url,False)
        on_site=re.fullmatch(r'(?:search(?: for)?|find|look up)\s+(.+?)\s+on\s+('+_search_sites+r')(?:\.(?:com|org|net|io|tv|so|ai))?',phrase)
        if on_site and not re.search(r'\b(?:my|the|this)\s+(?:workspace|repo|repository|files?|folder|directory)\b',on_site[1]):
            cleaned_q=_clean_search_query(on_site[1])
            if cleaned_q:
                target_url=site_search_url(on_site[2],cleaned_q)
                if target_url:return request(target_url,False)
    search_match=re.fullmatch(
        r'(?:open|go to|navigate to|launch)\s+(?:my\s+|the\s+)?(?:www\.)?([a-z0-9. ]+?)'
        r',?\s+(?:and\s+|then\s+)?(?:search|find|look\s+up)(?:\s+for)?\s+(.+)',phrase)
    if search_match:
        site_key=re.sub(r'\.(?:com|org|net|io|tv|so|ai)$','',search_match[1].strip())
        query=_clean_search_query(search_match[2])
        if site_key in SITE_SEARCH_PATTERNS and query and not _multistep_tail.search(search_match[2]):
            target_url=site_search_url(site_key,query)
            if target_url:return request(target_url,False)
    match=re.fullmatch(r'(?:open|go to|navigate to|launch)\s+'
        r'(?:(?:a |the )?new (?:chrome |google |browser )?tab (?:in (?:chrome|google) )?and (?:go to|open)\s+)?'
        r'(?:(?:my|the)\s+)?(?:www\.)?(youtube(?:\.com)?|google(?:\.com)?|chess(?:\.com)?|github(?:\.com)?|lichess(?:\.org)?|'+site_names+')'
        r'(?:\s+and\s+(?:click (?:on )?(?:any|a|the first) video(?: and (?:start watching|play)(?: it)?)?|'
        r'(?:start watching|watch|play) (?:any|a|the first) video(?: and (?:watch|play)(?: it)?)?))?',phrase)
    if match:
        site=match[1].removesuffix('.com').removesuffix('.org')
        return request(SITES[site],site=='youtube' and ' video' in phrase)
    original=clean_lead(text).strip().rstrip(' .!?')
    original=re.sub(r'^(?:open|launch) (?:google )?chrome (?:and|then) (?:go to|open) ',
                    'open ',original,flags=re.I)
    original=re.sub(r'^(?:open|go to|navigate to|launch) (?:a |the )?new '
                    r'(?:chrome |google |browser )?tab (?:in (?:chrome|google) )?and (?:go to|open) ',
                    'open ',original,flags=re.I)
    original=re.sub(r'\s+(?:in|using|on) (?:google chrome|google|gogole|chrome)$','',original,flags=re.I)
    match=re.fullmatch(r'(?:open|go to|navigate to|launch)\s+(https?://[^\s]+|(?:www\.)?[a-z0-9-]+\.[a-z]{2,}(?:/[^\s]*)?)',original,re.I)
    if match:
        url=match[1] if '://' in match[1] else 'https://'+match[1]
        parsed=urllib.parse.urlsplit(url)
        if parsed.scheme in ('http','https') and parsed.hostname and not parsed.username and not parsed.password:
            return request(url)
    return None


def open_in_chrome(url):
    """Reuse the user's Chrome profile when Chrome is explicitly requested."""
    for root in (os.environ.get('PROGRAMFILES'),os.environ.get('PROGRAMFILES(X86)'),
                 os.environ.get('LOCALAPPDATA')):
        if not root:continue
        exe=Path(root)/'Google'/'Chrome'/'Application'/'chrome.exe'
        if exe.is_file():
            try:subprocess.Popen([str(exe),'--new-tab',url]);return True
            except OSError:continue
    return False


def youtube_video_url(timeout=5,search_url=None):
    """Find a playable public video from YouTube's search results."""
    url=search_url or 'https://www.youtube.com/results?search_query=popular+videos'
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'})
    with urllib.request.urlopen(req,timeout=timeout) as response:
        page=response.read(2_000_000).decode('utf8','replace')
    match=re.search(r'"videoRenderer"\s*:\s*\{\s*"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"',page)
    return 'https://www.youtube.com/watch?v='+match[1] if match else None


class BrowserLauncher:
    def __init__(self,open_url=webbrowser.open,video_url=youtube_video_url,clock=time.monotonic,
                 open_chrome=open_in_chrome):
        self.open_url=open_url;self.video_url=video_url;self.clock=clock;self.open_chrome=open_chrome
        self.lock=threading.Lock();self.recent={};self.session_open=False

    def find_video(self,cancel,url):
        result=queue.Queue(maxsize=1)
        def lookup():
            try:
                if urllib.parse.urlsplit(url).path=='/results':
                    result.put(self.video_url(search_url=url))
                else:
                    result.put(self.video_url())
            except Exception:result.put(None)
        threading.Thread(target=lookup,daemon=True).start()
        while not cancel.is_set():
            try:return result.get(timeout=.05)
            except queue.Empty:continue
        return None

    def navigate(self,request,cancel):
        """Reuse the foreground browser instead of creating another tab."""
        url=self.find_video(cancel,request['url']) if request['video'] else request['url']
        if cancel.is_set():return {'status':'cancelled','answer':'Stopped.'}
        fallback=not url
        if fallback:url=request['url']
        try:
            import jarvis_desktop
            navigation=jarvis_desktop.navigate(navigation_url(url))
        except (OSError,ValueError,RuntimeError) as exc:
            return {'status':'incomplete','answer':'Could not reuse the browser tab. '+str(exc)}
        message=('Opened a browser tab to preserve the JARVIS command center.'
                 if isinstance(navigation,dict) and navigation.get('new_tab')
                 else 'Requested navigation in the existing browser tab.')
        if fallback:return {'status':'incomplete','answer':'I opened YouTube but could not select a video.'}
        if request['video']:return {'status':'incomplete','answer':message+' I could not verify playback.'}
        return {'status':'completed_unverified','answer':message}

    def run(self,request,cancel):
        url=request['url'];fallback=False
        if request.get('reuse'):
            with self.lock:reuse=self.session_open
            if reuse:return self.navigate(request,cancel)
        parsed=urllib.parse.urlsplit(url)
        key=(parsed.scheme.lower(),parsed.netloc.lower(),parsed.path or '/',parsed.query,bool(request['video']))
        with self.lock:
            now=self.clock()
            self.recent={k:t for k,t in self.recent.items() if now-t<30}
            if cancel.is_set():return {'status':'cancelled','answer':'Stopped.'}
            if key in self.recent:
                return {'status':'incomplete' if request['video'] else 'completed_unverified','answer':'That page was requested recently.'+(' I could not verify playback.' if request['video'] else '')}
        if request['video']:
            video=self.find_video(cancel,url)
            if cancel.is_set():return {'status':'cancelled','answer':'Stopped.'}
            if video:url=video
            else:fallback=True
        with self.lock:
            if cancel.is_set():return {'status':'cancelled','answer':'Stopped.'}
            now=self.clock()
            if now-self.recent.get(key,float('-inf'))<30:
                return {'status':'incomplete' if request['video'] else 'completed_unverified','answer':'That page was requested recently.'+(' I could not verify playback.' if request['video'] else '')}
            chrome_unavailable=False
            try:
                opened=request.get('browser')=='chrome' and self.open_chrome(url)
                if not opened:
                    chrome_unavailable=request.get('browser')=='chrome'
                    opened=self.open_url(url,new=2)
            except (OSError,webbrowser.Error):opened=False
            if not opened:return {'status':'incomplete','answer':'The browser could not be opened.'}
            self.recent[key]=now
            if request.get('reuse'):self.session_open=True
        if fallback:return {'status':'incomplete','answer':'YouTube was opened, but I could not select a video.'}
        answer='Requested opening '+('a YouTube video' if request['video'] else 'the page')+' in your browser.'
        if request['video']:answer+=' I could not verify playback.'
        if chrome_unavailable:answer+=' Chrome was unavailable, so I used the default browser.'
        return {'status':'incomplete' if request['video'] else 'completed_unverified','answer':answer}


_shared_browser=BrowserLauncher()


def shared_browser():
    return _shared_browser


def navigation_url(value):
    """Validate a browser destination without executing a shell command."""
    if not isinstance(value,str) or len(value)>2048 or any(c.isspace() or ord(c)<32 for c in value):
        raise ValueError('Invalid browser URL')
    parsed=urllib.parse.urlsplit(value)
    if parsed.scheme.lower() not in ('http','https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Use an HTTP or HTTPS URL without credentials')
    return value
