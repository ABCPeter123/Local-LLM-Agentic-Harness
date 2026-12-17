"""Short staged evaluation; run only the new hard case by default."""
import argparse,json,sys,time
from pathlib import Path
from agent import Workspace,atomic
from engine import ROOT
from evaluate_v6 import CASES
from orchestrator import run_staged


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--port',type=int,default=8081)
    p.add_argument('--case',choices=[c[0] for c in CASES],default='order-policy')
    p.add_argument('--budget-min',type=float,default=3);p.add_argument('--fallback-model',type=Path)
    p.add_argument('--larger-only',action='store_true');p.add_argument('--fallback-layers',type=int,default=18);p.add_argument('--allow-execute-generated-code',action='store_true')
    a=p.parse_args()
    if not a.allow_execute_generated_code:p.error('Generated code runs with your OS privileges; explicit authorization required')
    if not 0<a.budget_min<=15 or not 0<=a.fallback_layers<=99:p.error('Invalid budget or layer count')
    if a.larger_only and not a.fallback_model:p.error('--larger-only requires --fallback-model')
    name,task,files,test=next(c for c in CASES if c[0]==a.case)
    root=a.root.resolve();out=root/'agent-evaluation-v7'/time.strftime('%Y%m%d-%H%M%S');out.mkdir(parents=True,exist_ok=False)
    work=out/'workspace';state=out/'state';work.mkdir();state.mkdir()
    for path,content in files.items():(work/path).write_text(content,encoding='utf8')
    verifier=state/'test.py';verifier.write_text('import sys\nsys.path.insert(0,'+repr(str(work))+')\n'+test,encoding='utf8')
    ws=Workspace(work,state,True,[sys.executable,str(verifier)],approval=lambda _:False)
    try:
        r=run_staged(ws,task,state/'checkpoint.json',root,a.port, fallback=a.fallback_model,
                     fallback_layers=a.fallback_layers,budget_seconds=a.budget_min*60,larger_only=a.larger_only)
    finally:ws.db.close()
    atomic(out/'results.json',json.dumps(r,indent=2,ensure_ascii=False).encode());print(json.dumps(r,indent=2));print('Results:',out)
    return 0 if r['status']=='verified' else 2

if __name__=='__main__':sys.exit(main())
