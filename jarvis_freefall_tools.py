"""Route explicit tool requests to real JARVIS tools while Freefall is active."""
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
from difflib import SequenceMatcher
from urllib.parse import urlsplit

from jarvis_freefall_conversation import clean_lead
from jarvis_knowledge import EXTRA_APP_LOCATIONS, EXTRA_SYSTEM_APPS, WINDOWS_URI_APPS


_APPS={
    'notepad':('System32','notepad.exe'), 'calculator':('System32','calc.exe'),
    'calc':('System32','calc.exe'), 'paint':('System32','mspaint.exe'),
    'task manager':('System32','taskmgr.exe'), 'file explorer':('','explorer.exe'),
    'windows explorer':('','explorer.exe'),
    **EXTRA_SYSTEM_APPS,
}
_APP_LOCATIONS={
    'chrome':('Google/Chrome/Application/chrome.exe',),
    'google chrome':('Google/Chrome/Application/chrome.exe',),
    'edge':('Microsoft/Edge/Application/msedge.exe',),
    'microsoft edge':('Microsoft/Edge/Application/msedge.exe',),
    'visual studio code':('Programs/Microsoft VS Code/Code.exe','Microsoft VS Code/Code.exe'),
    'vs code':('Programs/Microsoft VS Code/Code.exe','Microsoft VS Code/Code.exe'),
    'vscode':('Programs/Microsoft VS Code/Code.exe','Microsoft VS Code/Code.exe'),
    **EXTRA_APP_LOCATIONS,
}


_SKIP_EXE=re.compile(r'(?:uninst|uninstall|setup|update|updater|crash|helper|reporter|elevat|repair|modify|remove|maint)',re.I)
_PLAIN_APP=re.compile(r'^[^\\/:&|;<>`$"\']+$')
_GENERIC_APP_WORDS={'browser','file','folder','page','tab','window','website','link','document','email','mail','url','script'}


def _norm_app(value):
    return re.sub(r'[\s._-]+','',str(value or '').casefold())


def find_installed_app(target, *, shortcut_dirs=None, program_dirs=None, check_registry=None):
    """Find an installed Windows desktop app by Start Menu shortcut, App Paths, or install folder."""
    raw=str(target or '').strip().strip('"')
    if not raw or not _PLAIN_APP.fullmatch(raw):return None
    norm=_norm_app(raw)
    if len(norm)<2:return None
    if os.name!='nt' and shortcut_dirs is None and program_dirs is None:return None
    if shortcut_dirs is None:
        shortcut_dirs=[p for p in (
            Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs' if os.environ.get('APPDATA') else None,
            Path(os.environ['PROGRAMDATA'])/'Microsoft/Windows/Start Menu/Programs' if os.environ.get('PROGRAMDATA') else None,
            Path(os.environ['USERPROFILE'])/'Desktop' if os.environ.get('USERPROFILE') else None,
            Path(os.environ['PUBLIC'])/'Desktop' if os.environ.get('PUBLIC') else None,
        ) if p is not None]
    partials=[]
    seen_paths=set()
    def _add_partial(kind,path_str):
        norm_p=os.path.normcase(os.path.abspath(path_str))
        if norm_p not in seen_paths:
            seen_paths.add(norm_p)
            partials.append((kind,path_str))
    for base in shortcut_dirs:
        if not base.is_dir():continue
        try:
            for root,_,files in os.walk(base):
                for file in files:
                    p=Path(root)/file
                    if p.suffix.lower() not in ('.lnk','.url','.appref-ms'):continue
                    if _SKIP_EXE.search(p.stem):continue
                    stem=_norm_app(p.stem)
                    if stem==norm:return 'shortcut',str(p)
                    if norm in stem:_add_partial('shortcut',str(p))
        except OSError:continue
    if check_registry is None:check_registry=(os.name=='nt')
    if check_registry:
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
                for sub in (r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths',
                            r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths'):
                    try:key=winreg.OpenKey(hive,sub)
                    except OSError:continue
                    with key:
                        idx=0
                        while True:
                            try:name=winreg.EnumKey(key,idx);idx+=1
                            except OSError:break
                            if _SKIP_EXE.search(Path(name).stem):continue
                            stem=_norm_app(Path(name).stem)
                            if stem!=norm and norm not in stem:continue
                            try:
                                with winreg.OpenKey(key,name) as appkey:
                                    exe,_=winreg.QueryValueEx(appkey,'')
                            except OSError:continue
                            exe_path=Path(str(exe).strip().strip('"'))
                            if exe_path.is_file() and exe_path.suffix.lower()=='.exe':
                                if _SKIP_EXE.search(exe_path.stem):continue
                                if stem==norm:return 'exe',str(exe_path)
                                _add_partial('exe',str(exe_path))
        except ImportError:pass
    if program_dirs is None:
        program_dirs=[p for p in (
            Path(os.environ['LOCALAPPDATA'])/'Programs' if os.environ.get('LOCALAPPDATA') else None,
            Path(os.environ['LOCALAPPDATA']) if os.environ.get('LOCALAPPDATA') else None,
            Path(os.environ['PROGRAMFILES']) if os.environ.get('PROGRAMFILES') else None,
            Path(os.environ['PROGRAMFILES(X86)']) if os.environ.get('PROGRAMFILES(X86)') else None,
        ) if p is not None]
    for base in program_dirs:
        if not base.is_dir():continue
        stack=[(base,0)]
        while stack:
            folder,depth=stack.pop()
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        p=Path(entry.path)
                        if entry.is_file(follow_symlinks=False) and p.suffix.lower()=='.exe':
                            if _SKIP_EXE.search(p.stem):continue
                            stem=_norm_app(p.stem)
                            if stem==norm:return 'exe',str(p)
                            if depth>0 and norm in _norm_app(folder.name):
                                _add_partial('exe',str(p))
                        elif entry.is_dir(follow_symlinks=False) and depth<2:
                            if entry.name.startswith('.') or entry.name.lower() in ('windows','microsoft','common files'):continue
                            stack.append((p,depth+1))
            except OSError:continue
    if len(partials)==1:return partials[0]
    if len(partials)>1:
        names=', '.join(Path(p).name for _,p in partials[:5])
        raise ValueError(f'Ambiguous app target {raw!r}; multiple matches: {names}')
    return None


def app_request(text):
    phrase=clean_lead(text).strip(' .!?')
    phrase=re.sub(r'\s+(?:please|right now|now|for me)$','',phrase,flags=re.I)
    if re.match(r'^(?:do not|don\'?t|never|how|why|explain|what)\b',phrase,re.I):
        return None
    if re.search(r',\s*(?:and|then)\b',phrase,re.I):
        return None
    match=re.fullmatch(r'(?:open|launch|start|run|fire\s+up|pop\s+open|boot\s+up)(?:\s+up)?\s+(?:the\s+|my\s+)?(.+?)(?:\s+(?:app|application|program))?',phrase,re.I)
    if not match:return None
    raw_candidate=match[1].strip().lower()
    known=_APPS.keys()|_APP_LOCATIONS.keys()|WINDOWS_URI_APPS.keys()
    if raw_candidate in known:return raw_candidate
    candidate=re.sub(r'^windows\s+','',raw_candidate)
    if candidate in known:return candidate
    if re.search(r'\b(?:unit tests?|tests?|timer|door|conversation|new window|new tab|tab|script|marathon)\b',candidate,re.I):
        return None
    if '.' not in candidate and ' and ' not in candidate and candidate not in _GENERIC_APP_WORDS:
        try:
            if find_installed_app(candidate) is not None:return candidate
        except ValueError:
            return candidate
        # Keep explicit named-app requests on the desktop path even when the
        # local inventory cannot resolve them. The launcher can then report a
        # real not-installed error instead of letting the model claim success.
        return candidate
    return None


def launch_app(name,cancel,popen):
    if cancel.is_set():return {'status':'cancelled','answer':'Stopped.'}
    try:open_desktop_target(name,popen=popen)
    except (OSError,ValueError,RuntimeError) as exc:
        return {'status':'incomplete','answer':f'Could not open {name}. {exc}'}
    return {'status':'completed_unverified','answer':f'Requested Windows to open {name}.'}


def open_desktop_target(target,*,popen=subprocess.Popen,startfile=None):
    """Open a validated app, folder or web URL without invoking a shell command."""
    target=str(target).strip().strip('"')
    if not target or len(target)>2048 or any(ord(c)<32 for c in target):
        raise ValueError('Invalid open target')
    name=target.casefold()
    if name in _APPS:
        folder,exe=_APPS[name]
        popen([str(Path(os.environ.get('SystemRoot',r'C:\Windows'))/folder/exe)])
        return 'app',name
    if name in WINDOWS_URI_APPS:
        uri=WINDOWS_URI_APPS[name]
        if startfile is None:startfile=getattr(os,'startfile',None)
        if startfile is None:raise RuntimeError('Opening Windows settings requires Windows')
        startfile(uri)
        return 'app',name
    if name in _APP_LOCATIONS:
        for env in ('LOCALAPPDATA','PROGRAMFILES','PROGRAMFILES(X86)'):
            base=os.environ.get(env)
            if not base:continue
            for relative in _APP_LOCATIONS[name]:
                path=Path(base)/relative
                if path.is_file():popen([str(path)]);return 'app',name
        raise FileNotFoundError(f'{target} is not installed in a standard location')
    try:parsed=urlsplit(target)
    except ValueError:raise ValueError('Invalid URL') from None
    if parsed.scheme.lower() in ('http','https') and parsed.hostname and not parsed.username and not parsed.password:
        kind='url'
    else:
        path=Path(target)
        if path.is_absolute() and path.exists():
            if path.is_dir():kind='folder'
            elif path.is_file() and path.suffix.lower()=='.exe':
                popen([str(path)]);return 'app',path.stem
            else:raise ValueError('Only apps, folders and web links can be opened')
        else:
            installed=find_installed_app(target)
            if installed is not None:
                found_kind,found_path=installed
                if found_kind=='exe':
                    popen([found_path]);return 'app',Path(found_path).stem.lower()
                if startfile is None:startfile=getattr(os,'startfile',None)
                if startfile is None:raise RuntimeError('Opening this target requires Windows')
                startfile(found_path);return 'app',Path(found_path).stem.lower()
            raise ValueError('Unknown app or folder: '+target)
    if startfile is None:startfile=getattr(os,'startfile',None)
    if startfile is None:raise RuntimeError('Opening this target requires Windows')
    startfile(target)
    return kind,target


def mode_correction(text):
    phrase=clean_lead(text).strip(' .!?')
    return bool(re.fullmatch(r"(?:you are|you.re) in freefall(?: mode)?(?:,? yes)? "
                             r"you can perform (?:these|those|the|this) actions",phrase,re.I))


def retry_request(text,history):
    phrase=clean_lead(text).strip(' .!?')
    correction=mode_correction(text)
    retry=bool(re.fullmatch(r'(?:try again|do it|go ahead|run it|execute it|'
                            r'retry (?:the |my )?(?:last|previous) (?:prompt|task|request))',phrase,re.I))
    if not (correction or retry) or not history:return None
    previous=history[-1]
    request=str(previous.get('request',''))
    kind=tool_request(request)
    failed=previous.get('status') in ('incomplete','failed','interrupted')
    refused=bool(re.search(r"\b(?:cannot|can.t|unable to|not in freefall|only (?:observe|provide))\b",
                           str(previous.get('answer','')),re.I))
    # A mode correction may retry read-only research. Side-effecting work needs
    # an explicit retry and still goes through its normal tool approvals.
    if (failed or refused) and (kind=='research' or (retry and kind=='workspace')):
        return request
    if failed and retry and request:
        from jarvis_freefall_chat import route
        from jarvis_freefall_browser import browser_request
        from jarvis_freefall_pointer import pointer_request
        if browser_request(request) or pointer_request(request) or route(request)=='agent':
            return request
    return None


def capability_question(text):
    phrase=' '.join(str(text).replace('’',"'").strip(' .!?').split())
    phrase=re.sub(r'^(?:hey )?jarvis[ ,]+','',phrase,flags=re.I)
    return bool(re.fullmatch(
        r'(?:what can you do|what are you able to do|'
        r'(?:can you|are you able to) (?:run|execute|perform|take|use) '
        r'(?:(?:these|those|the|any|computer|workspace) )?'
        r'(?:things|actions|commands|code|scripts|tools))',phrase,re.I))


def capability_answer(options,control,workspace,autonomous=False):
    available=[]
    if options.get('web'):available.append('research the web')
    if workspace and options.get('write'):available.append('edit workspace files')
    if workspace and options.get('commands'):available.append('run workspace commands and scripts')
    if control:available.append('control the desktop and open browser pages')
    available.append('check phone calling setup')
    result='Freefall is active.'
    if available:result+=' I can '+', '.join(available)+'.'
    if not options.get('web'):result+=' Web search is disabled in this session.'
    if not options.get('commands'):result+=' Command execution is disabled in this session.'
    if not control:result+=' Desktop control is disabled in this session.'
    approval=(' Freefall is authorized to handle approvals autonomously.' if autonomous else
              ' Actions requiring approval still ask for it.')
    return {'status':'completed','answer':result+approval}


def tool_request(text):
    phrase=clean_lead(text).strip(' .!?')
    phrase=re.sub(r'^(?:go (?:ahead )?and|then)\s+', '', phrase, flags=re.I)
    if (re.match(r'^(?:what|who|how)\b',phrase,re.I) and
            re.search(r'\b(?:latest|current|today.s|right now|recent news)\b',phrase,re.I) and
            not re.search(r'\b(?:my|screen|desktop|workspace|file|folder|computer|system)\b',phrase,re.I)):
        return 'research'
    if re.match(r'^(?:do not|don.t|never|how (?:do|can|should|would|to)|why|explain|describe|tell me how|can you tell me how|what (?:is|are|does|do))\b',
                phrase,re.I):
        if re.match(r'^what(?:\'?s| is| are) (?:in|inside) (?:my|the|this) (?:file|folder|directory)\b',phrase,re.I):
            return 'workspace'
        return None
    if re.match(r'^(?:research|investigate|look up|browse (?:the web|online)|'
                r'search (?:the (?:web|internet)|online|for)|find (?:sources|information|articles))\b',phrase,re.I):
        if re.search(r'\b(?:my|the|this) (?:workspace|repository|repo|folder|directory|files?)\b',phrase,re.I):
            return 'workspace'
        return 'research'
    if re.match(r'^(?:run|execute|test|build|create|write|implement|fix|repair|edit|modify|'
                r'refactor|read|search|check|inspect|list|find|organize|summarize|move)\b',phrase,re.I):
        if re.search(r'\b(?:screen|mouse|cursor|keyboard|window|button|browser)\b',phrase,re.I) and not re.search(
                r'\b(?:code|script|project|repository|file|tests?|app|program)\b',phrase,re.I):
            return None
        if (re.match(r'^(?:run|execute)\s+(?:the\s+|my\s+|this\s+|a\s+)?(?:python|powershell|'
                     r'command|script|program|code|tests?|project|app|file|git|node|npm|'
                     r'ls|dir|echo|pytest|pip|cargo|dotnet|[a-z]+-[a-z]+)\b',phrase,re.I) or
                re.search(r'\b(?:code|files?|scripts?|tests?|project|repository|repo|workspace|folder|'
                          r'directory|program|app|function|module|bug|game|dashboard|columns?|lines?)\b|'
                          r'\b[\w.-]+\.(?:py|js|ts|html|css|ps1|json|csv|md|txt|yml|yaml|toml)\b',phrase,re.I)):
            return 'workspace'
    return None


def search_query(text):
    phrase=clean_lead(text).strip(' .!?')
    phrase=re.sub(r'^(?:go (?:ahead )?and|then)\s+', '', phrase, flags=re.I)
    phrase=re.sub(r'^(?:research|investigate|look up|browse (?:the web|online)(?: for)?|'
                  r'search (?:the (?:web|internet)|online)(?: for)?|search for|'
                  r'find (?:sources|information|articles)(?: on| about)?)\s*', '', phrase,flags=re.I)
    return phrase[:300].strip()


def workspace_task(text):
    phrase=clean_lead(text)
    return re.sub(r'^(?:go (?:ahead )?and|then)\s+', '', phrase,flags=re.I)


def script_request(text):
    phrase=workspace_task(text).strip().rstrip('!?').rstrip('.')
    match=re.fullmatch(r'(?:run|execute)\s+(?:(?:the|my)\s+)?'
                       r'(?:(?:(?:python|javascript|node)\s+)?(?:script|file)\s+(?:at\s+|named\s+)?)?'
                       r'(?:"([^"]+)"|\'([^\']+)\'|([^\s]+))',phrase,re.I)
    if not match:return None
    path=next((part for part in match.groups() if part),None)
    return path if path and Path(path).suffix.lower() in ('.py','.js','.mjs','.cjs') else None


def list_directory_request(text,workspace,state,*,system_read=False):
    """Handle explicit directory listing requests deterministically without root fallback."""
    phrase=workspace_task(text).strip().rstrip('!?').rstrip('.')
    match=re.fullmatch(
        r'(?:list|show)\s+(?:all\s+)?(?:the\s+)?files\s+(?:in|inside|under)\s+'
        r'(?:the\s+)?["\']?([^"\'\r\n]+?)["\']?(?:\s+(?:directory|folder))?',
        phrase,re.I)
    if not match:return None
    target=match.group(1).strip().strip('"\'')
    if not target:return None
    if target.lower() in ('workspace','the workspace','workspace root','this workspace','my workspace','root'):
        target='.'
    from jarvis_tools import JarvisWorkspace
    ws=JarvisWorkspace(workspace,state,system_read=system_read)
    try:
        if system_read:
            from jarvis_filesystem import read_path,system_list
            resolved=read_path(ws,target)
            listing=system_list(ws,target,0,100)
        else:
            resolved=ws.path(target)
            listing=ws._call('list_files',{'path':target})
        return {'status':'completed','answer':f'Files in {resolved}:\n{listing}'}
    except Exception as exc:
        return {'status':'incomplete','answer':f'Could not list {target}: {exc}'}
    finally:
        ws.db.close()


def run_script(path,workspace,state,job,view):
    from jarvis_tools import JarvisWorkspace
    ws=JarvisWorkspace(workspace,state,commands=True)
    ws.cancel=job.cancel
    try:
        view.progress('tool_start',{'name':'run_project','target':path})
        receipt=ws.call('run_project',{'path':path})
        view.progress('tool_result',{'name':'run_project','target':path,'result':receipt})
    finally:ws.db.close()
    if receipt.startswith('exit=0\n'):
        return {'status':'completed_unverified','answer':'Ran '+path+'.\n'+receipt[7:].strip()}
    return {'status':'incomplete','answer':'Could not complete '+path+'. '+receipt[:1600]}


_SEARCH_FILLER=set(('about after also and are best can could documentation docs for from give how '
                    'information into look make more official please research search should show some '
                    'that the their them then this through use what when where which who why with would '
                    'you your find sources articles investigate online web internet setup set up want '
                    'whats personal year old latest current recent today open opening').split())


def search_terms(query):
    words=re.findall(r'[a-z0-9]+',query.casefold())
    short_terms={'ai','uk','us','eu','vr','3d','5g','go','js','ts'}
    return list(dict.fromkeys(w for w in words if (len(w)>2 or w.isdigit() or w in short_terms)
                              and w not in _SEARCH_FILLER))


def relevant_sources(query,rows):
    terms=search_terms(query)
    if not terms:return []
    required=min(2,len(terms))
    ranked=[]
    for index,row in enumerate(rows):
        if not row.get('title') or not re.match(r'^https?://[^\s/]+',str(row.get('url','')),re.I):continue
        if (re.search(r'/quote/[^/]+',row['url'],re.I) and
                not re.search(r'\b(?:ticker|stock price|share price|quote|symbol)\b|\$',query,re.I)):
            continue
        text=' '.join(str(row.get(k,'')) for k in ('title','snippet','url')).casefold()
        matches=sum(bool(re.search(r'\b'+re.escape(term)+r'\b',text)) for term in terms)
        if matches>=required:ranked.append((matches,-index,row))
    return [row for _,_,row in sorted(ranked,key=lambda x:(x[0],x[1]),reverse=True)[:6]]


def rewrite_query(api,query,job,hub):
    """Use a short model pass to repair spelling only after public search fails."""
    if not hasattr(api,'stream_chat'):return None
    def delta(count,seconds,text,metrics=None):
        if job.cancel.is_set() or hub.stop.is_set():raise InterruptedError('Stopped')
        if not (metrics and metrics.get('heartbeat')):
            hub.progress('model_metrics',{'tokens':count,'seconds':seconds,**(metrics or {})})
    delta.cancel=job.cancel
    result=api.stream_chat('/v1/chat/completions',{'model':'local-agent','temperature':0,'seed':42,
        'max_tokens':48,'cache_prompt':True,'chat_template_kwargs':{'enable_thinking':False},
        'messages':[{'role':'system','content':'Rewrite the request as a short web search query. '
            'Correct spelling, preserve its topic and numbers, and do not infer a location. '
            'Output only the search terms. Do not answer the request.'},
            {'role':'user','content':query}]},timeout=None,on_delta=delta)
    raw=(result['choices'][0].get('message',{}).get('content') or '').splitlines()
    if not raw:return None
    words=search_terms(raw[0][:150])[:8];original=search_terms(query)
    if not words or not original:return None
    # Drop additions unrelated to the request, including guessed locations.
    words=[w for w in words if any(SequenceMatcher(None,w,v).ratio()>=.65 for v in original)]
    words.extend(w for w in original if w.isdigit() and w not in words)
    rewritten=' '.join(words)
    return rewritten if rewritten and rewritten.casefold()!=query.casefold() else None


def page_excerpt(text,query):
    from jarvis_tools import Page
    page=Page();page.feed(text)
    terms=search_terms(query)
    chunks=[' '.join(s.split()) for s in re.split(r'\n+|(?<=[.!?])\s+', ''.join(page.text))]
    ranked=[]
    for index,chunk in enumerate(chunks):
        if not 45<=len(chunk)<=700:continue
        score=sum(bool(re.search(r'\b'+re.escape(t)+r'\b',chunk,re.I)) for t in terms)
        if score:ranked.append((score,index,chunk))
    selected=sorted(sorted(ranked,key=lambda x:(-x[0],x[1]))[:4],key=lambda x:x[1])
    return ' '.join(x[2] for x in selected)[:1600]


def add_page_excerpts(rows,query,job,hub):
    from jarvis_tools import fetch
    results=queue.Queue()
    def fetch_page(index,url):
        try:results.put((index,page_excerpt(fetch(url),query)))
        except Exception:results.put((index,''))
    for index,row in enumerate(rows[:2]):
        threading.Thread(target=fetch_page,args=(index,row['url']),daemon=True).start()
    deadline=time.monotonic()+4
    for _ in rows[:2]:
        while time.monotonic()<deadline and not (job.cancel.is_set() or hub.stop.is_set()):
            try:
                index,excerpt=results.get(timeout=min(.1,max(.001,deadline-time.monotonic())))
                if excerpt:rows[index]={**rows[index],'page_excerpt':excerpt}
                break
            except queue.Empty:continue
        else:break
    if job.cancel.is_set() or hub.stop.is_set():raise InterruptedError('Stopped')
    return rows


def research(api,job,hub,*,enabled,answer,search=None):
    if not enabled:
        return {'status':'incomplete','answer':'Web search is disabled in this session.'}
    live_search=search is None
    if live_search:
        from jarvis_web_search import search as web_search
        from jarvis_tools import search_links
        search=lambda query:web_search(query,search_links)
    query=search_query(job.text)
    if not query:
        return {'status':'incomplete','answer':'What would you like me to research?'}
    if job.cancel.is_set() or hub.stop.is_set():raise InterruptedError('Stopped')
    hub.progress('tool_start',{'name':'web_search','target':query})
    def lookup(search_text):
        result_queue=queue.Queue(maxsize=1)
        def work():
            try:result_queue.put((True,search(search_text)))
            except Exception as exc:result_queue.put((False,exc))
        threading.Thread(target=work,name='jarvis-freefall-search',daemon=True).start()
        while not (job.cancel.is_set() or hub.stop.is_set()):
            try:
                ok,found=result_queue.get(timeout=.1)
                if not ok:raise found
                return found.get('results',[])
            except queue.Empty:continue
        raise InterruptedError('Stopped')
    rows=relevant_sources(query,lookup(query))
    from jarvis_web_search import wants_fresh
    short=' '.join(search_terms(query)[:6])
    if not rows and short and short.casefold()!=query.casefold() and not wants_fresh(query):
        rows=relevant_sources(query,lookup(short))
    source_query=query
    if not rows and not wants_fresh(query):
        rewritten=rewrite_query(api,query,job,hub)
        if rewritten and rewritten.casefold()!=short.casefold():
            rows=relevant_sources(rewritten,lookup(rewritten))
            source_query=rewritten
    if job.cancel.is_set() or hub.stop.is_set():raise InterruptedError('Stopped')
    hub.progress('tool_result',{'name':'web_search','target':query,'result':f'{len(rows)} sources returned'})
    if not rows:
        return {'status':'incomplete','answer':'The web search returned no usable sources. Please try again.'}
    if re.search(r'\b(?:best|compare|comparison|versus|recommend|better)\b',query,re.I):
        from urllib.parse import urlsplit
        def domain(row):return (urlsplit(row['url']).hostname or '').removeprefix('www.')
        domains={domain(r) for r in rows}
        if len(domains)<2 and live_search and not wants_fresh(query):
            extra=relevant_sources(source_query,lookup((source_query+' comparison')[:300]))
            for row in extra:
                if domain(row) and domain(row) not in domains:
                    rows.insert(1,row);domains.add(domain(row));break
        if len(domains)<2:
            sources='\n'.join(f"- {r['title']} — {r['url']}" for r in rows)
            return {'status':'incomplete','answer':'I found only one independent source, so I cannot '
                    'reliably compare options yet.\n\nSources\n'+sources}
        unique=[];remaining=[];seen=set()
        for row in rows:
            host=domain(row)
            if host not in seen:unique.append(row);seen.add(host)
            else:remaining.append(row)
        rows=(unique+remaining)[:6]
    if live_search:rows=add_page_excerpts(rows,source_query,job,hub)
    result=answer(api,job,hub,evidence=rows)
    # Links come from the search results, never from model-generated URLs.
    body=re.sub(r'https?://[^\s)\]>]+', '', result.get('answer','')).strip()
    body=re.sub(r"\bI (?:cannot|can.t|am unable to) (?:execute|run|control|perform) "
                r"[^.!?\n]*(?:workspace|desktop|commands?|actions?|Freefall)[^.!?\n]*[.!?]?\s*",'',body,flags=re.I).strip()
    if not body:body='The search returned the following sources.'
    if re.search(r"\b(?:cannot|can.t|unable to) (?:directly )?(?:access|browse|search|read|view)\b",body,re.I):
        excerpts=[f"- {r['title']}: {r['snippet']}" for r in rows if r.get('snippet')]
        body=('The search returned these excerpts.\n'+'\n'.join(excerpts) if excerpts else
              'I found relevant sources, but their search excerpts lack enough detail for a reliable answer.')
    sources='\n'.join(f"- {r['title']} — {r['url']}" for r in rows[:4])
    return {**result,'answer':(body+'\n\n' if body else '')+'Sources\n'+sources}


def action_gap(text, events, answer):
    """Return the missing outcome. Navigation alone cannot satisfy an interaction."""
    phrase=workspace_task(text)
    from jarvis_freefall_intent import demonstration,desktop_intent
    if demonstration(phrase):
        observations={'desktop_inspect','desktop_look','desktop_query','desktop_read_text','desktop_windows','browser_tabs'}
        good={name for name,value in events.items() if str(value).strip() and not str(value).startswith(('ERROR','Denied','Repeated','No visual answer'))}
        if not observations&good:return 'Demonstrate a real desktop observation before answering.'
        if not (good-observations-{'enable_tool_group','list_capabilities'}):
            return 'Demonstrate another enabled local capability before summarizing.'
        return ''
    match=re.match(r'^(open|launch|navigate|go to|go on|click|type|press|scroll|play|start|send|reply|close|select|drag|pause|switch|fill(?: in| out)?|complete|submit|focus|toggle|expand|collapse|maximize|minimize|restore|copy|organize|upload|download|schedule|reschedule)\b',phrase,re.I)
    if not match and not desktop_intent(phrase):return ''
    verb=match[1].lower() if match else 'desktop'
    valid={key for key,value in events.items() if str(value).strip() and not re.match(
        r'^(?:ERROR|Repeated|Denied|exit=(?!0\b)|No visual answer)',str(value),re.I)}
    actions={'desktop_action','desktop_fill_field','desktop_fill_fields','desktop_control','run_command','run_powershell','run_project','mcp_call'}
    for name,field in (('desktop_windows','operation'),('browser_tabs','selected')):
        if name not in valid:continue
        try:
            import json
            receipt=json.loads(events[name])
            if isinstance(receipt,dict) and receipt.get(field) and receipt.get(field)!='target' and receipt.get('verified'):actions.add(name)
        except (ValueError,TypeError):pass
    if 'desktop_fill_fields' in valid and 'desktop_fill_field' not in valid:
        try:
            import json
            if not json.loads(events['desktop_fill_fields']).get('complete'):
                return 'Some fields were not verified. Inspect the form and complete the remaining fields.'
        except (TypeError,ValueError,AttributeError):pass
    fill_request=bool(re.search(r'\b(?:fill(?: in| out)?|enter|populate)\b.*\b(?:form|application|page|fields?|details?)\b',phrase,re.I))
    if fill_request:
        # Navigation or clicking an empty input is not evidence that the form was filled.
        entered=False
        for name in valid&{'desktop_fill_field','desktop_fill_fields'}:
            try:
                import json
                receipt=json.loads(events[name])
                entered=entered or bool(receipt.get('verified') or receipt.get('complete'))
            except (ValueError,TypeError,AttributeError):pass
        for name,ops in (('desktop_action',{'type','paste'}),('desktop_control',{'select','check','uncheck','toggle'})):
            if name in valid:
                try:
                    import json
                    entered=entered or json.loads(events[name]).get('operation') in ops
                except (ValueError,TypeError,AttributeError):pass
        if not entered:return 'No form input was recorded. Enter the requested information and verify the fields.'
    interaction=False
    if verb in ('open','launch','navigate','go to','go on') and not fill_request:
        interaction=bool(re.search(r'\b(?:and(?: then)?|then|after that)\s+(?:(?:like|please|just)\s+)*'
            r'(?:click|play|type|enter|scroll|select|fill|submit|drag|toggle|expand|collapse|press|interact|explore|mess around)\b',phrase,re.I))
        if interaction:
            actions.discard('desktop_windows');actions.discard('browser_tabs')
            if not actions.intersection(valid):return 'Navigation alone is incomplete. Perform the requested interaction in the opened app and inspect its result.'
        else:actions.update(('open_url','show_visual','open_target'))
    elif verb in ('send','reply'):
        actions={'send_email','reply_email','mcp_call'}
    elif verb=='copy':
        actions.add('workspace_copy')
    elif verb=='organize':
        actions.update(('workspace_copy','workspace_mkdir'))
    if not actions.intersection(valid):
        return 'I did not execute the requested '+verb+' action.'
    if interaction:
        from jarvis_freefall_intent import named_destination,destination_matches
        import json
        destination=named_destination(phrase);titles=[]
        for name in ('desktop_query','desktop_read_text','desktop_inspect'):
            try:
                title=json.loads(events.get(name,'' )).get('window')
                if isinstance(title,str) and title:titles.append(title)
            except (ValueError,TypeError,AttributeError):pass
        if destination and titles and not any(destination_matches(destination,title) for title in titles):
            return 'The observed application does not establish the requested destination '+destination+'. Navigate there and verify the actual page before completing its interaction.'
    if re.search(r'(?im)(?:\byou (?:need to|should|can now|must|can proceed)|\bplease (?:click|press|select)|'
                 r'^\s*(?:1[.)]|-)\s*(?:click|press|select)|\bto complete (?:the|this) task)',answer):
        return 'The response describes steps that still need to be performed.'
    return ''


def reveal_changed_paths(paths, *, popen=subprocess.Popen):
    """Reveal created or modified files in Windows Explorer and return verified paths."""
    existing = []
    for raw in paths or ():
        try:
            p = Path(raw).resolve()
            if p.exists():
                existing.append(p)
        except OSError:
            continue
    if not existing:
        return []
    try:
        if len(existing) == 1:
            target = existing[0]
            args = ['explorer.exe', '/select,' + str(target)] if target.is_file() else ['explorer.exe', str(target)]
            popen(args)
        else:
            folders = list(dict.fromkeys(p.parent if p.is_file() else p for p in existing))
            popen(['explorer.exe', str(folders[0])])
    except OSError:
        return []
    return [str(p) for p in existing]


def workspace_result(result,events,text,*,reveal=False,popen=subprocess.Popen):
    """An execution request cannot succeed without a recorded execution tool result."""
    phrase=clean_lead(text)
    if (re.match(r'^(?:research|investigate|look up|search (?:the (?:web|internet)|online|for)|browse (?:the web|online))\b',phrase,re.I)
            and result.get('status') in ('verified','completed_unverified','completed')):
        if not any(name in events for name in ('web_search','web_search_many','web_fetch','web_links','delegate_research')):
            return {'status':'incomplete','answer':'No web tool ran. The research could not be verified.'}
        if re.search(r'\b(?:what\'?s new|release notes|changelog|summarize)\b', phrase, re.I) and re.search(
                r'\b(?:would you like me to|shall i|should i|want me to)\s+(?:fetch|open|read|check)\b',
                str(result.get('answer', '')), re.I):
            return {**result, 'status': 'incomplete',
                    'answer': 'Research stopped after search without fetching the release notes page.'}
    if result.get('status') in ('verified','completed_unverified','completed') and not result.get('preview_path'):
        gap=action_gap(text,events,result.get('answer',''))
        if gap:return {**result,'status':'incomplete','answer':gap}
    if re.match(r'^(?:go (?:ahead )?and\s+)?(?:run|execute|test)\b',phrase,re.I):
        names={'run_project','run_command','run_powershell'}
        if re.match(r'^(?:go (?:ahead )?and\s+)?test\b',phrase,re.I):names.add('verify')
        if not any(name in names for name in events):
            return {'status':'incomplete','answer':'No execution tool ran. The task was not executed.'}
        failures=[value for name,value in events.items() if name in names and
                  re.search(r'^(?:ERROR:|exit=(?!0\b))',str(value),re.I)]
        if failures and result.get('status') in ('verified','completed_unverified','completed'):
            return {'status':'incomplete','answer':'Execution reported an error. '+str(failures[-1])[:800]}
    if (re.search(r'\b(?:list|show)\s+(?:all\s+)?(?:the\s+)?files\s+(?:in|inside|under)\b',phrase,re.I)
            and result.get('status') in ('verified','completed_unverified','completed')):
        list_err=str(events.get('list_files',''))
        if re.match(r'^ERROR:.*Directory not found',list_err,re.I):
            cleaned=re.sub(r'^ERROR:\s*(?:ValueError:\s*)?','',list_err).strip()
            return {'status':'incomplete','answer':cleaned}
    from jarvis_freefall_browser import maps_navigation_request
    if maps_navigation_request(text) and result.get('status') in ('verified', 'completed_unverified', 'completed'):
        for obs_name in ('desktop_query', 'desktop_read_text', 'desktop_inspect'):
            obs = str(events.get(obs_name, ''))
            if ('google maps' in obs.lower()
                    and re.search(r'\bwalk(?:ing)?\b', obs, re.I)
                    and re.search(r'\b\d+\s*(?:min(?:ute)?s?|hours?|hr)\b', obs, re.I)
                    and re.search(r'\b(?:km|mi|miles?)\b', obs, re.I)):
                result = {**result, 'maps_verified': True}
                break
    if reveal and result.get('changed_paths') and result.get('status') not in ('interrupted', 'cancelled'):
        revealed = reveal_changed_paths(result['changed_paths'], popen=popen)
        if revealed:
            answer = str(result.get('answer', '')).rstrip()
            note = 'Opened File Explorer at ' + ', '.join(revealed) + '.'
            result = {**result, 'revealed_paths': revealed, 'answer': (answer + '\n' + note).strip()}
    return result


def _with_audio_endpoint(fn):
    """Run fn(vol_ptr, vtbl_helper) against Windows Core Audio IAudioEndpointVolume."""
    import ctypes
    import uuid
    from ctypes import POINTER, Structure, c_int, c_long, c_void_p, byref
    from ctypes.wintypes import DWORD

    class _GUID(Structure):
        _fields_ = [
            ('Data1', ctypes.c_ulong), ('Data2', ctypes.c_ushort),
            ('Data3', ctypes.c_ushort), ('Data4', ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_str(cls, s):
            u = uuid.UUID(s)
            d4 = (ctypes.c_ubyte * 8)(*u.bytes[8:])
            return cls(u.time_low, u.time_mid, u.time_hi_version, d4)

    clsid_enum = _GUID.from_str('{BCDE0395-E52F-467C-8E3D-C4579291692E}')
    iid_enum = _GUID.from_str('{A95664D2-9614-4F35-A746-DE8DB63617E6}')
    iid_vol = _GUID.from_str('{5CDF2C82-841E-4546-9722-0CF74078229A}')

    def _vtbl(ptr, idx, restype, *argtypes):
        vt = ctypes.cast(ptr, POINTER(POINTER(c_void_p))).contents
        return ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)(vt[idx])

    ole32 = ctypes.windll.ole32
    init_hr = ole32.CoInitialize(None)
    enum_ptr, dev_ptr, vol_ptr = c_void_p(), c_void_p(), c_void_p()
    try:
        hr = ole32.CoCreateInstance(byref(clsid_enum), None, 1, byref(iid_enum), byref(enum_ptr))
        if hr != 0:
            raise OSError(f'CoCreateInstance failed: 0x{hr & 0xFFFFFFFF:08x}')
        hr = _vtbl(enum_ptr, 4, c_long, c_int, c_int, POINTER(c_void_p))(enum_ptr, 0, 1, byref(dev_ptr))
        if hr != 0:
            raise OSError(f'GetDefaultAudioEndpoint failed: 0x{hr & 0xFFFFFFFF:08x}')
        hr = _vtbl(dev_ptr, 3, c_long, POINTER(_GUID), DWORD, c_void_p, POINTER(c_void_p))(
            dev_ptr, byref(iid_vol), 1, None, byref(vol_ptr))
        if hr != 0:
            raise OSError(f'Activate IAudioEndpointVolume failed: 0x{hr & 0xFFFFFFFF:08x}')
        return fn(vol_ptr, _vtbl)
    finally:
        for ptr in (vol_ptr, dev_ptr, enum_ptr):
            if ptr.value:
                try:
                    _vtbl(ptr, 2, ctypes.c_ulong)(ptr)
                except Exception:
                    pass
        if init_hr in (0, 1):
            ole32.CoUninitialize()


def _read_system_volume():
    """Return (percent_int, is_muted_bool) from Windows Core Audio."""
    import ctypes
    from ctypes import POINTER, c_float, c_long, byref
    from ctypes.wintypes import BOOL

    def _op(vol_ptr, vtbl):
        lvl = c_float()
        hr = vtbl(vol_ptr, 9, c_long, POINTER(c_float))(vol_ptr, byref(lvl))
        if hr != 0:
            raise OSError(f'GetMasterVolumeLevelScalar failed: 0x{hr & 0xFFFFFFFF:08x}')
        muted = BOOL()
        hr2 = vtbl(vol_ptr, 15, c_long, POINTER(BOOL))(vol_ptr, byref(muted))
        if hr2 != 0:
            raise OSError(f'GetMute failed: 0x{hr2 & 0xFFFFFFFF:08x}')
        return max(0, min(100, round(lvl.value * 100))), bool(muted.value)

    return _with_audio_endpoint(_op)


def _write_system_volume(*, percent=None, mute=None):
    """Set master volume percent (0-100) and/or mute state via Windows Core Audio."""
    from ctypes import c_float, c_long, c_void_p
    from ctypes.wintypes import BOOL

    def _op(vol_ptr, vtbl):
        if percent is not None:
            scalar = max(0.0, min(1.0, float(percent) / 100.0))
            hr = vtbl(vol_ptr, 7, c_long, c_float, c_void_p)(vol_ptr, scalar, None)
            if hr != 0:
                raise OSError(f'SetMasterVolumeLevelScalar failed: 0x{hr & 0xFFFFFFFF:08x}')
        if mute is not None:
            hr = vtbl(vol_ptr, 14, c_long, BOOL, c_void_p)(vol_ptr, BOOL(bool(mute)), None)
            if hr != 0:
                raise OSError(f'SetMute failed: 0x{hr & 0xFFFFFFFF:08x}')

    _with_audio_endpoint(_op)


def _handle_volume_request(low):
    """Adjust or query system volume and verify the resulting state by read-back."""
    try:
        before_pct, before_muted = _read_system_volume()
    except Exception as exc:
        detail = str(exc).strip() or type(exc).__name__
        return {'status': 'incomplete', 'answer': f'I could not read the Windows system volume: {detail}'}
    num_match = re.search(r'(\d{1,3})\s*%?', low)
    wants_unmute = bool(re.search(r'\bunmute\b|\bturn\s+on\s+(?:the\s+|my\s+)?(?:sound|audio|speakers?|volume)\b', low))
    wants_mute = (not wants_unmute) and bool(re.search(
        r'\bmute\b|\bsilence\b|\bturn\s+off\s+(?:the\s+|my\s+)?(?:sound|audio|speakers?|volume)\b', low))
    down = bool(re.search(r'\b(?:down|lower|decrease|quieter|softer)\b', low))
    up = bool(re.search(r'\b(?:up|raise|increase|louder)\b', low))
    abs_match = re.search(r'\b(?:to|at)\s+(\d{1,3})\s*%?', low)

    if wants_unmute and not (abs_match or down or up):
        try:
            _write_system_volume(mute=False)
            after_pct, after_muted = _read_system_volume()
        except Exception as exc:
            return {'status': 'incomplete', 'answer': f'I could not unmute Windows system audio: {str(exc).strip() or type(exc).__name__}'}
        if after_muted:
            return {'status': 'incomplete', 'answer': f'Attempted to unmute, but system audio still reports muted ({after_pct}%).'}
        return {'status': 'completed', 'answer': f'Unmuted system volume (currently {after_pct}%).'}
    if wants_mute and not (abs_match or down or up or num_match):
        target_mute = (not before_muted) if 'toggle' in low else True
        try:
            _write_system_volume(mute=target_mute)
            after_pct, after_muted = _read_system_volume()
        except Exception as exc:
            return {'status': 'incomplete', 'answer': f'I could not change Windows mute state: {str(exc).strip() or type(exc).__name__}'}
        if after_muted != target_mute:
            return {'status': 'incomplete', 'answer': f'Could not confirm mute state (volume {after_pct}%, muted={after_muted}).'}
        state_word = 'Muted' if after_muted else 'Unmuted'
        return {'status': 'completed', 'answer': f'{state_word} system volume ({after_pct}%).'}

    mute_arg = False if wants_unmute else (True if wants_mute else None)
    if abs_match or (num_match and not (down or up)):
        target = max(0, min(100, int((abs_match or num_match).group(1))))
        try:
            _write_system_volume(percent=target, mute=mute_arg)
            after_pct, after_muted = _read_system_volume()
        except Exception as exc:
            return {'status': 'incomplete', 'answer': f'I could not set Windows volume to {target}%: {str(exc).strip() or type(exc).__name__}'}
        if abs(after_pct - target) > 2 or (mute_arg is not None and after_muted != mute_arg):
            return {'status': 'incomplete', 'answer': f'Requested {target}% volume, but system reports {after_pct}% (muted={after_muted}).'}
        suffix = ' (muted)' if after_muted else ''
        return {'status': 'completed', 'answer': f'Set system volume to {after_pct}%{suffix}.'}

    if down or up:
        if num_match:
            delta = max(1, min(100, int(num_match.group(1))))
        elif re.search(r'\b(?:a\s+bit|a\s+little|slightly)\b', low):
            delta = 10
        else:
            delta = 15
        target = max(0, before_pct - delta) if down else min(100, before_pct + delta)
        if mute_arg is None and up and before_muted:
            mute_arg = False
        try:
            _write_system_volume(percent=target, mute=mute_arg)
            after_pct, after_muted = _read_system_volume()
        except Exception as exc:
            return {'status': 'incomplete', 'answer': f'I could not adjust Windows system volume: {str(exc).strip() or type(exc).__name__}'}
        if abs(after_pct - target) > 2 or (mute_arg is not None and after_muted != mute_arg):
            return {'status': 'incomplete', 'answer': f'Requested volume {target}%, but system reports {after_pct}% (muted={after_muted}).'}
        direction = 'down' if down else 'up'
        suffix = ' (muted)' if after_muted else ''
        return {'status': 'completed', 'answer': f'Turned volume {direction} from {before_pct}% to {after_pct}%{suffix}.'}

    # Pure volume query
    suffix = ' (muted)' if before_muted else ''
    return {'status': 'completed', 'answer': f'System volume is at {before_pct}%{suffix}.'}


def direct_request(freefall, api, job, hub):
    """Handle deterministic desktop/system requests without an LLM round-trip."""
    from jarvis_freefall_conversation import clean_lead
    from jarvis_freefall_plan import _SEPARATOR
    text = clean_lead(getattr(job, 'text', '') or '')
    if not text:
        return None
    low = text.lower().rstrip('?.!')
    # Never hijack explanatory, hypothetical, or prohibition requests into system actions.
    if re.match(r'^(?:how (?:do|can|should|would|to)\b|why\b|explain\b|tell me how\b|'
                r'(?:can|could|would) you (?:tell me|explain|show me) how\b|'
                r'if i (?:want(?:ed)?|need(?:ed)?) to\b|'
                r'(?:do not|don\'?t|never|please don\'?t|i don\'?t want to)\b|'
                r'stop\s+(?:opening|launching|deleting|removing|muting|closing|playing|changing|turning|running|sending|renaming)\b)', low):
        return None

    # Compute simple arithmetic locally, without launching a shell or an LLM.
    if re.match(r'^(?:(?:open|launch|start)\s+(?:the\s+)?calculator\s+and\s+)?(?:calculate|compute)\b', low):
        # Reject multi-action requests like "calculate 15*12 and enter it into the doc".
        if not re.search(r'\b(?:and|then|after that)\s+(?:enter|type|put|paste|save|write|send|open|click|fill)\b', low):
            match = re.search(r'(?<![\w.])(-?\d+(?:\.\d+)?)\s*([+*/×÷-])\s*(-?\d+(?:\.\d+)?)(?![\w.])', text)
            if match:
                from decimal import Decimal, DivisionByZero, InvalidOperation
                a, op, b = match.groups()
                try:
                    left, right = Decimal(a), Decimal(b)
                    value = {'+': lambda: left + right, '-': lambda: left - right,
                             '*': lambda: left * right, '×': lambda: left * right,
                             '/': lambda: left / right, '÷': lambda: left / right}[op]()
                    return {'status': 'completed', 'answer': f'{a} {op} {b} = {value}'}
                except (DivisionByZero, InvalidOperation, ZeroDivisionError):
                    return {'status': 'incomplete', 'answer': 'That calculation is undefined.'}
    elif re.match(r'^what(?:\'?s| is)\s+', low):
        from jarvis_fast_math import answer as fast_math_answer
        math_res = fast_math_answer(text)
        if math_res is not None:
            return {'status': 'completed' if math_res['status'] == 'verified' else math_res['status'],
                    'answer': math_res['answer']}

    if re.search(r'\b(?:largest|biggest)\s+files\b', low):
        if _SEPARATOR.search(text):
            return None
        match = re.search(r'\b(?:in|under|inside)\s+["\']?([a-zA-Z]:\\[^"\'\r\n]*?)(?:["\']|\s+(?:recursively|recursive|including subdirectories|root only)\b|[?.!]*$)', text, re.I)
        if not match:
            return {'status': 'incomplete', 'answer': 'Please name the full directory path.'}
        root = Path(match.group(1).strip().rstrip('?.!'))
        count_match = re.search(r'\b(?:top\s+)?(\d+)\s+(?:largest|biggest)', low)
        count = min(100, max(1, int(count_match.group(1)))) if count_match else 5
        recursive = bool(re.search(r'\b(?:recursiv\w*|including sub(?:directories|folders))\b', low))
        try:
            if not root.is_dir():raise ValueError('Directory does not exist')
            import heapq
            errors = []
            def files():
                if recursive:
                    for folder, dirs, names in os.walk(root, followlinks=False, onerror=lambda exc: errors.append(str(exc))):
                        for name in names:
                            yield Path(folder) / name
                else:
                    yield from root.iterdir()
            def sizes():
                for path in files():
                    try:
                        if path.is_file() and not path.is_symlink():yield (path.stat().st_size, str(path))
                    except OSError as exc:errors.append(str(exc))
            rows = heapq.nlargest(count, sizes())
            scope = 'recursive' if recursive else 'root only'
            answer = f'Largest files in {root} ({scope}):\n' + '\n'.join(f'{path}: {size} bytes' for size, path in rows)
            if errors:answer += f'\nIncomplete: {len(errors)} entries could not be inspected.'
            return {'status': 'incomplete' if errors else 'completed', 'answer': answer}
        except (OSError, ValueError) as exc:
            return {'status': 'incomplete', 'answer': f'Could not list files: {exc}'}

    # Create/write a simple text file directly on the user's Windows Desktop and reveal it.
    desktop_file = re.match(
        r'^(?:create|make|write)\s+(?:a\s+)?(?:new\s+)?(?:text\s+)?file\s+(?:(?:called|named)\s+)?["\']?([^"\'\r\n\\/]+?)["\']?\s+'
        r'(?:on|to)\s+(?:my|the)\s+desktop\s+(?:that\s+says|with(?:\s+the)?\s+(?:text|content)|saying)\s+(?:["\'](.+?)["\']|(.+?))$',
        text.rstrip(' .!?'), re.I)
    if desktop_file and getattr(freefall, 'tool_options', {}).get('write', True) and getattr(freefall, 'allow_control', False):
        name, q_content, u_content = desktop_file.groups()
        content = (q_content if q_content is not None else (u_content or '')).strip()
        name = name.strip().strip('"\'').rstrip('?.!')
        if content and not (u_content and _SEPARATOR.search(u_content)) and name and not Path(name).is_absolute() and '..' not in Path(name).parts:
            desktop_dir = (Path(os.environ.get('USERPROFILE') or Path.home()) / 'Desktop').resolve()
            if desktop_dir.is_dir():
                target = (desktop_dir / name).resolve()
                if desktop_dir in target.parents:
                    try:
                        target.write_text(content, encoding='utf-8')
                        if target.is_file() and target.read_text(encoding='utf-8') == content:
                            popen = getattr(freefall, 'popen', subprocess.Popen)
                            revealed = reveal_changed_paths([target], popen=popen)
                            extra = f' Opened File Explorer at {target}.' if revealed else ''
                            return {'status': 'completed', 'answer': f'Created {target} with "{content}".{extra}'}
                        return {'status': 'incomplete', 'answer': f'Could not verify {target} on disk.'}
                    except OSError as exc:
                        return {'status': 'incomplete', 'answer': f'Could not create {target}: {exc}'}

    # Safe filesystem rename/delete with explicit confirmation and on-disk verification.
    if re.match(r'^(?:confirm\s+)?(?:rename|delete|remove)\b', low) and not _SEPARATOR.search(text) and not re.search(r'\b(?:window|tab|app|browser|note|email|mail|chat|conversation)\b', low):
        def _resolve_allowed(raw_path):
            cleaned = raw_path.strip().strip('"\'').rstrip('?.!')
            p = Path(cleaned)
            repo_root = Path(__file__).resolve().parent
            allowed_roots = [repo_root, (repo_root / 'jarvis-data' / 'workspace').resolve(), Path(r'E:\workspace').resolve()]
            if p.is_absolute():
                resolved = p.resolve()
                if any(resolved == r or r in resolved.parents for r in allowed_roots):
                    return resolved
                return None
            for base in [Path(r'E:\workspace').resolve(), (repo_root / 'jarvis-data' / 'workspace').resolve(), repo_root]:
                candidate = (base / p).resolve()
                if candidate.exists() and any(r in candidate.parents for r in allowed_roots):
                    return candidate
            return None

        rename_match = re.search(r'\brename\s+["\']?([^"\'\r\n]+?)["\']?\s+(?:to|as)\s+["\']?([^"\'\r\n]+?)["\']?$', text, re.I)
        if rename_match:
            src_raw, dst_raw = rename_match.groups()
            src = _resolve_allowed(src_raw)
            if src is None:
                return {'status': 'incomplete', 'answer': f'Cannot rename: {src_raw} is outside allowed folders.'}
            if not src.exists():
                return {'status': 'incomplete', 'answer': f'Cannot rename: {src} does not exist.'}
            dst_clean = dst_raw.strip().strip('"\'').rstrip('?.!')
            dst_path = Path(dst_clean)
            dst = _resolve_allowed(str(src.parent / dst_path))
            if dst is None:
                return {'status': 'incomplete', 'answer': f'Cannot rename: {dst_raw} is outside allowed folders.'}
            if dst.exists():
                return {'status': 'incomplete', 'answer': f'Cannot rename: destination {dst} already exists.'}
            try:
                src.rename(dst)
                if not src.exists() and dst.exists():
                    return {'status': 'completed', 'answer': f'Done. Renamed {src} to {dst}.'}
                return {'status': 'incomplete', 'answer': f'Rename could not be verified on disk for {src}.'}
            except OSError as exc:
                return {'status': 'incomplete', 'answer': f'Could not rename {src}: {exc}'}

        del_match = re.search(r'\b(?:confirm\s+)?(?:delete|remove)\s+(?:the\s+(?:file|folder|directory)\s+)?["\']?([^"\'\r\n]+?)["\']?$', text, re.I)
        if del_match:
            target_raw = del_match.group(1)
            target = _resolve_allowed(target_raw)
            if target is None:
                return {'status': 'incomplete', 'answer': f'Cannot delete: {target_raw} is outside allowed folders.'}
            if not target.exists():
                return {'status': 'incomplete', 'answer': f'Cannot delete: {target} does not exist.'}
            confirmed = bool(re.match(r'^confirm\s+(?:delete|remove)\s+', low)) or bool(getattr(job, 'confirmed', False))
            if not confirmed:
                return {'status': 'incomplete', 'answer': f'Confirmation required before deleting {target}. Reply with "confirm delete {target}" to proceed.'}
            try:
                if target.is_dir():
                    import shutil
                    shutil.rmtree(target)
                else:
                    target.unlink()
                if not target.exists():
                    return {'status': 'completed', 'answer': f'Done. Deleted {target}.'}
                return {'status': 'incomplete', 'answer': f'Delete could not be verified on disk: {target} still exists.'}
            except OSError as exc:
                return {'status': 'incomplete', 'answer': f'Could not delete {target}: {exc}'}

    # 1. Open windows list
    if re.search(r'\b(?:which|what)\s+windows\s+are\s+open\b|\blist\s+(?:the\s+)?open\s+windows\b', low) and not _SEPARATOR.search(text):
        try:
            import ctypes
            u32 = ctypes.windll.user32
            titles = []
            def _enum_cb(hwnd, _):
                if u32.IsWindowVisible(hwnd):
                    length = u32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        u32.GetWindowTextW(hwnd, buf, length + 1)
                        title = buf.value.strip()
                        if title and title != 'JARVIS floating replies':
                            titles.append(title)
                return True
            cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            u32.EnumWindows(cb_type(_enum_cb), 0)
            if not titles:
                return {'status': 'completed', 'answer': 'No other windows are currently open.'}
            return {'status': 'completed', 'answer': 'Open windows: ' + '; '.join(titles[:15])}
        except Exception as exc:
            return {'status': 'incomplete', 'answer': f'Could not list open windows: {exc}'}

    # 2. Minimize everything (and optionally restore)
    if re.search(r'\bminimize\s+(?:everything|all(?:\s+windows)?)\b', low) and (
            not _SEPARATOR.search(text)
            or re.fullmatch(r'minimize\s+(?:everything|all(?:\s+windows)?)\s+(?:and\s+(?:then\s+)?|then\s+)restore(?:\s+(?:it|them|everything|all(?:\s+windows)?))?', low)):
        try:
            import ctypes
            u32 = ctypes.windll.user32
            VK_LWIN, VK_D, KEYEVENTF_KEYUP = 0x5B, 0x44, 0x0002
            def _win_d():
                u32.keybd_event(VK_LWIN, 0, 0, 0)
                u32.keybd_event(VK_D, 0, 0, 0)
                u32.keybd_event(VK_D, 0, KEYEVENTF_KEYUP, 0)
                u32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)
            _win_d()
            if re.search(r'\brestore\b', low):
                time.sleep(0.5)
                _win_d()
                return {'status': 'completed', 'answer': 'Minimized all windows and restored them.'}
            return {'status': 'completed', 'answer': 'Minimized all windows.'}
        except Exception as exc:
            return {'status': 'incomplete', 'answer': f'Could not minimize windows: {exc}'}

    # 3. Battery level and/or free disk space (only for status queries, never code filenames)
    if (not re.search(r'\b[\w.-]+\.(?:py|js|ts|md|txt|json|csv|ps1)\b', low)
            and re.search(r'\b(?:battery\s+(?:level|status|percent|percentage)|how\s+much\s+battery|my\s+battery|free\s+disk\s+space|disk\s+space|storage\s+space\s+left)\b', low)
            and (not _SEPARATOR.search(text)
                 or re.fullmatch(r'(?:check|show|get|tell me)\s+(?:my\s+)?battery(?:\s+level)?\s+and\s+(?:free\s+)?disk\s+space(?:\s+on\s+[a-z]:)?', low))):
        parts = []
        if 'battery' in low:
            try:
                import ctypes
                class _PowerStatus(ctypes.Structure):
                    _fields_ = [
                        ('ACLineStatus', ctypes.c_byte),
                        ('BatteryFlag', ctypes.c_byte),
                        ('BatteryLifePercent', ctypes.c_byte),
                        ('SystemStatusFlag', ctypes.c_byte),
                        ('BatteryLifeTime', ctypes.c_ulong),
                        ('BatteryFullLifeTime', ctypes.c_ulong),
                    ]
                st = _PowerStatus()
                if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
                    pct = st.BatteryLifePercent
                    ac = 'plugged in' if st.ACLineStatus == 1 else 'on battery'
                    if pct == 255:
                        parts.append(f'No battery detected ({ac}).')
                    else:
                        parts.append(f'Battery is at {pct}% ({ac}).')
            except Exception as exc:
                parts.append(f'Could not read battery status: {exc}')
        if 'disk' in low or 'space' in low:
            try:
                import shutil
                m = re.search(r'\b([a-z]):', low)
                drive = f'{m.group(1).upper()}:\\' if m else 'E:\\'
                usage = shutil.disk_usage(drive)
                free_gb = usage.free / (1024 ** 3)
                total_gb = usage.total / (1024 ** 3)
                parts.append(f'Drive {drive} has {free_gb:.1f} GB free of {total_gb:.1f} GB.')
            except Exception as exc:
                parts.append(f'Could not read disk space: {exc}')
        if parts:
            return {'status': 'completed', 'answer': ' '.join(parts)}

    # 4. Volume control / mute (Core Audio COM with read-back verification)
    vol_low = re.sub(r'\bvolum\b', 'volume', re.sub(r'\bturm\b', 'turn', low))
    if (not re.search(r'\b(?:how (?:would|do|can|should|to)|if i wanted to|do not|don\'?t|never|tell me how|explain how|volume\s+of)\b', vol_low)
            and (not _SEPARATOR.search(vol_low)
                 or re.fullmatch(r'(?:turn|set|put|bring|lower|raise|increase|decrease|adjust)\s+(?:the\s+|my\s+)?(?:system\s+|master\s+)?(?:volume|audio|sound|speakers?)\s+(?:down|up|to\s+\d{1,3}\s*%?|at\s+\d{1,3}\s*%?)(?:\s+a\s+(?:bit|little))?(?:\s+and\s+(?:un)?mute(?:\s+(?:it|the\s+(?:audio|sound|volume|speakers?)))?)', vol_low))
            and (re.search(r'\b(?:(?:what(?:\'s| is)|check|get|show)\s+(?:the\s+)?(?:system\s+|current\s+)?volume(?:\s+level)?|volume\s+level)\b', vol_low)
                 or re.search(
                     r'\b(?:(?:turn|set|put|bring|adjust|change|raise|lower|increase|decrease|crank)\s+(?:the\s+|my\s+)?(?:system\s+|master\s+)?(?:volume|audio|sound|speakers?)'
                     r'|(?:turn|bring|crank)\s+(?:down|up)\s+(?:the\s+|my\s+)?(?:system\s+|master\s+)?(?:volume|audio|sound|speakers?)'
                     r'|turn\s+(?:off|on)\s+(?:the\s+|my\s+)?(?:system\s+|master\s+)?(?:volume|audio|sound|speakers?)'
                     r'|silence\s+(?:the\s+|my\s+)?(?:system|audio|sound|speakers?|pc|computer|laptop)'
                     r'|make\s+it\s+(?:a\s+(?:bit|little)\s+|slightly\s+)?(?:quieter|softer|louder)'
                     r'|(?:system\s+)?volume\s+(?:to|down|up|\d{1,3}\s*%?)'
                     r'|(?:un)?mute(?:\s+(?:the\s+|my\s+)?(?:system|volume|audio|sound|pc|computer|laptop|speakers?))?)\b',
                     vol_low))):
        try:
            return _handle_volume_request(vol_low)
        except Exception as exc:
            return {'status': 'incomplete', 'answer': f'Could not adjust or verify system volume: {exc}'}

    # 5. Show hidden tray icons
    if re.search(r'\b(?:show\s+hidden\s+tray\s+icons|open\s+(?:the\s+)?(?:system\s+)?tray(?:\s+overflow)?)\b', low) and not _SEPARATOR.search(text):
        try:
            import ctypes
            u32 = ctypes.windll.user32
            VK_LWIN, VK_B, VK_RETURN, KEYEVENTF_KEYUP = 0x5B, 0x42, 0x0D, 0x0002
            u32.keybd_event(VK_LWIN, 0, 0, 0)
            u32.keybd_event(VK_B, 0, 0, 0)
            u32.keybd_event(VK_B, 0, KEYEVENTF_KEYUP, 0)
            u32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.2)
            u32.keybd_event(VK_RETURN, 0, 0, 0)
            u32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)
            return {'status': 'completed', 'answer': 'Opened the system tray overflow.'}
        except Exception as exc:
            return {'status': 'incomplete', 'answer': f'Could not open system tray: {exc}'}

    return None
