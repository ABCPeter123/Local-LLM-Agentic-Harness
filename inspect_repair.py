"""Inspect saved repair assessment evidence without running generated code."""
import argparse
import json
import re
from pathlib import Path

ID=re.compile(r'[A-Za-z0-9_]+\Z')


def inspect(report, tasks=None):
    report=Path(report).resolve(strict=True)
    if report.stat().st_size>5_000_000:raise ValueError('Report too large')
    data=json.loads(report.read_text(encoding='utf-8-sig'))
    if not isinstance(data.get('rows'),list):raise ValueError('Expected a repair assessment report')
    selected=set(tasks) if tasks else None
    rows=[]
    for row in data['rows']:
        key=row.get('id','')
        if not isinstance(key,str) or not ID.fullmatch(key):raise ValueError('Invalid task ID')
        if selected is not None and key not in selected:continue
        attempts=[]
        for attempt in row.get('attempts',[])[:3]:
            n=attempt.get('attempt')
            if type(n) is not int or not 1<=n<=3:continue
            response=report.parent/'responses'/f'{key}-{n}.txt'
            source=''
            if response.is_file() and not response.is_symlink():
                with response.open(encoding='utf8',errors='replace') as f:source=f.read(10000)
            attempts.append({'attempt':n,'status':attempt.get('status'),
                'diagnostic':str(attempt.get('diagnostic',''))[:1800],
                'feedback_sent':str(attempt.get('feedback_for_next_attempt',''))[:1400],
                'response':source})
        rows.append({'id':key,'status':row.get('status'),'attempts':attempts})
    if selected is not None and selected!={r['id'] for r in rows}:raise ValueError('Unknown task ID')
    return rows



def offline_diagnose(report,tasks=None,*,authorized=False):
    """Recheck last saved responses without loading a model. Executes code."""
    if authorized is not True:raise ValueError('Explicit execution authorization required')
    from coding_assessment import run_checks
    from coding_curriculum import EVAL
    from diagnostic_feedback import feedback_for
    from filewise import source_response
    suite={key:checks for key,_,_,_,checks in EVAL}
    data=json.loads(Path(report).read_text(encoding='utf-8-sig'))
    from coding_assessment import suite_id
    if data.get('suite_sha256')!=suite_id():raise ValueError('Report uses a different assessment suite')
    rows=inspect(report,tasks)
    results=[]
    for row in rows:
        key=row['id']
        if key not in suite or not row['attempts']:continue
        raw=row['attempts'][-1]['response']
        if not raw:continue
        try:
            candidate=source_response(raw)
            if candidate is None:raise ValueError('No source response')
            result=run_checks(candidate.encode('utf8'),suite[key],5)
            detail=feedback_for(candidate.encode('utf8'),suite[key],result,3,collect=True)
            results.append({'id':key,'status':result['status'],'feedback':detail})
        except (ValueError,SyntaxError) as exc:
            results.append({'id':key,'status':'invalid','feedback':str(exc)[:800]})
    return results


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('report',type=Path);p.add_argument('--tasks',nargs='+')
    p.add_argument('--diagnose',action='store_true',help='Recheck saved responses without a model')
    p.add_argument('--allow-execute-generated-code',action='store_true')
    a=p.parse_args()
    if a.diagnose and not a.allow_execute_generated_code:
        p.error('Explicit authorization required. Saved Python executes with your OS privileges.')
    result=(offline_diagnose(a.report,a.tasks,authorized=True) if a.diagnose else inspect(a.report,a.tasks))
    print(json.dumps(result,indent=2,ensure_ascii=True))


if __name__=='__main__':main()
