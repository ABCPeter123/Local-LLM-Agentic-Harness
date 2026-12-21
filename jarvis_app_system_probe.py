"""Build a bill splitter through JARVIS and independently test it in a browser."""
import argparse
import json
from pathlib import Path
import secrets
import time
import webbrowser

import engine
from jarvis import execute_task
from jarvis_acceleration import tuning
from jarvis_app_check import run_checks

TASK=('Build a standalone browser app for splitting a bill. Use number inputs #bill, '
      '#people, #tip (percentage), a button #split and output #share showing the '
      'per-person amount to two decimal places. Validate nonpositive people and '
      'negative bill or tip. Make it responsive with a clean custom design. '
      'Open it in a new tab.')


def acceptance_cases():
    cases=[]
    for name,bill,people,tip,expected in (
        ('Tip and four people','100','4','15','28.75'),
        ('No tip','90','3','0','30.00'),
        ('Decimal bill','10.50','2','20','6.30'),
        ('Uneven split','100','3','10','36.67'),
    ):
        cases.append([name,[['fill','#bill',bill],['fill','#people',people],['fill','#tip',tip],
                            ['click','#split'],['contains','#share',expected]]])
    return cases


def run_trial(api, folder):
    workspace=folder/'workspace';workspace.mkdir(parents=True)
    state=folder/'state';state.mkdir()
    (folder/'task.txt').write_text(TASK,encoding='utf8')
    with (folder/'events.jsonl').open('w',encoding='utf8',buffering=1) as log:
        def emit(kind,data):
            if kind not in ('draft','speech_preview','model_metrics'):
                log.write(json.dumps({'kind':kind,'data':data},default=str)+'\n')
        start=time.monotonic()
        result=execute_task(api,workspace,state,TASK,[],commands=True,web=False,servers={},
                            read_only=False,verify=None,budget=240,steps=12,rounds=1,on_event=emit)
        elapsed=time.monotonic()-start
    preview=result.get('preview_path')
    independent=run_checks((workspace/preview).read_text(encoding='utf8'),acceptance_cases()) if preview else None
    passed=bool(result.get('status')=='verified' and independent and
                len(independent.get('cases',[]))==len(acceptance_cases()) and
                all(c.get('passed') for c in independent['cases']))
    report={'passed':passed,'task_seconds':round(elapsed,3),'result':result,
            'independent_checks':independent,'preview':str(workspace/preview) if preview else None}
    (folder/'report.json').write_text(json.dumps(report,indent=2,default=str),encoding='utf8')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=engine.ROOT)
    parser.add_argument('--rounds',type=int,choices=(1,2,3),default=1)
    parser.add_argument('--thermal-mode',choices=('manual','guarded'),default='manual')
    parser.add_argument('--open',action='store_true',help='Open a preview only after independent checks pass')
    args=parser.parse_args();root=args.root.resolve()
    out=root/'jarvis-state'/('app-system-probe-'+time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3))
    out.mkdir(parents=True);print('Logs:',out,flush=True)
    reports=[]
    with engine.server(root,depth=2,prompt_lookup=True,thermal=args.thermal_mode,
                       config={'--ctx-size':'16384',**tuning('auto')['settings']}) as api:
        for index in range(args.rounds):
            report=run_trial(api,out/str(index+1));reports.append(report)
            print('Round',index+1,'passed',report['passed'],'seconds',report['task_seconds'],flush=True)
    (out/'summary.json').write_text(json.dumps(reports,indent=2,default=str),encoding='utf8')
    if args.open and reports[-1]['passed']:webbrowser.open(Path(reports[-1]['preview']).as_uri(),new=2)
    return 0 if all(r['passed'] for r in reports) else 1


if __name__=='__main__':
    raise SystemExit(main())
