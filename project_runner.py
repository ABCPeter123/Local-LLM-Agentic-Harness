"""Persistent, sequential project DAG runner; requires explicit execution authorization."""
import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from agent import Workspace, atomic, digest
from engine import ROOT
from orchestrator import run_staged


def load_manifest(path, workspace):
    path = Path(path).resolve(strict=True)
    if path.is_relative_to(workspace):
        raise ValueError('Keep the trusted manifest outside the editable workspace')
    spec = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(spec, dict) or set(spec) != {'tasks'} or not isinstance(spec['tasks'], list) or not 1 <= len(spec['tasks']) <= 100:
        raise ValueError('Manifest requires 1-100 tasks')
    tasks = {}
    for row in spec['tasks']:
        if not isinstance(row, dict) or set(row) != {'id','objective','depends','verify_python'}:
            raise ValueError('Each task requires id, objective, depends, verify_python')
        name, objective, deps = row['id'], row['objective'], row['depends']
        if not isinstance(name,str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,47}',name) or name in tasks:
            raise ValueError('Invalid or duplicate task id')
        if not isinstance(objective,str) or not objective.strip() or len(objective)>4000:
            raise ValueError('Invalid objective')
        if not isinstance(deps,list) or any(not isinstance(d,str) for d in deps) or len(set(deps))!=len(deps):
            raise ValueError('Invalid dependencies')
        if not isinstance(row['verify_python'],str) or not row['verify_python'].strip(): raise ValueError('Invalid verifier path')
        verifier = (path.parent / row['verify_python']).resolve(strict=True)
        if not verifier.is_file() or verifier.suffix.lower()!='.py' or verifier.is_relative_to(workspace):
            raise ValueError('Trusted Python verifier must be outside the editable workspace')
        tasks[name] = dict(row, verify_python=str(verifier), verifier_sha=hashlib.sha256(verifier.read_bytes()).hexdigest())
    done=set()
    while len(done)<len(tasks):
        ready={k for k,v in tasks.items() if k not in done and set(v['depends'])<=done}
        if not ready: raise ValueError('Unknown dependency or dependency cycle')
        done.update(ready)
    return tasks


@contextlib.contextmanager
def project_lock(state):
    """Exclusive lock; stale locks require manual inspection after a crash."""
    lock=state/'runner.lock'
    fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        os.write(fd,str(os.getpid()).encode()); os.close(fd); fd=None
        yield
    finally:
        if fd is not None: os.close(fd)
        lock.unlink()


class Project:
    def __init__(self, workspace, manifest, root=ROOT):
        self.workspace=Path(workspace).resolve(strict=True); self.root=Path(root).resolve()
        if not self.workspace.is_dir() or self.workspace==Path(self.workspace.anchor): raise ValueError('Invalid workspace')
        self.manifest=Path(manifest).resolve(strict=True)
        self.tasks=load_manifest(self.manifest,self.workspace)
        self.state=self.root/'agent-projects'/digest((str(self.workspace)+'\0'+str(self.manifest)).casefold().encode())[:24]
        if self.state.is_relative_to(self.workspace): raise ValueError('Project state must be outside workspace')
        self.state.mkdir(parents=True,exist_ok=True)
        self.lock_state=self.state.parent/('workspace-'+digest(str(self.workspace).casefold().encode())[:24])
        self.lock_state.mkdir(parents=True,exist_ok=True)
        self.file=self.state/'backlog.json'
        self.identity=digest(json.dumps(self.tasks,sort_keys=True).encode())

    def load(self):
        if self.file.exists():
            data=json.loads(self.file.read_text(encoding='utf8'))
            if data['identity']!=self.identity: raise ValueError('Manifest or trusted verifier changed; create a new manifest path for a new project')
            return data
        return {'identity':self.identity,'workspace':str(self.workspace),'tasks':{name:{'status':'pending','attempts':0} for name in self.tasks}}

    def save(self,data):
        atomic(self.file,json.dumps(data,indent=2,ensure_ascii=False).encode())

    def ready(self,data):
        rows=data['tasks']
        if any(row['status']=='running' for row in rows.values()):return []
        audit_path=self.state/'audit.json'
        if audit_path.exists() and json.loads(audit_path.read_text(encoding='utf8')).get('status') in ('failed','checking'): return []
        return [name for name,task in self.tasks.items() if rows[name]['status']=='pending' and all(rows[d]['status']=='verified' for d in task['depends'])]

    def run(self, max_tasks=2, task_seconds=180, retry=None, fallback=None, port=8081, runner=run_staged, accept_test_pass=False, verified_memory=False, regression_check=False, reuse_passing=False):
        if reuse_passing and not accept_test_pass:raise ValueError('Reuse requires explicit test-based acceptance')
        with project_lock(self.lock_state):
            from project_repair import guard_maintenance
            guard_maintenance(self)
            data=self.load(); rows=data['tasks']; completed=0
            if any(r['status']=='running' for r in rows.values()): raise RuntimeError('A previous task stopped while running; inspect checkpoint before recovery')
            regression_check = regression_check or (self.state/'audit.json').exists()
            if regression_check:
                from project_audit import audit
                if audit(self,data)['status']=='failed':return data
            if retry is not None and (retry not in rows or rows[retry]['status'] not in ('incomplete','interrupted')):
                raise ValueError('Retry requires an incomplete or interrupted task id')
            while completed<max_tasks:
                ready=self.ready(data); name=retry if retry is not None else (ready[0] if ready else None)
                if name is None: break
                task=self.tasks[name]; row=rows[name]; resume=row['status']!='pending';retry=None
                if not all(rows[d]['status']=='verified' for d in task['depends']): raise RuntimeError('Unverified dependency')
                cp=self.state/(name+'.json')
                verifier=Path(task['verify_python'])
                if digest(verifier.read_bytes())!=task['verifier_sha']: raise RuntimeError('Trusted verifier changed')
                if resume:
                    if not cp.is_file(): raise RuntimeError('No checkpoint to resume; inspect local state')
                    saved=json.loads(cp.read_text(encoding='utf8'))
                    if saved.get('pending') or saved.get('status') in ('verified','completed_unverified'): raise RuntimeError('Checkpoint needs manual inspection; no automatic replay')
                elif cp.exists(): raise RuntimeError('Unexpected checkpoint; inspect local state')
                if reuse_passing and not resume:
                    from project_audit import run_check, mark_dirty
                    row.update(status='running');self.save(data)
                    if regression_check:mark_dirty(self)
                    check=run_check(self,name)
                    print('Existing-code verification:',name,check['status'],flush=True)
                    if check['exit']==0:
                        row.update(status='verified',verification=0,adopted=True,model_calls=0,tokens=0,
                                   last_answer='Existing code passed the newly approved acceptance check.',precheck=check)
                        self.save(data);completed+=1
                        if regression_check:
                            from project_audit import audit
                            if audit(self,data)['status']=='failed':break
                        continue
                    if check['exit'] is None:
                        row.update(status='interrupted',verification=None,last_answer='Existing-code verifier could not run.',precheck=check)
                        self.save(data)
                        if regression_check:
                            from project_audit import audit
                            audit(self,data)
                        break
                    row['precheck']=check
                row.update(status='running',attempts=row['attempts']+1,checkpoint=str(cp)); self.save(data)
                if regression_check:
                    from project_audit import mark_dirty
                    mark_dirty(self)
                print('Project task:',name,flush=True)
                try:
                    ws=Workspace(self.workspace,self.state,True,[sys.executable,str(verifier)],approval=lambda _:False)
                    try:
                        memory=None; hints=[]
                        if verified_memory:
                            from solution_memory import SolutionMemory
                            memory=SolutionMemory(self.lock_state/'verified-memory.json',ws,self.tasks)
                            try: hints=memory.retrieve(task['objective'])
                            except (OSError,ValueError,KeyError,TypeError) as exc: print('Memory unavailable:',exc,flush=True);memory=None
                            print('Historical receipts retrieved:',len(hints),flush=True)
                        options={'memory_hints':hints} if verified_memory else {}
                        result=runner(ws,task['objective'],cp,root=self.root,port=port,budget_seconds=task_seconds,resume=resume,fallback=None if resume else fallback,advisor=bool(fallback and not resume),accept_test_pass=accept_test_pass,**options)
                        if verified_memory:
                            row['memory_retrieved']=len(hints);row['memory_saved']=False
                            if memory is not None:
                                try: row['memory_saved']=memory.remember(task,result)
                                except (OSError,ValueError,KeyError,TypeError) as exc: print('Memory write skipped:',exc,flush=True)
                    finally: ws.db.close()
                    v=result.get('verification') or {}
                    status='verified' if result.get('status')=='verified' and v.get('exit')==0 else ('interrupted' if result.get('status')=='interrupted' else 'incomplete')
                    row.update(status=status,model_calls=result.get('model_calls',0),tokens=result.get('tokens',0),last_answer=str(result.get('answer',''))[:1200],verification=v.get('exit'))
                except Exception as exc:
                    row.update(status='interrupted',last_answer=str(exc)[:1200])
                self.save(data); completed+=1
                if regression_check:
                    from project_audit import audit
                    if audit(self,data)['status']=='failed':break
                if row['status']!='verified': break
            return data


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('status','run','audit','dashboard','repair'));p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--manifest',type=Path,required=True);p.add_argument('--root',type=Path,default=ROOT)
    p.add_argument('--max-tasks',type=int,default=2);p.add_argument('--task-budget-min',type=float,default=3)
    p.add_argument('--retry');p.add_argument('--fallback-model',type=Path);p.add_argument('--port',type=int,default=8081)
    p.add_argument('--regression-check',action='store_true',help='Run previous acceptance checks before and after each verified task')
    p.add_argument('--output',type=Path,help='Local HTML dashboard output outside the workspace')
    p.add_argument('--verified-memory',action='store_true',help='Store and retrieve local historical verification receipts for this workspace')
    p.add_argument('--reuse-passing',action='store_true',help='Verify existing code for new eligible tasks before loading a model; requires --accept-test-pass')
    p.add_argument('--accept-test-pass',action='store_true',help='Treat passing authorized tests as sufficient acceptance when no recorded plan steps remain')
    p.add_argument('--allow-execute-generated-code',action='store_true');a=p.parse_args()
    if not 1<=a.max_tasks<=10 or not 0<a.task_budget_min<=15:p.error('Invalid task budget')
    if a.action in ('run','audit','repair') and not a.allow_execute_generated_code:p.error('Explicit execution authorization required; generated code is not sandboxed')
    if a.reuse_passing and (a.action!='run' or not a.accept_test_pass):p.error('--reuse-passing requires run and --accept-test-pass')
    if not a.manifest.is_file():p.error('Manifest missing; complete plan/contract approval before running the project')
    project=Project(a.workspace,a.manifest,a.root)
    if a.action=='repair':
        from project_repair import repair
        report=repair(project,a.task_budget_min*60,a.port)
        print(json.dumps(report,indent=2));return 0 if report['status'] in ('restored','no_regression') else 2
    if a.action=='audit':
        from project_audit import audit
        with project_lock(project.lock_state):
            from project_repair import guard_maintenance
            guard_maintenance(project)
            report=audit(project,project.load())
        print(json.dumps(report,indent=2));return 0 if report['status']=='passed' else 2
    if a.action=='dashboard':
        from project_dashboard import render
        output=a.output or project.state/'dashboard.html'
        print('Dashboard:',render(project,output));return 0
    data=project.run(a.max_tasks,a.task_budget_min*60,a.retry,a.fallback_model,a.port,accept_test_pass=a.accept_test_pass,verified_memory=a.verified_memory,regression_check=a.regression_check,reuse_passing=a.reuse_passing) if a.action=='run' else project.load()
    print(json.dumps(data,indent=2));print('Ready:',project.ready(data));print('Local state:',project.state)
    audit_path=project.state/'audit.json'
    if a.action=='run' and audit_path.exists() and json.loads(audit_path.read_text(encoding='utf8')).get('status') in ('failed','checking'):return 2
    return 0 if a.action=='status' or all(r['status']=='verified' for r in data['tasks'].values()) else 2

if __name__=='__main__':sys.exit(main())

