"""Extra tools for the interactive local assistant."""
import ipaddress
import json
import platform
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from jarvis_runtime import inventory,resolve_argv,run as run_local,failure_hint
from jarvis_code_checks import check_source,api_outline

from agent import Workspace, clip, spec, digest
from jarvis_mcp import request as mcp_request


def broad_test_command(argv):
    """Identify common whole-suite commands proposed by the model."""
    args=[str(x).lower() for x in argv]
    if 'unittest' in args:
        tail=args[args.index('unittest')+1:]
        if 'discover' in tail:
            return not ('-p' in tail and tail.index('-p')+1<len(tail) and
                        '*' not in tail[tail.index('-p')+1] and '?' not in tail[tail.index('-p')+1])
        return not any(x.startswith('test_') or '.test_' in x or x.endswith('.py') for x in tail)
    if 'pytest' in args or (args and Path(args[0]).stem in ('pytest','py.test')):
        tail=args[args.index('pytest')+1:] if 'pytest' in args else args[1:]
        return not any(x.endswith('.py') or '::' in x or x.startswith('test_') for x in tail)
    return False


def tools_for(commands=False, web=False, servers=None, desktop=False):
    tools=[spec('system_info','Read basic local system and workspace information.',{},[]),
           spec('runtime_inventory','Find installed Python interpreters, pip, PowerShell, Git and Node. Use before installing dependencies.',{},[]),
           spec('inspect_api','Read public Python function signatures and class methods without executing the module.',{'path':'string'},['path']),
           spec('list_capabilities','List enabled tools, configured MCP servers and built-in workflows.',{},[]),
           spec('email_status','Check which email accounts are configured and can send.',{},[])]
    research=spec('delegate_research','Assign up to three independent read-only research questions to local agents. Use for complex work with separable investigation.',
                  {'questions':'array'},['questions'])
    research['function']['parameters']['properties']['questions']['items']={'type':'string'}
    tools.append(research)
    from jarvis_connectors import email_availability
    email=email_availability(servers or {})
    if any(p['send_enabled'] for p in email.values()):
        tools.append(spec('send_email','Send an email using a connected account. The user approves the send in the browser.',
                          {'to':'string','subject':'string','body':'string','provider':'string'},
                          ['to','subject','body']))
    if commands:
        command=spec('run_command','Run an argv command in the workspace without a shell. Runs with your OS privileges.',
                     {'argv':'array','cwd':'string','timeout':'integer'},['argv'])
        command['function']['parameters']['properties']['argv']['items']={'type':'string'}
        tools.append(command)
        tools.append(spec('run_powershell','Run a PowerShell script with the user account privileges. The working directory may be an absolute path such as E:\\LocalAI.',
                          {'script':'string','cwd':'string','timeout':'integer'},['script']))
    if web:
        tools.extend([spec('web_search','Search public web sources. Recent and news queries require dated results.',{'query':'string'},['query']),
                      spec('web_fetch','Read text from a public HTTP or HTTPS page.',{'url':'string'},['url'])])
    if desktop:
        tools.extend([
            spec('desktop_inspect','Inspect active Windows window and save a local screenshot. Returns accessible controls and screen coordinates.',{},[]),
            spec('desktop_action','Control the Windows desktop. Inspect first. Operations are click, move, scroll, type, key, hotkey.',
                 {'op':'string','x':'integer','y':'integer','text':'string','keys':'array','amount':'integer'},['op'])])
        tools[-1]['function']['parameters']['properties']['keys']['items']={'type':'string'}
    if servers:
        tools.extend([spec('mcp_list','List MCP tools. Use offset for more results or tool for its input schema.',{'server':'string','tool':'string','offset':'integer'},['server']),
                      spec('mcp_call','Call a configured MCP tool. Arguments must be a JSON object.',
                           {'server':'string','tool':'string','arguments_json':'string'},
                           ['server','tool','arguments_json'])])
    return tools


def public_url(url):
    if not isinstance(url,str) or len(url)>2000:raise ValueError('Invalid URL')
    parts=urllib.parse.urlsplit(url)
    if parts.scheme not in ('http','https') or not parts.hostname or parts.username or parts.password:
        raise ValueError('Public HTTP or HTTPS URL required')
    if parts.port not in (None,80,443):raise ValueError('Only public web ports are supported')
    addresses=socket.getaddrinfo(parts.hostname,parts.port or (443 if parts.scheme=='https' else 80),
                                 type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError('Private and local addresses are not supported')
    return url


class PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        public_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)


class Page(HTMLParser):
    def __init__(self):
        super().__init__();self.text=[];self.links=[];self.skip=0;self.anchor=None
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag in ('script','style','noscript'):self.skip+=1
        if tag=='a' and 'result__a' in (attrs.get('class') or '').split():
            self.anchor={'url':attrs.get('href',''),'title':''}
        if tag in ('p','div','br','li','h1','h2','h3'):self.text.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','noscript') and self.skip:self.skip-=1
        if tag=='a' and self.anchor:
            self.links.append(self.anchor);self.anchor=None
    def handle_data(self,data):
        if not self.skip:self.text.append(data)
        if self.anchor:self.anchor['title']+=data


def fetch(url):
    public_url(url)
    opener=urllib.request.build_opener(PublicRedirect())
    req=urllib.request.Request(url,headers={'User-Agent':'JarvisLocal/1.0','Accept':'text/html,text/plain'})
    with opener.open(req,timeout=15) as response:
        content=response.read(256001)
        if len(content)>256000:content=content[:256000]
        charset=response.headers.get_content_charset() or 'utf8'
    return content.decode(charset,'replace')


def search_links(query):
    if not isinstance(query,str) or not query.strip() or len(query)>300:raise ValueError('Invalid search query')
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from jarvis_web_search import row,rank_results
    import xml.etree.ElementTree as ET
    params=urllib.parse.urlencode({'q':query})
    def duckduckgo():
        page=Page();page.feed(fetch('https://html.duckduckgo.com/html/?'+params));results=[]
        for link in page.links[:10]:
            url=urllib.parse.urljoin('https://duckduckgo.com',link['url'])
            dest=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get('uddg',[url])[0]
            results.append(row(link['title'].strip(),dest,provider='duckduckgo'))
        return results
    def bing():
        root=ET.fromstring(fetch('https://www.bing.com/search?'+params+'&format=rss'))
        return [row(i.findtext('title'),i.findtext('link'),i.findtext('description'),
                    i.findtext('pubDate'),'bing') for i in root.findall('.//item')[:10]]
    lists=[]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in as_completed([pool.submit(duckduckgo),pool.submit(bing)]):
            try:lists.append(future.result())
            except (OSError,ValueError,ET.ParseError):pass
    return rank_results(lists,False)


class JarvisWorkspace(Workspace):
    def __init__(self,*args,commands=False,web=False,servers=None,desktop=False,external_approval=None,**kwargs):
        # Notes are local to the assistant state. Other tools use explicit gates.
        kwargs.setdefault('approval',lambda _:True)
        super().__init__(*args,**kwargs)
        self.commands=commands;self.web=web;self.servers=servers or {};self.command_used=False
        self.desktop=desktop;self.external_approval=external_approval
        self.failed_commands={}
        self.scoped_verify=bool(self.verify_argv and len(self.verify_argv)>1 and
                                Path(self.verify_argv[1]).name=='jarvis_verify.py')

    def _call(self,n,a):
        if n=='delegate_research':
            if not getattr(self,'research',None):raise ValueError('Research agents are unavailable in this session')
            return json.dumps(self.research.run(a['questions']),ensure_ascii=False)
        if n=='email_status':
            from jarvis_connectors import email_availability
            return json.dumps({'accounts':email_availability(self.servers),
                'setup':'Run jarvis_connectors.py login gmail or outlook with --allow-send to enable sending.'})
        if n=='send_email':
            from jarvis_connectors import email_availability
            accounts=email_availability(self.servers)
            enabled=[p for p,v in accounts.items() if v['send_enabled']]
            provider=a.get('provider') or (enabled[0] if len(enabled)==1 else '')
            if provider not in enabled:raise ValueError('Select a send-enabled email provider from email_status')
            if not self.external_approval or not self.external_approval(provider,provider+'_send',a):
                return 'Denied. External action was not approved.'
            arguments={k:a[k] for k in ('to','subject','body')}
            return clip(json.dumps(mcp_request(self.servers,provider,'tools/call',
                {'name':provider+'_send','arguments':arguments},self.root),ensure_ascii=False),6000)
        if n in ('read_file','inspect_api'):
            path=self.path(a['path'])
            if not path.is_file():
                import difflib
                files=[p.relative_to(self.root).as_posix() for p in self.files(self.root)]
                name=path.name.casefold()
                matches=difflib.get_close_matches(name,[Path(p).name.casefold() for p in files],n=4,cutoff=.55)
                suggestions=[p for p in files if Path(p).name.casefold() in matches][:6]
                return ('ERROR: File does not exist. '+
                    ('Possible paths: '+', '.join(suggestions)+'. ' if suggestions else '')+
                    'Use search or locate to find the defining module. The search tool does not require search.py.')
        if n=='verify':
            # Automatic checks receive only changed paths. Explicit verifier commands stay intact.
            argv=self.verify_argv
            if argv and len(argv)>1 and Path(argv[1]).name=='jarvis_verify.py':
                if not self.changed:return 'No changed files to verify.'
                if self.verified and self.verified['hashes']==self.snapshot():
                    return f"exit={self.verified['exit']}\n"+self.verified['output']
                self.verify_argv=[*argv,'--changed',*self.changed]
                try:return super()._call(n,a)
                finally:self.verify_argv=argv
        if n=='list_capabilities':
            from jarvis_capabilities import capability_report
            report=capability_report(self.allow_write,bool(self.verify_argv),self.commands,self.web,self.servers)
            return json.dumps({'tools':[t['name'] for t in report['tools']],
                               'mcp_servers':report['mcp_servers'],'workflows':report['workflows'],
                               'skills':report['skills'],'web_providers':report['web_providers']},ensure_ascii=False)
        if n=='system_info':
            return json.dumps({'platform':platform.platform(),'python':sys.version.split()[0],
                               'workspace':str(self.root),'commands':self.commands,'web':self.web,
                               'mcp_servers':sorted(self.servers)})
        if n=='inspect_api':
            path=self.path(a['path'])
            if path.suffix.lower()!='.py':raise ValueError('Select a Python file')
            _,source=self.read(path)
            return api_outline(source)+'\nUse read_file before editing.'
        if n=='runtime_inventory':
            return json.dumps(inventory(str(self.root)),ensure_ascii=False)
        if n in ('edit_file','write_file') and str(a.get('path','')).lower().endswith('.py'):
            path=a['path'];p=self.path(path);previous=''
            if n=='edit_file' and p.is_file():
                _,previous=self.read(p)
                if self.read_hash.get(str(p))!=digest(previous.encode('utf8')):
                    return super()._call(n,a)
                from context_windows import exact_replace
                old,new=a['old'],a['new']
                if '\r\n' in previous and '\r\n' not in old:
                    old=old.replace('\n','\r\n');new=new.replace('\r\n','\n').replace('\n','\r\n')
                source=exact_replace(previous,old,new,a.get('line'))
            elif n=='write_file':source=a['content']
            else:return super()._call(n,a)
            error=check_source(self.root,path,source,previous)
            if error:raise ValueError(error)
            result=super()._call(n,a)
            self.failed_commands.clear()
            return result
        if n in ('run_command','run_powershell'):
            if not self.commands:raise ValueError('Command execution is disabled')
            seconds=a.get('timeout',60)
            if n=='run_powershell':
                script=a.get('script')
                if not isinstance(script,str) or not script.strip() or len(script)>30000:
                    raise ValueError('Provide a PowerShell script of up to 30000 characters')
                import shutil
                exe=shutil.which('pwsh') or shutil.which('powershell.exe')
                if not exe:raise ValueError('PowerShell is unavailable on this system')
                import base64
                preamble='[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); $OutputEncoding = [Console]::OutputEncoding; '
                encoded=base64.b64encode((preamble+script).encode('utf-16le')).decode('ascii')
                argv=[exe,'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded]
            else:argv=a.get('argv')
            if (not isinstance(argv,list) or not 1<=len(argv)<=64
                    or not all(isinstance(x,str) and x and '\x00' not in x for x in argv)
                    or type(seconds) is not int or not 1<=seconds<=120):
                raise ValueError('Use a nonempty argv array and timeout 1-120')
            full_requested=bool(re.search(
                r'\b(?:all|full|entire|whole|complete|run|execute|check|verify)\b.{0,30}\b(?:tests?|suite|pytest|unittest)\b',
                getattr(self,'task',''),re.I))
            if broad_test_command(argv) and not full_requested:
                raise ValueError('This runs the whole test suite. Use verify for scoped checks or name a specific test file.')
            location=a.get('cwd','.')
            cwd=Path(location).resolve() if n=='run_powershell' and Path(location).is_absolute() else self.path(location)
            if not cwd.is_dir():raise ValueError('Working directory not found')
            if n=='run_command':argv=resolve_argv(argv,cwd)
            if Path(argv[0]).stem.lower().startswith('python') and '-c' in argv:
                if argv.index('-c')+1>=len(argv):
                    raise ValueError('Python -c requires one source argument. Use edit_file for workspace edits.')
                source=argv[argv.index('-c')+1]
                error=check_source(cwd,'_jarvis_probe.py',source)
                if error:
                    raise ValueError(error+'. For workspace edits use read_file and edit_file. '
                                     'For Python -c pass one valid Python source argument, or run a script file.')
            key=json.dumps([str(cwd),argv],ensure_ascii=False)
            if key in self.failed_commands:
                return 'ERROR: Same command already failed. '+self.failed_commands[key]+' Change the command or environment before retrying.'
            self.command_used=True
            try:
                python_dir=None
                if n=='run_powershell':
                    from jarvis_runtime import discover_python
                    _,selected=discover_python(str(self.root.resolve()))
                    if selected:python_dir=Path(selected['exe']).parent
                code,text=run_local(argv,cwd,seconds,python_dir)
            finally:
                # Retain current read receipts when the command left those files unchanged.
                for path,revision in list(self.read_hash.items()):
                    try:unchanged=digest(Path(path).read_bytes())==revision
                    except OSError:unchanged=False
                    if not unchanged:self.read_hash.pop(path,None)
                self.verified=None;self.epoch+=1;self.index_dirty=True
            hint=failure_hint(text)
            if code!=0:self.failed_commands[key]=hint or str(code)
            return f'exit={code}\n'+text+('\nRecovery: '+hint if hint else '')
        if n in ('web_search','web_fetch'):
            if not self.web:raise ValueError('Web access is disabled')
            if n=='web_search':
                from jarvis_web_search import search
                return json.dumps(search(a['query'],search_links),ensure_ascii=False)
            text=fetch(a['url']);page=Page();page.feed(text)
            return clip(' '.join(''.join(page.text).split()),6000)
        if n in ('desktop_inspect','desktop_action'):
            if not self.desktop:raise ValueError('Desktop control is disabled')
            import jarvis_desktop
            if n=='desktop_inspect':return json.dumps(jarvis_desktop.inspect(self.state),ensure_ascii=False)
            result=jarvis_desktop.action(**a)
            return json.dumps(result)
        if n in ('mcp_list','mcp_call'):
            server=a['server']
            if n=='mcp_list':method,params='tools/list',{}
            else:
                arguments=json.loads(a['arguments_json'])
                if not isinstance(arguments,dict):raise ValueError('MCP arguments must be an object')
                from jarvis_connectors import builtin_readonly
                if not builtin_readonly(self.servers.get(server,{}),a['tool']):
                    if not self.external_approval or not self.external_approval(server,a['tool'],arguments):
                        return 'Denied. External action was not approved.'
                method,params='tools/call',{'name':a['tool'],'arguments':arguments}
                self.command_used=True
            try:
                result=mcp_request(self.servers,server,method,params,self.root,**({'paginate':True} if n=='mcp_list' else {}))
                if n=='mcp_list':
                    items=result.get('tools',[])
                    name=a.get('tool')
                    if name:
                        matches=[t for t in items if t.get('name')==name]
                        if not matches:raise ValueError('MCP tool not found: '+str(name))
                        encoded=json.dumps(matches[0],ensure_ascii=False)
                        if len(encoded)>5500:raise ValueError('MCP tool schema exceeds the context limit')
                        return encoded
                    offset=a.get('offset',0)
                    if type(offset) is not int or not 0<=offset<=len(items):raise ValueError('Invalid MCP tool offset')
                    rows=[];i=offset
                    while i<len(items) and len(rows)<12:
                        row=items[i]
                        compact={'name':str(row.get('name','')),'description':str(row.get('description',''))[:250]}
                        if len(json.dumps(rows+[compact],ensure_ascii=False))>5000:break
                        rows.append(compact);i+=1
                    return json.dumps({'tools':rows,'next_offset':i if i<len(items) else None,
                                       'server_truncated':bool(result.get('nextCursor'))},ensure_ascii=False)
                return clip(json.dumps(result,ensure_ascii=False),6000)
            finally:
                if n=='mcp_call':
                    self.read_hash.clear();self.verified=None;self.epoch+=1;self.index_dirty=True
        return super()._call(n,a)
