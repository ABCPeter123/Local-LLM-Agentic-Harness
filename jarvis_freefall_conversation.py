"""Conservative speech filtering and explicit Freefall task controls."""
import re
import time

_COMPUTER=re.compile(r'\b(?:youtube|google|chrome|browser|tab|website|site|video|github|lichess|chess|'
    r'mouse|cursor|screen|window|desktop|computer|laptop|file|folder|project|code|app|'
    r'program|terminal|dashboard|task|action|game|calendar|document|page|search|settings|'
    r'volume|music|calculator|button|link|prompt|color|colour|style|layout|design|font|jarvis|freefall)\b|https?://|\.[a-z]{2,}\b',re.I)


def clean_lead(text):
    text=' '.join(str(text).replace('’',"'").strip().split())
    lead=r'^(?:(?:hey\s+)?jarvis|hey|please|uh|um|yo|okay|ok|alright|bro|can (?:you|u)|could (?:you|u)|would (?:you|u)|will (?:you|u)|'
    lead+=r'i (?:want|need|would like) you to|i\x27d like you to|try to)[\s,]+'
    while True:
        cleaned=re.sub(lead,'',text,count=1,flags=re.I).strip()
        if cleaned==text:return text
        text=cleaned


def task_intent(text):
    """Classify explicit controls. Unmarked requests are queued while busy."""
    phrase=clean_lead(text).strip(' .!?')
    match=re.match(r'^(?:stop|halt|cancel|abort)\s+(?:(?:what you(?:\x27re| are) doing)|'
                   r'(?:(?:the|your) )?(?:current )?(?:task|action))\s+and\s+(.+)',phrase,re.I)
    if match:return 'replace',match[1].strip()
    if re.fullmatch(r'(?:stop|halt|cancel|abort)(?:\s+(?:it|that|this|now|what you(?:\x27re| are) doing|'
                    r'(?:(?:the|your) )?(?:current )?(?:task|action)))?',phrase,re.I):return 'stop',''
    if re.fullmatch(r'(?:resume|continue) (?:the )?(?:task )?queue',phrase,re.I):return 'resume',''
    if re.fullmatch(r"(?:(?:task )?status|what are you doing|what(?:'s| is) the status|"
                    r"(?:how(?:\x27s| is) (?:it|the task) going)|(?:what(?:\x27s| is) (?:the )?progress))",phrase,re.I):
        return 'status',''
    match=re.match(r'^(?:add (?:a |the )?(?:new )?task (?:for later|to the queue)|'
                   r'(?:do|run|start) this (?:later|afterwards))[,\s:]+(.+)',phrase,re.I)
    if match:return 'queue',match[1].strip()
    match=re.match(r'^(?:queue(?: up)?|add (?:a |the )?(?:new )?task(?: to (?:the )?queue)?|'
                   r'after that|later|next)[,:\s]+(.+)',phrase,re.I)
    if match:return 'queue',match[1].strip()
    match=re.match(r'^(?:in the background|in parallel|at the same time)[,:\s]+(.+)',phrase,re.I)
    if match:return 'parallel',match[1].strip()
    match=re.fullmatch(r'(.+?)\s+(?:in the background|in parallel|at the same time)',phrase,re.I)
    if match:return 'parallel',match[1].strip()
    match=re.match(r'^(?:instead|actually|change (?:the |your )?current (?:task|action) to|'
                   r"change what you(?:'re| are) doing to)[,:\s]+(.+)",phrase,re.I)
    if match and (not phrase.lower().startswith('actually') or re.match(
            r'^(?:open|go|run|stop|move|click|make|change|use|do|start|play|write|build|show|find|search)\b',match[1],re.I)):
        return 'replace',match[1].strip()
    if re.match(r'^(?:make|change|set|switch|redo)\s+(?:it|that|this|the current (?:task|action))\b',phrase,re.I):
        return 'replace',phrase
    match=re.fullmatch(r'(.+?)\s+instead',phrase,re.I)
    if match:return 'replace',match[1].strip()
    return 'default',str(text).strip()


class DirectedSpeech:
    """Reject ambient conversation unless it resembles a directed request."""
    def __init__(self,clock=time.monotonic,window=120):
        self.clock=clock;self.window=window;self.last=None;self.topic=set()

    @staticmethod
    def words(text):
        return set(re.findall(r'\b[a-z]{4,}\b',text.lower()))-{
            'what','when','where','that','this','with','have','your','from','about','would','could','please'}

    def accepts(self,text,*,addressed=False,busy=False,approval=False):
        if not str(text).strip():return False
        phrase=clean_lead(text).strip(' .!?')
        if not phrase:return False
        recent=busy or (self.last is not None and self.clock()-self.last<=self.window)
        kind,body=task_intent(text)
        directed=addressed or bool(re.match(r'^(?:hey\s+)?jarvis\b',str(text).strip(),re.I))
        if kind in ('stop','resume','status'):accepted=True
        elif approval and re.fullmatch(r'yes|no|approve|allow|deny|cancel',phrase,re.I):accepted=True
        elif directed:accepted=True
        elif re.match(r'^(?:how are you(?: doing)?|what do you (?:think|mean)|'
                      r'tell me (?:a joke|more|about)|help me)\b',phrase,re.I):accepted=True
        elif re.match(r'^(?:go (?:ahead )?and )?(?:research|investigate|look up|browse the web)\b',
                      phrase,re.I):accepted=True
        elif kind in ('queue','parallel','replace') and re.match(
                r'^(?:open|go|run|move|click|make|change|use|do|start|play|write|build|show|find|search|'
                r'check|read|set|switch|redo)\b',body,re.I):accepted=True
        elif re.match(r'^(?:open|go on|go to|navigate to|launch|run|execute|move|click|scroll|press|type|select|'
                      r'find|search|show|read|write|create|build|fix|start|play|pause|'
                      r'close|turn|switch|check|tell me|explain|describe|compare|calculate)\b',phrase,re.I):
            accepted=bool(_COMPUTER.search(phrase) or re.match(
                r'^(?:write|create|build|fix|explain|describe|compare|calculate|make (?:it|that|this))\b',phrase,re.I))
        elif re.match(r'^(?:what|why|how|when|where)\b',phrase,re.I):
            context=bool(re.search(r'\b(?:it|that|this|again|previous|current)\b',phrase,re.I)
                         or self.words(phrase)&self.topic)
            accepted=bool((_COMPUTER.search(phrase) and '?' in str(text)) or (recent and context))
        elif recent and re.fullmatch(r'(?:continue|go ahead|try again|keep going|do it|what about (?:that|it)|'
                                     r'the (?:first|second|third) one|yes|no)[.!?\s]*',phrase,re.I):accepted=True
        else:accepted=False
        if accepted:
            self.last=self.clock()
            words=self.words(phrase)
            if words:self.topic=words
        return accepted
