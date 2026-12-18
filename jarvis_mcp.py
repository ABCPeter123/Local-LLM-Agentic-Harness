"""Small stdio MCP client for explicitly configured local servers."""
import json
import queue
import subprocess
import threading
import time


def validate_config(data):
    if not isinstance(data,dict) or not isinstance(data.get('servers'),dict):
        raise ValueError('MCP config must contain a servers object')
    servers=data['servers']
    for name,config in servers.items():
        if (not isinstance(name,str) or not name or not isinstance(config,dict)
                or not isinstance(config.get('command'),str) or not config['command']
                or not isinstance(config.get('args',[]),list)
                or not all(isinstance(x,str) for x in config.get('args',[]))):
            raise ValueError('Each MCP server needs a command and string args')
    return servers


def request(servers, server, method, params, cwd, timeout=60, paginate=False):
    if server not in servers:raise ValueError('Unknown MCP server')
    config=servers[server]
    deadline=time.monotonic()+timeout
    with open(__import__('os').devnull,'w') as errors:
        proc=subprocess.Popen([config['command'],*config.get('args',[])],cwd=cwd,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,
                              text=True,encoding='utf8',errors='replace',bufsize=1,shell=False)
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
