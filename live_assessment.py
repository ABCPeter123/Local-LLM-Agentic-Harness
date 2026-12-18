"""One warm-server, one-shot coding assessment, using separate held-out checks."""
import argparse
import json
import tempfile
import time
import uuid
from pathlib import Path

from agent import digest, atomic, clip
from coding_assessment import suite_id, run_checks
from coding_curriculum import EVAL
from developer_lab import CandidateWorkspace
from engine import ROOT, server
from orchestrator import CoolingAPI
from patch_first import patch_payload, parse, preflight


def answer(api, task, old, checks, deadline, check_runner=run_checks):
    """One model request; never send checks/reference solutions or test feedback."""
    started=time.monotonic()
    raw=old.encode('utf8')
    lines=old.splitlines()
    source='candidate.py lines 1-'+str(len(lines))+' of '+str(len(lines))+':\n'+'\n'.join(f'{i}: {line}' for i,line in enumerate(lines,1))
    row={'status':'error','test_seconds':0,'model_calls':1,'tokens':0}
    try:
        payload=patch_payload(task+' Preserve the function signature; standard library only.',source)
        row['prompt_sha256']=digest(json.dumps(payload,ensure_ascii=False,sort_keys=True).encode())
        response=api.request('/v1/chat/completions',payload,timeout=max(1,deadline-time.monotonic()))
        row['tokens']=int(response.get('usage',{}).get('completion_tokens',0))
        choice=response['choices'][0]
    except Exception as exc:
        row.update(status='inference_error',diagnostic=clip(str(exc),800),inference_seconds=round(time.monotonic()-started,3))
        return row
    row['inference_seconds']=round(time.monotonic()-started,3)
    try:
        if choice.get('finish_reason')=='length':raise ValueError('Output truncated')
        edits=parse(choice['message'].get('content',''))
        with tempfile.TemporaryDirectory(prefix='localai-eval-') as tmp:
            base=Path(tmp);work=base/'source';work.mkdir();p=work/'candidate.py';p.write_bytes(raw)
            ws=CandidateWorkspace(work,base/'state','candidate.py',None)
            try:
                h=digest(raw);plan=preflight(ws,{'candidate.py':(h,1,len(lines))},edits)
                ws.read_hash[str(p)]=h
                for args in plan:
                    receipt=ws.call('edit_file',args)
                    if not receipt.startswith('Written '):raise ValueError(receipt)
                candidate=p.read_bytes()
            finally:ws.db.close()
    except (ValueError,SyntaxError,TypeError,KeyError,OSError) as exc:
        row.update(status='invalid',diagnostic=clip(str(exc),800))
        return row
    row['answer_sha256']=digest(candidate)
    if time.monotonic()>=deadline:
        row.update(status='not_checked',diagnostic='Budget exhausted before verification')
        return row
    row.update(check_runner(candidate,checks,max(1,min(5,int(deadline-time.monotonic())))))
    return row


def assess(root,directory,budget_seconds=180,port=8081,*,authorized=False,server_factory=server,wrap_api=CoolingAPI,check_runner=run_checks):
    if not authorized:raise ValueError('Explicit authorization to run generated code is required; not sandboxed')
    if not 0<budget_seconds<=900:raise ValueError('Budget must be 0-900 seconds')
    root=Path(root).resolve(strict=True);directory=Path(directory).resolve()
    if not directory.is_relative_to(root/'coding-assessments'):raise ValueError('Output must be under LocalAI/coding-assessments')
    directory.mkdir(parents=True,exist_ok=False)
    start=time.monotonic();deadline=start+budget_seconds;rows=[]
    def report():
        observed={r['id'] for r in rows}
        all_rows=rows+[{'id':key,'status':'unattempted','model_calls':0,'tokens':0,'test_seconds':0} for key,_,_,_,_ in EVAL if key not in observed]
        passed=sum(r['status']=='passed' for r in all_rows)
        return {'schema':1,'suite_sha256':suite_id(),'label':'4b-patch-first-one-shot','protocol':'patch-first-one-shot-v1','total':len(EVAL),
                'attempted':len(rows),'passed':passed,'pass_rate':passed/len(EVAL),
                'model_calls':sum(r['model_calls'] for r in rows),'tokens':sum(r['tokens'] for r in rows),
                'wall_seconds':round(time.monotonic()-start,3),'rows':all_rows,
                'measurement':'One model request per attempted task; no reference, checks, or test feedback in prompts. Unattempted count against total.'}
    def save():
        value=report();atomic(directory/'result.json',json.dumps(value,indent=2,ensure_ascii=False).encode());return value
    save()
    try:
        with server_factory(root,port,model=None,layers=99,depth=2,cooldown_limit=min(60,budget_seconds)) as raw_api:
            api=wrap_api(raw_api,deadline)
            for key,task,old,_,checks in EVAL:
                if deadline-time.monotonic()<5:break
                row={'id':key,**answer(api,task,old,checks,deadline,check_runner)}
                rows.append(row);save()
                print(key,row['status'],f"{row.get('inference_seconds',0):.2f}s",flush=True)
                # A live request may still have been running when a timeout
                # occurred; stop rather than submit another competing request.
                if row['status']=='inference_error':break
    except Exception as exc:
        value=report();value['error']=clip(str(exc),800);atomic(directory/'result.json',json.dumps(value,indent=2).encode());return value
    return save()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--directory',type=Path)
    p.add_argument('--port',type=int,default=8081);p.add_argument('--budget-min',type=float,default=3)
    p.add_argument('--allow-execute-generated-code',action='store_true')
    a=p.parse_args()
    if not a.allow_execute_generated_code:p.error('Explicit authorization required; code executes with your OS privileges')
    if not 0<a.budget_min<=15:p.error('Budget must be 0-15 minutes')
    directory=a.directory or a.root/'coding-assessments'/('live-'+uuid.uuid4().hex)
    result=assess(a.root,directory,a.budget_min*60,a.port,authorized=True)
    print(json.dumps(result,indent=2,ensure_ascii=True));print('Report:',directory/'result.json')
    return 0 if result['attempted']==result['total'] and not result.get('error') else 2


if __name__=='__main__':raise SystemExit(main())
