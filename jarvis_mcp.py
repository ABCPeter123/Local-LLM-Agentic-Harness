"""Small stdio MCP client for explicitly configured local servers."""
import json
import os
import urllib.parse
import urllib.request
import urllib.error
import queue
import subprocess
import threading
import time


def validate_config(data):
    if not isinstance(data,dict) or not isinstance(data.get('servers'),dict):
        raise ValueError('MCP config must contain a servers object')
    servers=data['servers']
    for name,config in servers.items():
        if not isinstance(name,str) or not name or not isinstance(config,dict):
            raise ValueError('Invalid MCP server')
        if 'jarvis_builtin' in config:
            raise ValueError('Reserved MCP configuration field')
        command=config.get('command');url=config.get('url')
        if bool(command)==bool(url):raise ValueError('Each MCP server needs a command or URL')
        if command and (not isinstance(command,str) or not isinstance(config.get('args',[]),list)
                        or not all(isinstance(x,str) for x in config.get('args',[]))):
            raise ValueError('Local MCP servers need a command and string args')
        if url:validate_url(url)
        env=config.get('env',{})
        if not isinstance(env,dict) or not all(isinstance(k,str) and isinstance(v,str)
                                               for k,v in env.items()):
            raise ValueError('MCP env must map names to environment variable names')
        if 'bearer_env' in config and not isinstance(config['bearer_env'],str):
            raise ValueError('bearer_env must name an environment variable')
    return servers


def _stdio(servers, server, method, params, cwd, timeout=60, paginate=False):
    if server not in servers:raise ValueError('Unknown MCP server')
    config=servers[server]
    deadline=time.monotonic()+timeout
    with open(__import__('os').devnull,'w') as errors:
        proc=subprocess.Popen([config['command'],*config.get('args',[])],cwd=cwd,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,
                              text=True,encoding='utf8',errors='replace',bufsize=1,shell=False,
                              env=server_env(config))
        messages=queue.Queue()
        def read():
            try:
                for line in proc.stdout:
                    try:messages.put(json.loads(line))
                    except ValueError:continue
            finally:messages.put(None)
        threading.Thread(target=read,daemon=True).start()
        def send(message):
            proc.stdin.write(json.dumps(message,ensure_ascii=False)+'\n')
            proc.stdin.flush()
        def exchange(number, name, arguments):
            send({'jsonrpc':'2.0','id':number,'method':name,'params':arguments})
            while True:
                left=deadline-time.monotonic()
                if left<=0:raise TimeoutError('MCP request timed out')
                try:message=messages.get(timeout=left)
                except queue.Empty:raise TimeoutError('MCP request timed out') from None
                if message is None:raise RuntimeError('MCP server exited')
                if isinstance(message,dict) and message.get('id')==number and 'method' not in message:
                    if 'error' in message:raise RuntimeError('MCP error: '+str(message['error'])[:500])
                    return message.get('result',{})
                if isinstance(message,dict) and 'id' in message and 'method' in message:
                    send({'jsonrpc':'2.0','id':message['id'],'error':{'code':-32601,'message':'Method not supported'}})
        try:
            exchange(1,'initialize',{'protocolVersion':'2024-11-05','capabilities':{},
                                    'clientInfo':{'name':'jarvis-local','version':'1'}})
            send({'jsonrpc':'2.0','method':'notifications/initialized'})
            result=exchange(2,method,params)
            if paginate and method=='tools/list':
                if not isinstance(result,dict):raise ValueError('Invalid MCP tool list')
                tools=list(result.get('tools',[]));cursor=result.get('nextCursor');seen=set()
                for number in range(3,22):
                    if not cursor:break
                    if cursor in seen:raise ValueError('Repeated MCP pagination cursor')
                    seen.add(cursor)
                    page=exchange(number,method,{'cursor':cursor})
                    if not isinstance(page,dict):raise ValueError('Invalid MCP tool list')
                    tools.extend(page.get('tools',[]));cursor=page.get('nextCursor')
                return {'tools':tools,**({'nextCursor':cursor} if cursor else {})}
            return result
        finally:
            try:proc.stdin.close()
            except OSError:pass
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            proc.stdout.close()


def validate_url(url):
    if not isinstance(url,str):raise ValueError('Invalid MCP URL')
    p=urllib.parse.urlsplit(url)
    if (not p.hostname or p.username or p.password or p.fragment or
        not (p.scheme=='https' or (p.scheme=='http' and p.hostname in ('localhost','127.0.0.1','::1')))):
        raise ValueError('MCP URL must use HTTPS or loopback HTTP')
    return url


def server_env(config):
    # Avoid passing unrelated application tokens to third-party processes.
    base=('PATH','PATHEXT','SYSTEMROOT','SystemRoot','WINDIR','COMSPEC','TEMP','TMP',
          'HOME','USERPROFILE','APPDATA','LOCALAPPDATA','LANG','LC_ALL','PYTHONPATH')
    env={k:os.environ[k] for k in base if k in os.environ}
    if config.get('jarvis_builtin'):
        for k,v in os.environ.items():
            if k.startswith('JARVIS_'):env[k]=v
    for target,source in config.get('env',{}).items():
        if source not in os.environ:raise ValueError('Missing MCP environment variable: '+source)
        env[target]=os.environ[source]
    return env


def _http(config,method,params,timeout,paginate):
    url=validate_url(config['url'])
    deadline=__import__('time').monotonic()+timeout
    session=None
    version='2025-11-25'
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):return None
    opener=urllib.request.build_opener(NoRedirect())
    def post(message):
        nonlocal session
        headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream',
                 'MCP-Protocol-Version':version}
        if session:headers['Mcp-Session-Id']=session
        if config.get('bearer_env'):
            value=os.environ.get(config['bearer_env'])
            if not value:raise ValueError('Missing MCP bearer token environment variable')
            headers['Authorization']='Bearer '+value
        left=deadline-time.monotonic()
        if left<=0:raise TimeoutError('MCP request timed out')
        req=urllib.request.Request(url,data=json.dumps(message).encode(),headers=headers,method='POST')
        try:
            with opener.open(req,timeout=left) as res:
                session=res.headers.get('Mcp-Session-Id') or session
                if res.status in (202,204):return None
                if 'text/event-stream' in res.headers.get('Content-Type',''):
                    total=0
                    while total<4_000_000:
                        line=res.readline(1_000_000);total+=len(line)
                        if not line:break
                        if line.startswith(b'data:'):
                            obj=json.loads(line[5:].strip())
                            if isinstance(obj,dict) and obj.get('id')==message.get('id') and 'method' not in obj:
                                return obj
                    raise RuntimeError('MCP stream ended without a response')
                raw=res.read(4_000_001)
                if len(raw)>4_000_000:raise ValueError('MCP response exceeds limit')
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raise RuntimeError('MCP HTTP error '+str(exc.code)) from None
    def exchange(number,name,args):
        result=post({'jsonrpc':'2.0','id':number,'method':name,'params':args})
        if not isinstance(result,dict) or result.get('id')!=number:
            raise RuntimeError('Invalid MCP response')
        if 'error' in result:raise RuntimeError('MCP error: '+str(result['error'])[:500])
        return result.get('result',{})
    init=exchange(1,'initialize',{'protocolVersion':version,'capabilities':{},
                                'clientInfo':{'name':'jarvis-local','version':'1'}})
    version=init.get('protocolVersion',version)
    post({'jsonrpc':'2.0','method':'notifications/initialized'})
    result=exchange(2,method,params)
    if paginate and method=='tools/list':
        tools=list(result.get('tools',[]));cursor=result.get('nextCursor');seen=set()
        for number in range(3,22):
            if not cursor:break
            if cursor in seen:raise ValueError('Repeated MCP pagination cursor')
            seen.add(cursor)
            page=exchange(number,method,{'cursor':cursor})
            tools.extend(page.get('tools',[]));cursor=page.get('nextCursor')
        return {'tools':tools,**({'nextCursor':cursor} if cursor else {})}
    return result


def request(servers,server,method,params,cwd,timeout=60,paginate=False):
    if server not in servers:raise ValueError('Unknown MCP server')
    config=servers[server]
    if config.get('url'):
        return _http(config,method,params,timeout,paginate)
    return _stdio(servers,server,method,params,cwd,timeout,paginate)
