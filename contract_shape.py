"""Validate fixed positional arity and migrate explicitly identified legacy list cases."""
import copy
import json
import re


IDENT = r'[A-Za-z_][A-Za-z0-9_]*'


def declared_arity(tasks, task, objective):
    """Only recognize simple written signatures, not arbitrary Python expressions."""
    module, function = task['module'], task['function']
    pattern = rf'(?<![\w.])(?:{re.escape(module)}\.)?{re.escape(function)}\s*\(([^()\r\n]*)\)'
    hits = set()
    for text in (objective, *(t['objective'] for t in tasks if (t['module'],t['function'])==(module,function))):
        for match in re.finditer(pattern,text):
            raw=match.group(1).strip()
            params=[p.strip() for p in raw.split(',')] if raw else []
            if params and not all(re.fullmatch(IDENT,p) for p in params): continue
            if len(set(params))!=len(params): continue
            hits.add(len(params))
    if len(hits)>1: raise ValueError(f'Conflicting written signatures for {module}.{function}')
    return next(iter(hits)) if hits else None


def validate_shapes(tasks, objective=''):
    # The supported subset is fixed positional arity. Variable/default arguments
    # need a richer contract, rather than guessing from inconsistent examples.
    groups={}; examples={}
    for task in tasks:
        target=task['module']+'.'+task['function']
        expected=declared_arity(tasks,task,objective)
        for i,case in enumerate(task['cases'],1):
            argc=len(case['args'])
            if expected is not None and argc!=expected:
                raise ValueError(f'{target} {task["id"]} case {i}: expected {expected} positional arguments, got {argc}. A single list argument must be nested, e.g. [[1,2]] or [[]].')
            previous=groups.setdefault(target,argc)
            if argc!=previous:
                raise ValueError(f'{target}: inconsistent positional argument counts ({previous}, {argc}); use fixed arity and nested list arguments')
            key=(target,json.dumps(case['args'],sort_keys=True,ensure_ascii=True))
            value=(case['raises'],json.dumps(case['expected'],sort_keys=True,ensure_ascii=True))
            if key in examples and examples[key]!=value: raise ValueError(f'{target}: conflicting expectations for identical arguments')
            examples[key]=value


def wrap_list_cases(draft, target, parse_json):
    """Explicit migration only; never modify expectations or unrelated tasks."""
    revised=copy.deepcopy(draft)
    tasks=revised['plan']['tasks']
    selected=[t for t in tasks if t['module']+'.'+t['function']==target]
    if not selected: raise ValueError('Target function not found in draft')
    for t in selected:
        if declared_arity(tasks,t,revised['objective'])!=1:
            raise ValueError('Explicit one-parameter signature required for list migration')
        for case in t['cases']:
            args=parse_json(case['args_json'])
            if not isinstance(args,list): raise ValueError('Expected an argument array')
            if len(args)==1 and isinstance(args[0],list):
                raise ValueError('Already nested or ambiguous argument; review manually instead of wrapping again')
            case['args_json']=json.dumps([args],ensure_ascii=True,separators=(',',':'))
    return revised
