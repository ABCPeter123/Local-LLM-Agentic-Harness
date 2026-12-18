"""Search saved failed Python candidates using bounded, generic source mutations.

No model calls or writes to the source repository. The original assessment
checks decide whether a candidate is saved. Generated code runs with OS
privileges when explicitly authorized.
"""
import argparse
import json
import time
import uuid
from pathlib import Path

from agent import atomic, digest
from coding_assessment import plain_file, run_checks, suite_id
from coding_curriculum import EVAL
from filewise import source_response
from verified_mutations import candidates


def find_verified(source, checks, *, limit=32, deadline=None, runner=run_checks):
    if not 1 <= limit <= 100:
        raise ValueError('Use 1-100 candidates')
    deadline = float('inf') if deadline is None else deadline
    tested = 0
    try:
        for chain, candidate in candidates(source, limit=limit):
            remaining = deadline - time.monotonic()
            if remaining < 1:
                return {'status':'budget_exhausted','tested':tested}, None
            timeout = 2 if deadline == float('inf') else max(1,min(2,int(remaining)))
            result = runner(candidate.encode('utf8'), checks, timeout)
            tested += 1
            if result.get('status') == 'passed':
                return {'status':'verified','tested':tested,'mutations':list(chain),
                        'sha256':digest(candidate.encode('utf8'))}, candidate
            if result.get('status') == 'error':
                return {'status':'runner_error','tested':tested}, None
    except (SyntaxError, ValueError, RecursionError) as exc:
        return {'status':'invalid_source','tested':tested,'error':str(exc)[:200]}, None
    return {'status':'exhausted','tested':tested}, None


def search(report, *, authorized=False, budget=45, limit=32, task_ids=None):
    if authorized is not True:
        raise ValueError('Explicit authorization required to execute generated code')
    if not 1 <= budget <= 900 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Use a 1-900 second budget and 1-100 candidates per task')
    report = Path(report).resolve(strict=True)
    data = json.loads(plain_file(report))
    if data.get('suite_sha256') != suite_id():
        raise ValueError('Report does not match the current assessment suite')
    known = {key: checks for key, _, _, _, checks in EVAL}
    rows = data.get('rows', [])
    ids = [r['id'] for r in rows]
    if len(ids) != len(set(ids)) or any(key not in known for key in ids):
        raise ValueError('Unknown or duplicate task IDs')
    if task_ids is not None and (not task_ids or len(set(task_ids)) != len(task_ids)
                                 or not set(task_ids) <= set(ids)):
        raise ValueError('Select unique task IDs from the report')
    out = report.parent / ('local-search-' + uuid.uuid4().hex)
    out.mkdir(exist_ok=False)
    started = time.monotonic()
    deadline = started + budget
    results = []
    def save():
        summary = {'schema':1,'suite_sha256':suite_id(),'protocol':'verified-source-search-v2',
                   'source_report':str(report),'model_calls':0,'candidate_checks':sum(r['tested'] for r in results),
                   'passed':sum(r['status']=='verified' for r in results),
                   'wall_seconds':round(time.monotonic()-started,3),'rows':results}
        atomic(out/'search.json',json.dumps(summary,indent=2,ensure_ascii=False).encode())
        return summary
    save()
    for row in rows:
        key = row['id']
        if row.get('status') == 'passed' or (task_ids is not None and key not in task_ids):
            continue
        result = {'id':key,'status':'no_saved_candidate','tested':0,'sources':[]}
        results.append(result)
        if deadline-time.monotonic() < 1:
            result['status']='budget_exhausted'
            save()
            continue
        # Prefer the most recent valid candidate, then search earlier attempts
        # only if budget remains. The candidate limit is shared per task.
        for attempt in reversed(row.get('attempts', [])):
            n = attempt.get('attempt')
            if type(n) is not int or not 1 <= n <= 3 or not attempt.get('answer_sha256'):
                continue
            path = report.parent/'responses'/f'{key}-{n}.txt'
            try:
                source = source_response(plain_file(path).decode('utf8'))
                if source is None or digest(source.encode('utf8')) != attempt['answer_sha256']:
                    continue
            except (OSError, UnicodeError, ValueError):
                continue
            left = limit-result['tested']
            if left <= 0 or deadline-time.monotonic() < 1:
                result['status']='budget_exhausted' if deadline-time.monotonic()<1 else 'exhausted'
                break
            # Reserve room for an earlier candidate when one exists.
            count = max(1, left//2) if n > 1 else left
            info, candidate = find_verified(source, known[key], limit=count, deadline=deadline)
            result['tested'] += info['tested']
            result['sources'].append({'attempt':n,**info})
            result['status'] = info['status']
            if candidate is not None:
                atomic(out/(key+'.py'),candidate.encode('utf8'))
                result['candidate'] = key+'.py'
                result['sha256'] = info['sha256']
                result['mutations'] = info['mutations']
                break
        save()
        print(key,result['status'],f"({result['tested']} checks)",flush=True)
    return out, save()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('report',type=Path)
    p.add_argument('--tasks',nargs='+')
    p.add_argument('--budget-sec',type=float,default=45)
    p.add_argument('--limit',type=int,default=32)
    p.add_argument('--allow-execute-generated-code',action='store_true')
    a=p.parse_args()
    if not a.allow_execute_generated_code:
        p.error('Explicit authorization required. Candidates execute with your OS privileges.')
    try:
        out,result=search(a.report,authorized=True,budget=a.budget_sec,limit=a.limit,task_ids=a.tasks)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.error(str(exc))
    print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2))
    print('Report:',out/'search.json')


if __name__=='__main__':
    main()
