"""Short 9B inference and tool-call smoke test; no generated code is executed."""
import argparse
import json
import time
from pathlib import Path

from engine import ROOT, server, validate_model
from orchestrator import CoolingAPI
import unified_local_ai as u

DEFAULT_MODEL = Path('models/tournament/unsloth--Qwen3.5-9B-MTP-GGUF/Qwen3.5-9B-Q4_K_M.gguf')
PROMPT = 'Write a concise Python function merge_intervals(intervals) that merges overlapping closed intervals. Return only code.'


def measure(api, prompt, tokens, *, tools=None, thinking=False):
    payload = {'model':'local-agent', 'messages':[{'role':'user','content':prompt}],
               'max_tokens':tokens, 'temperature':0, 'seed':42, 'stream':False,
               'cache_prompt':False, 'chat_template_kwargs':{'enable_thinking':thinking}}
    if tools:
        payload.update(tools=tools, tool_choice='auto')
    start = time.monotonic()
    response = api.request('/v1/chat/completions', payload, timeout=90)
    choice = response['choices'][0]
    return {'seconds':round(time.monotonic()-start,2), 'finish':choice.get('finish_reason'),
            'timings':response.get('timings',{}), 'message':choice['message'],
            'usage':response.get('usage',{})}


def tool_ok(result):
    if result['finish']=='length': return False
    try:
        calls=result['message']['tool_calls']
        fn=calls[0]['function']
        args=fn['arguments']
        if isinstance(args,str): args=json.loads(args)
        return len(calls)==1 and fn['name']=='read_file' and args=={'path':'config.json'}
    except (KeyError,IndexError,TypeError,ValueError):
        return False


def run_probe(root, model, port=8081, layers=18, budget_seconds=180, compare_mtp=True):
    model=validate_model(root,model)
    out=root/'benchmarks-reasoner'/time.strftime('%Y%m%d-%H%M%S');out.mkdir(parents=True,exist_ok=False)
    deadline=time.monotonic()+budget_seconds;rows=[]
    for depth in ([0,2] if compare_mtp else [0]):
        if deadline-time.monotonic()<15:break
        row={'layers':layers,'depth':depth,'status':'interrupted'};guard=None
        start=time.monotonic()
        print(f'Probe: {layers} layers, MTP {depth}; 64-token code + 96-token tool request.',flush=True)
        try:
            with server(root,port,model=model,layers=layers,depth=depth,
                        config={'--reasoning-budget':'96'},cooldown_limit=min(60,max(1,deadline-time.monotonic()))) as api:
                guard=api.thermal_guard
                bounded=CoolingAPI(api,deadline)
                row['startup_s']=round(time.monotonic()-start,2)
                print('Measuring direct code generation (no thinking)...',flush=True)
                row['code']=measure(bounded,PROMPT,64)
                print('Code timings:',row['code']['timings'],flush=True)
                u.atomic_json(out/'results.json',rows+[row])
                print('Measuring native tool call (not executing it)...',flush=True)
                row['tool']=measure(bounded,u.TOOL_REQUEST,96,tools=[u.TOOL])
                row['tool_ok']=tool_ok(row['tool']);row['status']='ok'
        except Exception as exc:
            row['status']='interrupted';row['error']=str(exc)
        if guard is not None:
            for key in ('temp','vram_mib'):
                row['peak_'+key]=max((s[key] for s in guard.samples if s.get(key) is not None),default=None)
            row['guard_reason']=guard.reason
        row['wall_seconds']=round(time.monotonic()-start,2);rows.append(row)
        u.atomic_json(out/'results.json',rows)
        print(json.dumps(row,indent=2),flush=True)
        if row['status']!='ok':break
    print('Results:',out,flush=True)
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--model',type=Path)
    p.add_argument('--port',type=int,default=8081);p.add_argument('--layers',type=int,default=18)
    p.add_argument('--budget-min',type=float,default=3);p.add_argument('--no-mtp',action='store_true')
    a=p.parse_args()
    if not 0<=a.layers<=99 or not 0<a.budget_min<=10:p.error('Invalid layers or time budget')
    root=a.root.resolve()
    rows=run_probe(root,a.model or root/DEFAULT_MODEL,a.port,a.layers,a.budget_min*60,not a.no_mtp)
    return 0 if rows and all(r['status']=='ok' and r['tool_ok'] for r in rows) else 2

if __name__=='__main__':raise SystemExit(main())
