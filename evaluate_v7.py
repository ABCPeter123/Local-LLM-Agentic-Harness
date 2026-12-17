"""Short staged evaluation; run only the new hard case by default."""
import argparse,json,sys,time
from pathlib import Path
from agent import Workspace,atomic
from engine import ROOT
from evaluate_v6 import CASES as V6_CASES
from project_cases import EXACT_BILLING
CASES = [*V6_CASES, EXACT_BILLING]
from orchestrator import run_staged


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--port',type=int,default=8081)
    p.add_argument('--case',choices=[c[0] for c in CASES],default='order-policy')
    p.add_argument('--budget-min',type=float,default=3);p.add_argument('--fallback-model',type=Path)
    p.add_argument('--larger-only',action='store_true');p.add_argument('--fallback-layers',type=int,default=18);p.add_argument('--allow-execute-generated-code',action='store_true')
    p.add_argument('--resume-run',type=Path,help='Resume an existing evaluation directory without recreating its files')
    p.add_argument('--fallback-depth',type=int,choices=(0,1,2),default=2)
    p.add_argument('--advisor',action='store_true')
    p.add_argument('--advisor-first',action='store_true',help='Fresh test: one larger-model review followed by fast execution')
    p.add_argument('--fallback-reasoning-budget',type=int,default=96)
    p.add_argument('--fallback-output',type=int,default=512)
    a=p.parse_args()
    if not a.allow_execute_generated_code:p.error('Generated code runs with your OS privileges; explicit authorization required')
    if not 0<a.budget_min<=15 or not 0<=a.fallback_layers<=99:p.error('Invalid budget or layer count')
    if (a.larger_only or a.advisor or a.advisor_first) and not a.fallback_model:p.error('Model mode requires --fallback-model')
    if a.larger_only and (a.advisor or a.advisor_first):p.error('Choose executor or advisor mode')
    if a.resume_run and a.advisor_first:p.error('Advisor-first requires a fresh fixture')
    name,task,files,test=next(c for c in CASES if c[0]==a.case)
    root=a.root.resolve();base=root/'agent-evaluation-v7'
    if a.resume_run and a.larger_only:p.error('Use a fresh fixture for larger-only evaluation')
    out=a.resume_run.resolve(strict=True) if a.resume_run else base/time.strftime('%Y%m%d-%H%M%S')
    if not out.is_relative_to(base) or out==base:p.error('Resume directory must be inside agent-evaluation-v7')
    work=out/'workspace';state=out/'state';verifier=state/'test.py'
    expected='import sys\nsys.path.insert(0,'+repr(str(work))+')\n'+test
    if a.resume_run:
        if verifier.read_text(encoding='utf8')!=expected:p.error('Verifier differs from the selected trusted fixture')
        if not (state/'checkpoint.json').is_file():p.error('Missing checkpoint')
    else:
        out.mkdir(parents=True,exist_ok=False);work.mkdir();state.mkdir()
        for path,content in files.items():(work/path).write_text(content,encoding='utf8')
        verifier.write_text(expected,encoding='utf8')
    ws=Workspace(work,state,True,[sys.executable,str(verifier)],approval=lambda _:False)
    try:
        r=run_staged(ws,task,state/'checkpoint.json',root,a.port, fallback=a.fallback_model,
                     fallback_layers=a.fallback_layers,budget_seconds=a.budget_min*60,larger_only=a.larger_only,resume=bool(a.resume_run),
                     fallback_depth=a.fallback_depth,fallback_reasoning_budget=a.fallback_reasoning_budget,
                     fallback_output=a.fallback_output,advisor=a.advisor,advisor_first=a.advisor_first)
    finally:ws.db.close()
    atomic(out/('results-resumed.json' if a.resume_run else 'results.json'),json.dumps(r,indent=2,ensure_ascii=False).encode());print(json.dumps(r,indent=2));print('Results:',out)
    return 0 if r['status']=='verified' else 2

if __name__=='__main__':sys.exit(main())
