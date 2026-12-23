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

SITES={'youtube':'https://www.youtube.com/','google':'https://www.google.com/',
       'chess':'https://www.chess.com/','github':'https://github.com/'}


def browser_request(text):
    phrase=clean_lead(text).lower().strip(' .!?')
    phrase=re.sub(r'\b(?:uh|um|just|please)\b[ ,]*','',phrase)
    phrase=' '.join(phrase.split())
    chrome=bool(re.search(r'\b(?:in|using|on) (?:google(?: chrome)?|chrome)\b|'
                          r'^(?:open|launch) (?:google )?chrome\b',phrase))
    phrase=re.sub(r'^(?:open|launch) (?:google )?chrome (?:and|then) (?:go to|open) ', 'open ',phrase)
    phrase=re.sub(r'\s+in (?:google chrome|chrome)$','',phrase)
    def request(url,video=False):
        return {'url':url,'video':video,**({'browser':'chrome'} if chrome else {})}
    if re.search(r'\b(?:not|never|don.t|except|delete|send|install|download)\b',phrase):return None
    match=re.fullmatch(r'(?:open|go to|navigate to|launch)\s+'
        r'(?:(?:a |the )?new (?:chrome |google |browser )?tab (?:in (?:chrome|google) )?and (?:go to|open)\s+)?'
        r'(?:(?:my|the)\s+)?(?:www\.)?(youtube(?:\.com)?|google(?:\.com)?|chess(?:\.com)?|github(?:\.com)?)'
        r'(?:\s+and\s+(?:click (?:on )?(?:any|a|the first) video(?: and (?:start watching|play)(?: it)?)?|'
        r'(?:start watching|watch|play) (?:any|a|the first) video(?: and (?:watch|play)(?: it)?)?))?',phrase)
    if match:
        site=match[1].removesuffix('.com')
        return request(SITES[site],site=='youtube' and ' video' in phrase)
    original=clean_lead(text).strip().rstrip(' .!?')
    original=re.sub(r'^(?:open|launch) (?:google )?chrome (?:and|then) (?:go to|open) ',
                    'open ',original,flags=re.I)
    original=re.sub(r'^(?:open|go to|navigate to|launch) (?:a |the )?new '
                    r'(?:chrome |google |browser )?tab (?:in (?:chrome|google) )?and (?:go to|open) ',
                    'open ',original,flags=re.I)
    original=re.sub(r'\s+in (?:google chrome|chrome)$','',original,flags=re.I)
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


def youtube_video_url(timeout=5):
    """Find a playable public video from YouTube's search results."""
    url='https://www.youtube.com/results?search_query=popular+videos'
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'})
    with urllib.request.urlopen(req,timeout=timeout) as response:
        page=response.read(2_000_000).decode('utf8','replace')
    match=re.search(r'"videoRenderer"\s*:\s*\{\s*"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"',page)
    return 'https://www.youtube.com/watch?v='+match[1] if match else None


class BrowserLauncher:
    def __init__(self,open_url=webbrowser.open,video_url=youtube_video_url,clock=time.monotonic,
                 open_chrome=open_in_chrome):
        self.open_url=open_url;self.video_url=video_url;self.clock=clock;self.open_chrome=open_chrome
        self.lock=threading.Lock();self.recent={}

    def run(self,request,cancel):
        url=request['url'];fallback=False
        key=(url,bool(request['video']),request.get('browser'))
        with self.lock:
            now=self.clock()
            self.recent={k:t for k,t in self.recent.items() if now-t<30}
            if cancel.is_set():return {'status':'cancelled','answer':'Stopped.'}
            if key in self.recent:
                return {'status':'completed_unverified','answer':'That page was already opened recently.'}
        if request['video']:
            result=queue.Queue(maxsize=1)
            def lookup():
                try:result.put(self.video_url())
                except Exception:result.put(None)
            threading.Thread(target=lookup,daemon=True).start()
            while not cancel.is_set():
                try:video=result.get(timeout=.05);break
                except queue.Empty:continue
            else:return {'status':'cancelled','answer':'Stopped.'}
            if video:url=video
            else:fallback=True
        with self.lock:
            if cancel.is_set():return {'status':'cancelled','answer':'Stopped.'}
            now=self.clock()
            if now-self.recent.get(key,float('-inf'))<30:
                return {'status':'completed_unverified','answer':'That page was already opened recently.'}
            chrome_unavailable=False
            try:
                opened=request.get('browser')=='chrome' and self.open_chrome(url)
                if not opened:
                    chrome_unavailable=request.get('browser')=='chrome'
                    opened=self.open_url(url,new=2)
            except (OSError,webbrowser.Error):opened=False
            if not opened:return {'status':'incomplete','answer':'The browser could not be opened.'}
            self.recent[key]=now
        if fallback:return {'status':'incomplete','answer':'YouTube was opened, but I could not select a video.'}
        answer='Opened '+('a YouTube video' if request['video'] else 'the page')+' in your browser.'
        if chrome_unavailable:answer+=' Chrome was unavailable, so I used the default browser.'
        return {'status':'completed_unverified','answer':answer}
