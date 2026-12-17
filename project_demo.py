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
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);a=p.parse_args()
    workspace,manifest=prepare(a.root)
    args=f'--workspace "{workspace}" --manifest "{manifest}" --root "{a.root.resolve()}"'
    print('python project_runner.py status '+args)
    print('python project_runner.py run '+args+' --max-tasks 2 --task-budget-min 2 --allow-execute-generated-code')

if __name__=='__main__':main()
