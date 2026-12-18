"""Read OpenAI-compatible chat events from the local inference server."""
import json
import time
import urllib.error
import urllib.request


def stream_chat(port, key, path, data, timeout=300, on_delta=None):
    payload={**data,'stream':True,'stream_options':{'include_usage':True}}
    req=urllib.request.Request(f'http://127.0.0.1:{port}{path}',data=json.dumps(payload).encode(),
        headers={'Content-Type':'application/json','Authorization':'Bearer '+key,'Accept':'text/event-stream'})
    started=time.monotonic(); last=started; count=0; content=[]; calls={}; finish=None; usage={}; timings={}
    with urllib.request.urlopen(req,timeout=timeout) as response:
        if 'application/json' in response.headers.get('Content-Type',''):
            result=json.load(response)
            if on_delta:on_delta(int(result.get('usage',{}).get('completion_tokens',0)),
                                 max(.001,time.monotonic()-started),
                                 result['choices'][0]['message'].get('content') or '')
            return result
        for raw in response:
            if time.monotonic()-started>timeout:raise TimeoutError('Model request exceeded its time budget')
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
                if choice.get('finish_reason'):finish=choice['finish_reason']
            now=time.monotonic()
            if on_delta and now-last>=.3:
                on_delta(count,max(0.001,now-started),''.join(content)[-16000:])
                last=now
    elapsed=max(.001,time.monotonic()-started)
    if on_delta:on_delta(int(usage.get('completion_tokens') or timings.get('predicted_n') or count),elapsed,''.join(content)[-16000:])
    if finish is None:raise RuntimeError('Local model stream ended before a finish reason')
    message={'role':'assistant','content':''.join(content)}
    if calls:message['tool_calls']=[calls[i] for i in sorted(calls)]
    return {'choices':[{'message':message,'finish_reason':finish}],
            'usage':usage or {'completion_tokens':count},'timings':timings}
