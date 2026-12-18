"""Export a small, authored Python repair dataset for supervised tuning.

Only fixed, human-authored candidates are executed during export. Evaluation
suite answers and checks are excluded. No model is loaded or trained.
"""
import argparse
import hashlib
import json
from pathlib import Path

from coding_assessment import run_checks
from coding_curriculum import TRAIN
from diagnostic_feedback import feedback_for
from repair_assessment import repair_prompt


# Deliberately incorrect alternatives to existing training-only examples.
BAD = {
    'iterator': 'def mean(xs):\n    xs=list(xs)\n    return sum(xs)/len(xs)\n',
    'default': 'def add(value, values=None):\n    if values is None: values=[]\n    values.append(value)\n    return values\n',
    'bounds': 'def clamp(x, lo, hi):\n    return max(lo,min(x,hi))\n',
    'sorting': 'def rank(rows):\n    return sorted(rows,key=lambda r:(r[1],r[0]),reverse=True)\n',
    'alias': 'def grid(n,m):\n    return [[0]*m]*n\n',
    'truthiness': 'def fallback(value,default):\n    return default if not value else value\n',
    'unicode': 'def count_matches(words,target):\n    return sum(w.lower()==target.lower() for w in words)\n',
    'dedup': 'def unique(xs):\n    return sorted(set(xs))\n',
    'chunks': 'def chunks(xs,n):\n    xs=list(xs)\n    return [xs[i:i+n] for i in range(0,len(xs),n)]\n',
    'leap_year': 'def leap(year):\n    return year%4==0\n',
    'transpose': 'def transpose(rows):\n    return [list(c) for c in zip(*rows)]\n',
    'strict_zip': 'def pairs(a,b):\n    return list(zip(a,b))\n',
}

# New task families reserved for repair validation. They are never exported
# into the training split.
HOLDOUT = [
    ('holdout_partition', 'Split a finite iterable into two lists using a predicate, preserving order in each.',
     'def partition(items, pred):\n    return [], []\n',
     'def partition(items, pred):\n    yes, no = [], []\n    for item in items:\n        (yes if pred(item) else no).append(item)\n    return yes, no\n',
     'assert partition(iter([3,2,1,4]), lambda x:x%2==0)==([2,4],[3,1])\nassert partition([],bool)==([],[])',
     'def partition(items, pred):\n    return [x for x in items if pred(x)], [x for x in items if not pred(x)]\n'),
    ('holdout_clock', 'Parse HH:MM as minutes since midnight. Reject malformed times and values outside 00:00 through 23:59 with ValueError.',
     'def clock(text):\n    return 0\n',
     'def clock(text):\n    if len(text)!=5 or text[2]!=":" or not (text[:2]+text[3:]).isascii() or not (text[:2]+text[3:]).isdigit():\n        raise ValueError("invalid time")\n    h,m=int(text[:2]),int(text[3:])\n    if h>=24 or m>=60:\n        raise ValueError("invalid time")\n    return 60*h+m\n',
     'assert clock("23:59")==1439 and clock("00:07")==7\nfor s in ["24:00","12:60","1:20","ab:cd"]:\n    try: clock(s)\n    except ValueError: pass\n    else: raise AssertionError("invalid time accepted")',
     'def clock(text):\n    h,m=map(int,text.split(":"))\n    return 60*h+m\n'),
    ('holdout_groups', 'Sum numeric values for repeated keys in an iterable of key-value pairs. Return a new dictionary.',
     'def totals(pairs):\n    return dict(pairs)\n',
     'def totals(pairs):\n    out={}\n    for key,value in pairs:\n        out[key]=out.get(key,0)+value\n    return out\n',
     'assert totals(iter([("a",2),("b",3),("a",-1)]))=={"a":1,"b":3}\nassert totals([])=={}',
     'def totals(pairs):\n    return {key:value for key,value in pairs}\n'),
    ('holdout_median', 'Return the median of a finite numeric iterable, averaging the middle pair for even lengths. Reject empty input with ValueError.',
     'def median(xs):\n    return sorted(xs)[0]\n',
     'def median(xs):\n    xs=sorted(xs)\n    n=len(xs)\n    if not n:\n        raise ValueError("empty input")\n    return xs[n//2] if n%2 else (xs[n//2-1]+xs[n//2])/2\n',
     'assert median(iter([8,2,4,6]))==5 and median([9,1,3])==3\ntry: median([])\nexcept ValueError: pass\nelse: raise AssertionError("empty accepted")',
     'def median(xs):\n    xs=sorted(xs)\n    if not xs: raise ValueError("empty")\n    return xs[len(xs)//2]\n'),
]


def records(task, bad):
    key, instruction, original, good, checks = task
    if run_checks(bad.encode(), checks, 5)['status'] != 'failed':
        raise ValueError('Expected a failing authored candidate: '+key)
    if run_checks(good.encode(), checks, 5)['status'] != 'passed':
        raise ValueError('Invalid authored target: '+key)
    failure=feedback_for(bad.encode(),checks,{'status':'failed'},5,collect=True)
    rows=[]
    for mode in ('repair','rebuild'):
        prompt=repair_prompt(instruction,original,bad,failure,rebuild=mode=='rebuild')
        messages=prompt['messages']+[{'role':'assistant','content':good}]
        rows.append({'id':key+'-'+mode,'group':key,'mode':mode,'messages':messages})
    return rows


def export(directory):
    train_tasks=[t for t in TRAIN if t[0] in BAD]
    if len(train_tasks)!=len(BAD):
        raise ValueError('Training IDs do not match the authored candidates')
    if {t[0] for t in train_tasks}&{t[0] for t in HOLDOUT}:
        raise ValueError('Overlapping task groups')
    train=[r for t in train_tasks for r in records(t,BAD[t[0]])]
    validation=[r for t in HOLDOUT for r in records(t[:5],t[5])]
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=False)
    for name,rows in [('train',train),('validation',validation)]:
        data=''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows)
        (directory/(name+'.jsonl')).write_text(data,encoding='utf8')
    manifest={'schema':1,'format':'chat-messages','train_groups':[t[0] for t in train_tasks],
              'validation_groups':[t[0] for t in HOLDOUT],
              'train_records':len(train),'validation_records':len(validation),
              'sha256':{name:hashlib.sha256((directory/(name+'.jsonl')).read_bytes()).hexdigest()
                        for name in ('train','validation')}}
    (directory/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')
    return manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export',type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(export(args.export),indent=2))
