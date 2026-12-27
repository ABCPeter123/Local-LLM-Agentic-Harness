"""Read OpenAI-compatible chat events from the local inference server."""
import json
import contextlib
import http.client
import queue
import socket
import threading
import time
import urllib.error
import urllib.request
import urllib.parse


def speed_metrics(count,elapsed,timings=None,first_output=None):
    """Keep server decode speed separate from client request throughput."""
    timings=timings or {}
    reported=timings.get('predicted_per_second')
    estimate=((count-1)/(elapsed-first_output) if first_output is not None and
              elapsed-first_output>=.5 and count>1 else None)
    return {'decode_tps':reported if reported is not None else estimate,
            'decode_estimated':reported is None,
            'prefill_tps':timings.get('prompt_per_second'),
            'request_tps':count/max(.001,elapsed)}


def completed_speed_metrics(count,elapsed,timings=None,first_output=None):
    """Identify a completed request and retain the server's timing counters."""
    timings=timings or {}
    return {'final':True,**speed_metrics(count,elapsed,timings,first_output),
            **{key:timings.get(key) for key in ('prompt_n','cache_n','predicted_n',
                                                'prompt_ms','predicted_ms','draft_n','draft_n_accepted')}}


def stream_chat(port, key, path, data, timeout=300, on_delta=None):
    if not on_delta:return _stream_chat(port,key,path,data,timeout,None)
    messages=queue.Queue();stopped=threading.Event();started=time.monotonic();last_count=0
    abort_lock=threading.Lock();abort=[None];complete=False
    def register_abort(callback):
        with abort_lock:
            abort[0]=callback
            if stopped.is_set():callback()
    def forward(*args):
        if stopped.is_set():raise RuntimeError('Stream cancelled')
        messages.put(('delta',args))
    forward.register_abort=register_abort
    def worker():
        try:messages.put(('result',_stream_chat(port,key,path,data,timeout,forward)))
        except Exception as exc:messages.put(('error',exc))
    threading.Thread(target=worker,daemon=True).start()
    try:
        while True:
            try:kind,value=messages.get(timeout=.15)
            except queue.Empty:
                # The callback also checks task cancellation during a slow prompt.
                on_delta(last_count,max(.001,time.monotonic()-started),'',{'heartbeat':True})
                continue
            if kind=='delta':
                last_count=value[0];on_delta(*value)
            elif kind=='error':raise value
            else:
                complete=True
                return value
    finally:
        with abort_lock:
            stopped.set()
            if not complete and abort[0]:abort[0]()


@contextlib.contextmanager
def open_stream(req,timeout,on_delta):
    """Close the local connection even while the server is processing a prompt."""
    if not on_delta or not hasattr(on_delta,'register_abort'):
        with urllib.request.urlopen(req,timeout=timeout) as response:yield response
        return
    url=urllib.parse.urlsplit(req.full_url)
    conn=http.client.HTTPConnection(url.hostname,url.port,timeout=timeout)
    try:
        conn.connect()
        sock=conn.sock
        with contextlib.suppress(OSError):
            sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        def abort():
            try:sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        on_delta.register_abort(abort)
        conn.request(req.get_method(),url.path,body=req.data,headers=dict(req.header_items()))
        with conn.getresponse() as response:
            if response.status>=400:
                raise urllib.error.HTTPError(req.full_url,response.status,response.reason,response.headers,None)
            yield response
    finally:conn.close()


def _stream_chat(port, key, path, data, timeout=300, on_delta=None):
    payload={**data,'stream':True,'stream_options':{'include_usage':True}}
    req=urllib.request.Request(f'http://127.0.0.1:{port}{path}',data=json.dumps(payload).encode(),
        headers={'Content-Type':'application/json','Authorization':'Bearer '+key,'Accept':'text/event-stream'})
    started=time.monotonic(); last=started; first_output=None
    count=0; content=[]; calls={}; finish=None; usage={}; timings={}; announced=False
    with open_stream(req,timeout,on_delta) as response:
        if 'application/json' in response.headers.get('Content-Type',''):
            result=json.load(response)
            if on_delta:
                n=int(result.get('usage',{}).get('completion_tokens',0))
                elapsed=max(.001,time.monotonic()-started)
                on_delta(n,elapsed,result['choices'][0]['message'].get('content') or '',
                         completed_speed_metrics(n,elapsed,result.get('timings')))
            return result
        for raw in response:
            if timeout is not None and time.monotonic()-started>timeout:
                raise TimeoutError('Model request exceeded its time budget')
            line=raw.decode('utf8','replace').strip()
            if not line.startswith('data:'):continue
            body=line[5:].strip()
            if body=='[DONE]':break
            try:chunk=json.loads(body)
            except ValueError:continue
            if chunk.get('error'):raise RuntimeError(str(chunk['error']))
            if chunk.get('usage'):usage=chunk['usage']
            if chunk.get('timings'):timings=chunk['timings']
            for choice in chunk.get('choices',[]):
                if choice.get('index',0)!=0:continue
                delta=choice.get('delta') or {}
                text=delta.get('content') or ''
                if text:content.append(text)
                parts=delta.get('tool_calls') or []
                for part in parts:
                    entry=calls.setdefault(part.get('index',0),{'id':'','type':'function','function':{'name':'','arguments':''}})
                    if part.get('id'):entry['id']+=part['id']
                    fn=part.get('function') or {}
                    entry['function']['name']+=fn.get('name') or ''
                    entry['function']['arguments']+=fn.get('arguments') or ''
                # A streamed delta is a token estimate, not the server's token count.
                if text or parts or delta.get('reasoning_content') or delta.get('reasoning'):
                    count+=1
                    if first_output is None:first_output=time.monotonic()-started
                if choice.get('finish_reason'):finish=choice['finish_reason']
            now=time.monotonic()
            if on_delta and ((count and not announced) or now-last>=.3):
                elapsed=max(.001,now-started)
                on_delta(count,elapsed,''.join(content)[-16000:],
                         speed_metrics(count,elapsed,first_output=first_output))
                announced=announced or count>0
                last=now
    elapsed=max(.001,time.monotonic()-started)
    if finish is None:raise RuntimeError('Local model stream ended before a finish reason')
    if on_delta:
        n=int(usage.get('completion_tokens') or timings.get('predicted_n') or count)
        on_delta(n,elapsed,''.join(content)[-16000:],completed_speed_metrics(n,elapsed,timings,first_output))
    message={'role':'assistant','content':''.join(content)}
    if calls:message['tool_calls']=[calls[i] for i in sorted(calls)]
    return {'choices':[{'message':message,'finish_reason':finish}],
            'usage':usage or {'completion_tokens':count},'timings':timings}
