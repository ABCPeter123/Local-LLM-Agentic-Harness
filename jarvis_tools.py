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

from agent import Workspace, clip, spec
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


def tools_for(commands=False, web=False, servers=None):
    tools=[spec('system_info','Read basic local system and workspace information.',{},[])]
    if commands:
        command=spec('run_command','Run an argv command in the workspace without a shell. Runs with your OS privileges.',
                     {'argv':'array','cwd':'string','timeout':'integer'},['argv'])
        command['function']['parameters']['properties']['argv']['items']={'type':'string'}
        tools.append(command)
    if web:
        tools.extend([spec('web_search','Search the public web for a query.',{'query':'string'},['query']),
                      spec('web_fetch','Read text from a public HTTP or HTTPS page.',{'url':'string'},['url'])])
    if servers:
        tools.extend([spec('mcp_list','List tools on a configured MCP server.',{'server':'string'},['server']),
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
    page=Page();page.feed(fetch('https://html.duckduckgo.com/html/?'+urllib.parse.urlencode({'q':query})))
    results=[]
    for link in page.links[:8]:
        url=urllib.parse.urljoin('https://duckduckgo.com',link['url'])
        dest=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get('uddg',[url])[0]
        results.append({'title':link['title'].strip()[:200],'url':dest})
    return results


class JarvisWorkspace(Workspace):
    def __init__(self,*args,commands=False,web=False,servers=None,**kwargs):
        # Notes are local to the assistant state. Other tools use explicit gates.
        kwargs.setdefault('approval',lambda _:True)
        super().__init__(*args,**kwargs)
        self.commands=commands;self.web=web;self.servers=servers or {};self.command_used=False
        self.scoped_verify=bool(self.verify_argv and len(self.verify_argv)>1 and
                                Path(self.verify_argv[1]).name=='jarvis_verify.py')

    def _call(self,n,a):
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
        if n=='system_info':
            return json.dumps({'platform':platform.platform(),'python':sys.version.split()[0],
                               'workspace':str(self.root),'commands':self.commands,'web':self.web,
                               'mcp_servers':sorted(self.servers)})
        if n=='run_command':
            if not self.commands:raise ValueError('Command execution is disabled')
            argv=a.get('argv');seconds=a.get('timeout',60)
            if (not isinstance(argv,list) or not 1<=len(argv)<=64
                    or not all(isinstance(x,str) and x and '\x00' not in x for x in argv)
                    or type(seconds) is not int or not 1<=seconds<=120):
                raise ValueError('Use a nonempty argv array and timeout 1-120')
            full_requested=bool(re.search(
                r'\b(?:all|full|entire|whole|complete|run|execute|check|verify)\b.{0,30}\b(?:tests?|suite|pytest|unittest)\b',
                getattr(self,'task',''),re.I))
            if broad_test_command(argv) and not full_requested:
                raise ValueError('This runs the whole test suite. Use verify for scoped checks or name a specific test file.')
            cwd=self.path(a.get('cwd','.'))
            if not cwd.is_dir():raise ValueError('Working directory not found')
            self.command_used=True
            try:
                with tempfile.TemporaryFile() as output:
                    try:
                        p=subprocess.run(argv,cwd=cwd,stdout=output,stderr=subprocess.STDOUT,
                                         timeout=seconds,shell=False)
                        code=p.returncode
                    except subprocess.TimeoutExpired:code='timeout'
                    output.seek(0,2);output.seek(max(0,output.tell()-5500))
                    text=output.read().decode('utf8','replace')
            finally:
                self.read_hash.clear();self.verified=None;self.epoch+=1;self.index_dirty=True
            return f'exit={code}\n'+text
        if n in ('web_search','web_fetch'):
            if not self.web:raise ValueError('Web access is disabled')
            if n=='web_search':return json.dumps(search_links(a['query']),ensure_ascii=False)
            text=fetch(a['url']);page=Page();page.feed(text)
            return clip(' '.join(''.join(page.text).split()),6000)
        if n in ('mcp_list','mcp_call'):
            server=a['server']
            if n=='mcp_list':method,params='tools/list',{}
            else:
                arguments=json.loads(a['arguments_json'])
                if not isinstance(arguments,dict):raise ValueError('MCP arguments must be an object')
                method,params='tools/call',{'name':a['tool'],'arguments':arguments}
                self.command_used=True
            try:
                return clip(json.dumps(mcp_request(self.servers,server,method,params,self.root),ensure_ascii=False),6000)
            finally:
                if n=='mcp_call':
                    self.read_hash.clear();self.verified=None;self.epoch+=1;self.index_dirty=True
        return super()._call(n,a)
