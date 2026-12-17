"""Create a fresh two-task demo outside the source repository; no model needed to prepare."""
import argparse
import json
import time
from pathlib import Path
from engine import ROOT


def prepare(root):
    base=Path(root).resolve()/'project-demos'/time.strftime('%Y%m%d-%H%M%S')
    workspace=base/'workspace';workspace.mkdir(parents=True,exist_ok=False)
    prefix='import sys\nsys.path.insert(0,'+repr(str(workspace))+')\n'
    (base/'check_core.py').write_text(prefix+'''from core import clamp
assert clamp(-1,0,10)==0 and clamp(12,0,10)==10 and clamp(3,0,10)==3
''',encoding='utf8')
    (base/'check_report.py').write_text(prefix+'''from core import clamp
from report import summarize
assert clamp(-1,0,10)==0 and clamp(12,0,10)==10 and clamp(3,0,10)==3
assert summarize([-1,3,12])=={'count':3,'total':13}
assert summarize([])=={'count':0,'total':0}
''',encoding='utf8')
    manifest={'tasks':[{'id':'core','objective':'Create core.py with clamp(value, low, high) returning value limited to the inclusive interval.','depends':[],'verify_python':'check_core.py'}, {'id':'report','objective':'Create report.py with summarize(values). Import clamp from core and clamp each number to [0,10]. Return a dict with count and total of the clamped values; empty input has count and total zero. Preserve core.py.','depends':['core'],'verify_python':'check_report.py'}]}
    path=base/'project.json';path.write_text(json.dumps(manifest,indent=2),encoding='utf8')
    return workspace,path


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--plan',action='store_true');a=p.parse_args()
    workspace,manifest=prepare(a.root)
    args=f'--workspace "{workspace}" --manifest "{manifest}" --root "{a.root.resolve()}"'
    if a.plan:
        base=manifest.parent;catalog=base/'catalog.json';draft=base/'draft.json';approved=base/'approved.json'
        checks={'checks':[{'id':'core','criteria':'Implement core.clamp(value, low, high) with inclusive interval bounds.','verify_python':'check_core.py'}, {'id':'report','criteria':'Implement report.summarize(values) using core.clamp, return count and total after clamping to [0,10], including empty input. Preserve core behavior.','verify_python':'check_report.py'}]}
        catalog.write_text(json.dumps(checks,indent=2),encoding='utf8')
        objective='Build a reusable Python numeric clamping utility and a summary module that imports it and reports clamped totals and counts.'
        common=f'--workspace "{workspace}" --catalog "{catalog}" --draft "{draft}" --root "{a.root.resolve()}"'
        print(f'python project_plan.py draft {common} --objective "{objective}"')
        print('# Review draft.json, then run:')
        print(f'python project_plan.py approve {common} --manifest "{approved}" --approve-plan')
        print(f'python project_runner.py run --workspace "{workspace}" --manifest "{approved}" --root "{a.root.resolve()}" --max-tasks 2 --task-budget-min 2 --accept-test-pass --verified-memory --allow-execute-generated-code')
        return
    print('python project_runner.py status '+args)
    print('python project_runner.py run '+args+' --max-tasks 2 --task-budget-min 2 --allow-execute-generated-code')

if __name__=='__main__':main()
