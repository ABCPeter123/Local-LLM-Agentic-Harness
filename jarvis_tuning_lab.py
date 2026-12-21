"""Compare real local model configurations with independent correctness checks."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import secrets
import statistics
import time

import engine
from jarvis_acceleration import tuning
from jarvis_benchmark import TUNE_PROMPT, code_smoke
from jarvis_quality_probe import TASKS as OLD_TASKS, assess


MODEL_DIR = Path('models/tournament/unsloth--Qwen3.5-4B-MTP-GGUF')
CANDIDATES = {
    'base': {},
    'json_grammar': {'grammar': True},
    'json_guided': {'grammar': True, 'guided': True},
    'json_think': {'grammar': True, 'think': True},
    'threads4': {'settings': {'--threads': '4', '--threads-batch': '8'}},
    'threads12': {'settings': {'--threads': '12', '--threads-batch': '12'}},
    'batch256': {'settings': {'--batch-size': '256', '--ubatch-size': '128'}},
    'kv_q4': {'settings': {'--cache-type-k': 'q4_0', '--cache-type-v': 'q4_0'}},
    'q3': {'model': MODEL_DIR / 'Qwen3.5-4B-Q3_K_M.gguf'},
    'udq3': {'model': MODEL_DIR / 'Qwen3.5-4B-UD-Q3_K_XL.gguf'},
}

MERGE_PROMPTS = (
    TUNE_PROMPT,
    'Return a Python function merge_sorted(left, right) with a docstring. Merge two '
    'ascending lists into a new ascending list. Preserve duplicates and do not mutate '
    'either input. Return only the function.',
    'Write only def merge_sorted(left, right), with a docstring. Both inputs are '
    'sorted lists. Return their sorted merge, including duplicates, without changing '
    'the original lists.',
)
STRUCTURED = (
    ('Filter active records and sort by score descending, then id ascending for ties. '
     'Return only a JSON array of objects containing id and score. Records '
     '[{"id":"c","score":8,"active":true},{"id":"a","score":8,"active":true},'
     '{"id":"b","score":12,"active":false},{"id":"d","score":3,"active":true}].',
     [{'id':'a','score':8},{'id':'c','score':8},{'id':'d','score':3}]),
    ('Return only JSON, an array of id and score objects for active records, highest '
     'score first, ties by ascending id. Records '
     '[{"id":"z","score":4,"active":true},{"id":"b","score":7,"active":true},'
     '{"id":"a","score":7,"active":true},{"id":"x","score":20,"active":false}].',
     [{'id':'a','score':7},{'id':'b','score':7},{'id':'z','score':4}]),
)
QUICK_TASKS = ('merge', 'structured', 'ledger', 'context')
CONTRACT_CASES = {
    'contract': ('Return only JSON. The box is named pens and contains 3 items.',
        {'type':'object','properties':{'name':{'type':'string'},'count':{'type':'integer','minimum':0}},
         'required':['name','count'],'additionalProperties':False}, {'name':'pens','count':3}),
    'contract_ledger': ('Return only JSON. Starting balance 1250 cents. Apply -299, +480, '
        '-125, +50 cents in order. Report balances after each transaction, final balance, '
        'and total debits.',
        {'type':'object','properties':{'balances':{'type':'array','items':{'type':'integer'}},
          'final':{'type':'integer'},'debits':{'type':'integer'}},
         'required':['balances','final','debits'],'additionalProperties':False},
        {'balances':[951,1431,1306,1356],'final':1356,'debits':424}),
}
ROUTED_TASKS = (*CONTRACT_CASES, 'records')

INTEGER = {'type':'integer'}
JSON_SCHEMAS = {
    'structured': {'type':'array','items':{'type':'object','properties':{
        'id':{'type':'string'},'score':INTEGER},'required':['id','score'],'additionalProperties':False}},
    'ledger': {'type':'object','properties':{'balances':{'type':'array','items':INTEGER},
        'final':INTEGER,'debits':INTEGER},'required':['balances','final','debits'],'additionalProperties':False},
    'context': {'type':'object','properties':{'max_configs':INTEGER,'default_depth':INTEGER,
        'json_checker':{'type':'string'}},'required':['max_configs','default_depth','json_checker'],
        'additionalProperties':False},
}


def context_material(project):
    source = (Path(project) / 'jarvis_benchmark.py').read_text(encoding='utf8')
    return source[:14000]


def task_prompt(name, round_index, project):
    if name == 'records':
        prompt,expected=STRUCTURED[round_index % len(STRUCTURED)]
        return prompt,192,expected
    if name in CONTRACT_CASES:
        prompt, schema, expected = CONTRACT_CASES[name]
        return prompt+'\nJSON Schema: '+json.dumps(schema), 2048, expected
    if name == 'merge':
        return MERGE_PROMPTS[round_index % len(MERGE_PROMPTS)], 256, None
    if name == 'structured':
        prompt, expected = STRUCTURED[round_index % len(STRUCTURED)]
        return prompt, 192, expected
    if name == 'ledger':
        prompt, limit = OLD_TASKS['ledger']
        return prompt, limit, {'balances':[951, 1431, 1306, 1356], 'final':1356, 'debits':424}
    if name == 'context':
        prompt = ('Read the source below. Return only JSON with keys "max_configs", '
                  '"default_depth", and "json_checker". Give the value of MAX_CONFIGS, '
                  'the base depth in candidates, and the name of the function that '
                  'checks the JSON smoke result.\n\n' + context_material(project))
        return prompt, 96, {'max_configs':16, 'default_depth':2, 'json_checker':'json_smoke'}
    if name == 'widget':
        prompt, limit = OLD_TASKS['widget']
        return prompt, limit, None
    raise ValueError('Unknown task')


def check_answer(name, text, expected, finish):
    if finish != 'stop':
        return {'passed': False, 'reason': 'generation did not finish'}
    if name == 'merge':
        return {'passed': code_smoke(text), 'reason': 'bounded merge behavior'}
    if name == 'widget':
        return assess('widget', text)
    try:
        actual = json.loads(text.strip())
    except (ValueError, TypeError):
        actual = None
    # Compare serialized JSON to distinguish booleans from integer values.
    return {'passed': json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True),
            'reason': 'exact JSON comparison'}


def sample(api, name, round_index, project, folder, grammar=False, guided=False, think=False):
    prompt, limit, expected = task_prompt(name, round_index, project)
    start = time.monotonic()
    if name in ROUTED_TASKS:
        from jarvis import execute_task
        class Capture:
            def __init__(self, target):
                self.target, self.timings = target, {}
            def __getattr__(self, key):
                return getattr(self.target,key)
            def request(self, *args, **kwargs):
                response=self.target.request(*args, **kwargs)
                self.timings=response.get('timings') or {}
                return response
            def stream_chat(self, *args, **kwargs):
                response=self.target.stream_chat(*args, **kwargs)
                self.timings=response.get('timings') or {}
                return response
        capture=Capture(api)
        workspace=folder/'workspace'
        workspace.mkdir(exist_ok=True)
        result=execute_task(capture,workspace,folder/'state',prompt,[],commands=False,web=False,
                            servers={},read_only=True,verify=None,budget=240,steps=3,rounds=1,
                            on_event=lambda *_:None)
        seconds=time.monotonic()-start
        text=result.get('answer') or ''
        path=folder/(name+'.txt')
        path.write_text(text,encoding='utf8')
        start=time.monotonic()
        checked=result.get('schema_checked') or result.get('status')=='verified'
        quality=check_answer(name,text,expected,'stop' if checked else 'invalid')
        return {'task':name,'seconds':round(max(.001,seconds),3),
                'check_seconds':round(time.monotonic()-start,3),'quality':quality,
                'finish_reason':'stop' if checked else 'invalid',
                'timings':capture.timings,'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),
                'output':path.name}
    payload = {
        'model':'local-benchmark', 'messages':[{'role':'user','content':prompt}],
        'max_tokens':limit, 'temperature':0, 'seed':42, 'stream':False,
        'cache_prompt':False, 'chat_template_kwargs':{'enable_thinking':False},
    }
    if name in JSON_SCHEMAS and guided:
        payload['messages'].insert(0, {'role':'system','content':
            'Apply every requested condition to each input item. Check the values and '
            'ordering against the request before returning only the requested JSON.'})
    if name in JSON_SCHEMAS and think:
        payload['chat_template_kwargs']['enable_thinking']=True
        payload['max_tokens']=768
    if grammar and name in JSON_SCHEMAS:
        payload['response_format'] = {'type':'json_schema','json_schema':{
            'name':'result','schema':JSON_SCHEMAS[name]}}
    response = api.request('/v1/chat/completions', payload, timeout=240)
    seconds = time.monotonic() - start
    choice = response['choices'][0]
    text = choice['message'].get('content') or ''
    path = folder / (name + '.txt')
    path.write_text(text, encoding='utf8')
    start = time.monotonic()
    quality = check_answer(name, text, expected, choice.get('finish_reason'))
    return {'task':name, 'seconds':round(max(.001, seconds), 3),
            'check_seconds':round(time.monotonic()-start, 3), 'quality':quality,
            'finish_reason':choice.get('finish_reason'), 'timings':response.get('timings') or {},
            'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(), 'output':str(path.name)}


def configuration(root, name, base):
    candidate = CANDIDATES[name]
    model = root / candidate['model'] if candidate.get('model') else None
    return {'model':model, 'config':{**base, **candidate.get('settings', {})}}


def summarize(rows, names, tasks, rounds):
    result = {}
    for name in names:
        own = [r for r in rows if r.get('candidate') == name]
        by_task = {}
        for task in tasks:
            group = [r for r in own if r.get('task') == task]
            speeds = [r['timings'].get('predicted_per_second') for r in group]
            speeds = [v for v in speeds if isinstance(v, (int,float)) and v > 0]
            by_task[task] = {'count':len(group), 'passed':sum(r['quality']['passed'] for r in group),
                'seconds':statistics.median(r['seconds'] for r in group) if group else None,
                'checked_seconds':statistics.median(r['seconds']+r['check_seconds'] for r in group) if group else None,
                'decode_tps':statistics.median(speeds) if speeds else None}
        result[name] = {'complete':all(v['count'] == rounds for v in by_task.values()),
                        'all_passed':all(v['passed'] == rounds for v in by_task.values()),
                        'errors':[r['error'] for r in own if 'error' in r], 'tasks':by_task}
    if 'base' in result:
        for name, row in result.items():
            if row['complete'] and result['base']['complete']:
                ratios = [result['base']['tasks'][task]['seconds']/row['tasks'][task]['seconds']
                          for task in tasks]
                row['geometric_request_speedup'] = math.prod(ratios)**(1/len(ratios))
                row['quality_nonregression'] = all(
                    row['tasks'][task]['passed'] >= result['base']['tasks'][task]['passed'] for task in tasks)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=engine.ROOT)
    parser.add_argument('--candidates', nargs='+', choices=CANDIDATES, default=list(CANDIDATES))
    parser.add_argument('--rounds', type=int, choices=(1,2,3), default=1)
    parser.add_argument('--tasks', nargs='+', choices=QUICK_TASKS+ROUTED_TASKS+('widget',),
                        default=list(QUICK_TASKS))
    parser.add_argument('--browser', action='store_true', help='Also generate and test a real browser widget')
    parser.add_argument('--thermal-mode', choices=('manual','guarded'), default='manual',
                        help='Manual uses native GPU protection without application cooldowns')
    args = parser.parse_args()
    root = args.root.resolve()
    project = Path(__file__).resolve().parent
    names = list(dict.fromkeys(args.candidates))
    tasks = tuple(dict.fromkeys(args.tasks + (['widget'] if args.browser else [])))
    base = {'--ctx-size':'16384', **tuning('auto')['settings']}
    out = root/'jarvis-state'/('tuning-lab-'+time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3))
    out.mkdir(parents=True)
    manifest = {'base_settings':base, 'thermal_mode':args.thermal_mode, 'rounds':args.rounds,
                'tasks':tasks, 'candidates':{n:{k:str(v) if k=='model' else v
                    for k,v in CANDIDATES[n].items()} for n in names}}
    (out/'settings.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
    print('Logs:', out, flush=True)
    rows = []
    with (out/'results.jsonl').open('w', encoding='utf8', buffering=1) as log:
        for round_index in range(args.rounds):
            order = names[:]
            random.Random(42+round_index).shuffle(order)
            for name in order:
                folder = out / (str(round_index+1)+'-'+name)
                folder.mkdir()
                try:
                    options = configuration(root, name, base)
                    with engine.server(root, depth=2, prompt_lookup=True, thermal=args.thermal_mode,
                                       **options) as api:
                        for task in tasks:
                            row = {'candidate':name, 'round':round_index+1,
                                   **sample(api, task, round_index, project, folder,
                                            grammar=CANDIDATES[name].get('grammar', False),
                                            guided=CANDIDATES[name].get('guided', False),
                                            think=CANDIDATES[name].get('think', False))}
                            rows.append(row)
                            log.write(json.dumps(row)+'\n')
                            print(name, task, 'pass' if row['quality']['passed'] else 'FAIL',
                                  row['seconds'], 's', row['timings'].get('predicted_per_second'), 'tok/s',
                                  flush=True)
                except (OSError, RuntimeError, ValueError, KeyError) as exc:
                    row = {'candidate':name, 'round':round_index+1, 'error':str(exc)}
                    rows.append(row)
                    log.write(json.dumps(row)+'\n')
                    print(name, 'stopped:', exc, flush=True)
    summary = summarize(rows, names, tasks, args.rounds)
    (out/'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf8')
    print(json.dumps(summary, indent=2), flush=True)
    return 0 if all(r['complete'] for r in summary.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
