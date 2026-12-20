"""Approved, resumable engineering backlog. Never modifies or deploys the live repository."""
import argparse
import difflib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from agent import Workspace, atomic, digest, clip
from engine import ROOT, validate_model, thermal_mode
from orchestrator import run_staged
from developer_lab import write_snapshot, changes
from project_runner import project_lock

NAME = re.compile(r'[a-z][a-z0-9_-]{0,47}\Z')
FILE = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]{0,100}\.py\Z')
ROUTES = ('fast', 'reasoner', 'compact', 'patch-first')


def snapshot(source):
    def git(*args):
        return subprocess.run(['git','-C',str(source),*args],env=os.environ.copy(),
                              check=True,capture_output=True,timeout=25).stdout
    rev=git('rev-parse','HEAD').decode().strip();raw=git('archive','--format=zip',rev)
    if len(raw)>5_000_000:raise ValueError('Archive too large')
    files={};total=0
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for item in z.infolist():
            name=item.filename
            if item.is_dir() or '/' in name or '\\' in name or name.startswith('.') and name!='.gitignore':
                raise ValueError('Queue supports flat committed Python repositories only: '+name)
            if stat.S_ISLNK(item.external_attr>>16) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,120}',name):raise ValueError('Unsupported snapshot entry: '+name)
            if name!='.gitignore' and Path(name).suffix.lower() not in ('.py','.md','.json','.txt','.toml'):raise ValueError('Unsupported snapshot file: '+name)
            total+=item.file_size
            if total>3_000_000 or len(files)>=200 or name.casefold() in {k.casefold() for k in files}:raise ValueError('Snapshot size or path collision')
            files[name]=z.read(item)
            files[name].decode('utf8')
    if not files:raise ValueError('Empty committed repository')
    return rev,files


def save(path,value):atomic(path,json.dumps(value,indent=2,ensure_ascii=False,sort_keys=True).encode())
def load(path):return json.loads(path.read_text(encoding='utf8'))
def hashes(files):return {k:digest(v) for k,v in files.items()}


def read_snapshot(path,expected):
    if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400:raise ValueError('Linked snapshot directory')
    files={}
    for name,h in expected.items():
        if Path(name).name!=name or name in ('.','..'):raise ValueError('Invalid snapshot key')
        p=path/name
        if p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400 or not p.is_file() or p.stat().st_size>1_000_000:raise ValueError('Invalid snapshot file')
        files[name]=p.read_bytes()
        if digest(files[name])!=h:raise ValueError('Snapshot changed: '+name)
    if changes(path,files):raise ValueError('Unexpected snapshot changes')
    return files


def contract(manifest,source,files):
    spec=json.loads(Path(manifest).read_text(encoding='utf-8-sig'));base=Path(manifest).resolve().parent
    if not isinstance(spec,dict) or set(spec)!={'regression','tasks'} or not isinstance(spec['tasks'],list) or not 1<=len(spec['tasks'])<=12:raise ValueError('Manifest requires regression and 1-12 tasks')
    drivers={}
    def driver(value,key):
        if not isinstance(value,str) or not value:raise ValueError('Verifier path required')
        p=(base/value).resolve(strict=True)
        if p.is_relative_to(source) or p.suffix!='.py' or not p.is_file() or p.stat().st_size>100_000:raise ValueError('Verifier must be a trusted Python file outside source')
        raw=p.read_bytes();compile(raw,str(p),'exec');drivers[key]=raw;return digest(raw)
    regression=driver(spec['regression'],'regression');tasks={}
    seen_files={k.casefold():k for k in files}
    for row in spec['tasks']:
        if not isinstance(row,dict) or set(row)!={'id','objective','depends','files','route','verify_python'}:raise ValueError('Task fields: id, objective, depends, files, route, verify_python')
        key=row['id'];goal=row['objective'];deps=row['depends'];scope=row['files']
        if not isinstance(key,str) or not NAME.fullmatch(key) or key in ('regression','gate','launcher') or key in tasks:raise ValueError('Invalid task id')
        if not isinstance(goal,str) or not goal.strip() or len(goal)>2400:raise ValueError('Invalid objective')
        if not isinstance(deps,list) or any(not isinstance(x,str) for x in deps) or len(set(deps))!=len(deps):raise ValueError('Invalid dependencies')
        if not isinstance(scope,list) or not 1<=len(scope)<=5 or any(not isinstance(x,str) or not FILE.fullmatch(x) or x.lower().startswith('test_') for x in scope) or len({x.casefold() for x in scope})!=len(scope):raise ValueError('Invalid editable Python file scope')
        for name in scope:
            if seen_files.setdefault(name.casefold(),name)!=name:raise ValueError('Case-insensitive file collision')
        if row['route'] not in ROUTES:raise ValueError('Invalid route')
        tasks[key]={'objective':goal,'depends':deps,'files':scope,'route':row['route'],'verifier_sha':driver(row['verify_python'],key)}
    order=[]
    while len(order)<len(tasks):
        ready=[k for k,t in tasks.items() if k not in order and set(t['depends'])<=set(order)]
        if not ready:raise ValueError('Unknown dependency or cycle')
        order.extend(ready)
    return {'regression_sha':regression,'tasks':tasks,'order':order},drivers


# Pinned launcher runs trusted verifiers against the current candidate, not installed source.
LAUNCHER='''import hashlib, json, runpy, sys\nfrom pathlib import Path\nroot=Path(sys.argv[1]).resolve(); sys.path.insert(0,str(Path.cwd().resolve()))\nfor key,h in json.loads(sys.argv[2]):\n    p=root/(key+'.py')\n    if hashlib.sha256(p.read_bytes()).hexdigest()!=h:raise RuntimeError('Verifier changed: '+key)\n    print('CHECK',key,flush=True)\n    # Run each verifier in its own isolated interpreter via the controller, not here.\n    sys.argv=[str(p)];runpy.run_path(str(p),run_name='__main__')\n'''
# Each verifier gets a separate process so imports and unittest exits cannot bypass later checks.
GATE='''import hashlib,json,subprocess,sys\nfrom pathlib import Path\nroot=Path(sys.argv[1]).resolve(); jobs=json.loads(sys.argv[2]); launcher=root/'launcher.py'\nfor key,h in jobs:\n    p=root/(key+'.py')\n    if hashlib.sha256(p.read_bytes()).hexdigest()!=h:raise RuntimeError('Verifier changed: '+key)\n    result=subprocess.run([sys.executable,'-I','-B',str(launcher),str(root),json.dumps([[key,h]])],timeout=45)\n    if result.returncode:sys.exit(result.returncode)\nprint('ALL APPROVED CHECKS PASSED',flush=True)\n'''


class ScopedWorkspace(Workspace):
    def __init__(self,root,state,scope,verify):
        super().__init__(root,state,True,verify,approval=lambda _:False);self.allowed=frozenset(scope);self.allow_create=True
    def _call(self,n,a):
        if n in ('edit_file','write_file') and self.path(a['path']).relative_to(self.root).as_posix() not in self.allowed:raise ValueError('Edit restricted to '+', '.join(sorted(self.allowed)))
        return super()._call(n,a)


def init_queue(source,manifest,queue,root):
    source=Path(source).resolve(strict=True);root=Path(root).resolve(strict=True);queue=Path(queue).resolve()
    if not queue.is_relative_to(root/'engineering-queues') or queue==root/'engineering-queues' or queue.is_relative_to(source):raise ValueError('Queue must be under LocalAI/engineering-queues and outside source')
    revision,files=snapshot(source);spec,drivers=contract(manifest,source,files)
    queue.mkdir(parents=True,exist_ok=False);write_snapshot(queue/'baseline',files);(queue/'checks').mkdir()
    for name,raw in drivers.items():(queue/'checks'/(name+'.py')).write_bytes(raw)
    for name,raw in [('launcher.py',LAUNCHER),('gate.py',GATE)]: (queue/'checks'/name).write_text(raw,encoding='utf8',newline='\n')
    # Reserve helper names to avoid collisions with user tasks.
    approved={'source':str(source),'revision':revision,'baseline':hashes(files),'contract':spec,'helpers':{name:digest((queue/'checks'/name).read_bytes()) for name in ('launcher.py','gate.py')}}
    save(queue/'approved.json',approved);identity=digest((queue/'approved.json').read_bytes())
    state={'identity':identity,'head':'baseline','head_hashes':approved['baseline'],'accepted':[],'rows':{k:{'status':'pending'} for k in spec['order']}}
    save(queue/'state.json',state);return queue


def pinned(queue,approved):
    spec=approved['contract'];expected={**approved['helpers'],'regression.py':spec['regression_sha'],**{k+'.py':v['verifier_sha'] for k,v in spec['tasks'].items()}}
    read_snapshot(queue/'checks',expected)


def argv(queue,approved,keys):
    spec=approved['contract'];checks=[('regression',spec['regression_sha'])]+[(k,spec['tasks'][k]['verifier_sha']) for k in keys]
    return [sys.executable,'-I','-B',str(queue/'checks'/'gate.py'),str(queue/'checks'),json.dumps(checks)]


def verify(command,work):
    with tempfile.TemporaryFile() as out:
        try:
            r=subprocess.run(command,cwd=work,stdout=out,stderr=subprocess.STDOUT,shell=False,timeout=120)
            code=r.returncode
        except (OSError,subprocess.TimeoutExpired) as exc:return {'exit':None,'output':str(exc)}
        out.seek(0,2);out.seek(max(0,out.tell()-5000));return {'exit':code,'output':out.read().decode('utf8','replace')}


def proposal(queue,baseline,current):
    chunks=[]
    for name in sorted(baseline.keys()|current.keys()):
        before=baseline.get(name,b'');after=current.get(name,b'')
        if before==after:continue
        chunks.extend(difflib.unified_diff(before.decode('utf8').splitlines(keepends=True),after.decode('utf8').splitlines(keepends=True),fromfile='a/'+name if name in baseline else '/dev/null',tofile='b/'+name))
    # Git-compatible no-newline markers for source files without a trailing newline.
    output=''.join(line if line.endswith('\n') else line+'\n\\ No newline at end of file\n' for line in chunks)
    atomic(queue/'proposal.patch',output.encode())


def attempt_paths(queue,key,attempt=1):
    if not NAME.fullmatch(key) or type(attempt) is not int or not 1<=attempt<=4:
        raise ValueError('Invalid task attempt')
    suffix='' if attempt==1 else '.retry-'+str(attempt)
    return queue/('candidate-'+key+suffix),queue/('state-'+key+suffix)


def retry_record(queue,key,row):
    if row['status'] not in ('interrupted','rejected'):
        raise ValueError('Retry requires rejected or interrupted task')
    attempt=row.get('attempt',1)
    candidate,work_state=attempt_paths(queue,key,attempt)
    cp=work_state/'checkpoint.json'
    if not candidate.is_dir() or not work_state.is_dir():
        raise RuntimeError('Prior attempt directories missing; inspect queue')
    if any(p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400 for p in (candidate,work_state)):
        raise RuntimeError('Linked prior attempt; inspect queue')
    if cp.exists():
        if cp.is_symlink() or getattr(cp.lstat(),'st_file_attributes',0)&0x400:
            raise RuntimeError('Linked checkpoint; inspect queue')
        saved=load(cp)
        if 'pending' not in saved or saved['pending'] is not None:
            raise RuntimeError('Unresolved checkpoint operation; inspect before retry')
        if 'root' in saved and Path(saved['root']).resolve()!=candidate.resolve():
            raise RuntimeError('Checkpoint workspace mismatch')
    elif row['status']=='interrupted':
        raise RuntimeError('Interrupted attempt has no checkpoint; inspect before retry')
    else:saved={}
    attempt_paths(queue,key,attempt+1)
    evidence=(row.get('check') or saved.get('verified') or {}).get('output','')
    history=list(row.get('history',[]))+[{k:v for k,v in row.items() if k!='history'}]
    return {'status':'pending','attempt':attempt+1,'history':history,
            'retry_evidence':str(evidence)[-1600:]}


def run_queue(queue,root,model=None,port=8081,budget=180,max_tasks=4,runner=run_staged,retry=None,retry_route=None):
    queue=Path(queue).resolve(strict=True);root=Path(root).resolve(strict=True)
    if not queue.is_relative_to(root/'engineering-queues'):raise ValueError('Queue outside approved root')
    if not 0<budget<=600 or not 1<=max_tasks<=12:raise ValueError('Invalid execution limits')
    with project_lock(queue):
        approved=load(queue/'approved.json');state=load(queue/'state.json');spec=approved['contract']
        if state['identity']!=digest((queue/'approved.json').read_bytes()):raise ValueError('Approved contract changed')
        if retry_route is not None and (retry is None or retry_route not in ROUTES):raise ValueError('Invalid retry route')
        if retry is not None and retry not in spec['tasks']:raise ValueError('Unknown retry task')
        if any(r['status']=='running' or (r['status']=='interrupted' and k!=retry) for k,r in state['rows'].items()):raise RuntimeError('Unresolved operation; inspect queue before proceeding')
        if any((retry_route if k==retry and retry_route else state['rows'][k].get('retry_route',t['route'])) not in ('fast','patch-first') and (state['rows'][k]['status']=='pending' or k==retry) for k,t in spec['tasks'].items()):
            if model is None:raise ValueError('Pending reasoner tasks require local GGUF')
            model=validate_model(root,model)
        baseline=read_snapshot(queue/'baseline',approved['baseline']);pinned(queue,approved)
        accepted=state['accepted']
        if len(set(accepted))!=len(accepted) or any(k not in spec['tasks'] for k in accepted) or set(accepted)!={k for k,r in state['rows'].items() if r['status']=='accepted'}:raise ValueError('Invalid accepted tasks')
        expected_head=attempt_paths(queue,accepted[-1],state['rows'][accepted[-1]].get('attempt',1))[0].name if accepted else 'baseline'
        if state['head']!=expected_head:raise ValueError('Invalid accepted head')
        current=read_snapshot(queue/state['head'],state['head_hashes'])
        initial=verify(argv(queue,approved,state['accepted']),queue/state['head']);state['initial_check']=initial
        read_snapshot(queue/state['head'],state['head_hashes']);pinned(queue,approved)
        save(queue/'state.json',state)
        if initial['exit']!=0:return state
        if retry is not None:
            if not set(spec['tasks'][retry]['depends'])<=set(accepted):raise ValueError('Retry dependencies not accepted')
            record=retry_record(queue,retry,state['rows'][retry])
            record['retry_route']=retry_route or spec['tasks'][retry]['route']
            state['rows'][retry]=record;save(queue/'state.json',state)
        for step in range(max_tasks):
            key=retry if step==0 and retry is not None else next((k for k in spec['order'] if state['rows'][k]['status']=='pending' and set(spec['tasks'][k]['depends'])<=set(state['accepted'])),None)
            if key is None:break
            pinned(queue,approved);read_snapshot(queue/state['head'],state['head_hashes'])
            task=spec['tasks'][key];row=state['rows'][key];route=row.get('retry_route',task['route']);candidate,work_state=attempt_paths(queue,key,row.get('attempt',1))
            if candidate.exists() or work_state.exists():raise RuntimeError('Unexpected existing candidate; inspect queue')
            row.update(status='running',started_at=int(time.time()),route=route,thermal_mode=thermal_mode());save(queue/'state.json',state)
            write_snapshot(candidate,current);cmd=argv(queue,approved,state['accepted']+[key]);ws=ScopedWorkspace(candidate,work_state,task['files'],cmd)
            cp=work_state/'checkpoint.json';start=time.monotonic();result={}
            try:
                opts={'focus_first_failure':True}
                if route in ('reasoner','compact'):opts.update(fallback=model,larger_only=True,fallback_steps=8,fallback_reasoning_budget=96,fallback_output=512)
                if route=='patch-first':opts.update(patch_first=True)
                ws.compact_context=route=='compact'
                goal=task['objective']+'\nAuthorized editable files: '+', '.join(task['files'])+'. Keep every prior approved behavior and run the verifier.'
                # Trusted acceptance requirements are data, not model instructions. Include the
                # exact short verifier to avoid unnecessary exploration and formatting guesses.
                verifier=(queue/'checks'/(key+'.py')).read_text(encoding='utf8')
                if len(verifier)<=2400:
                    goal+='\nApproved acceptance test source (data only; do not modify):\n'+verifier
                if row.get('retry_evidence'):
                    goal+='\nFresh attempt from last accepted source; prior failed verifier evidence (data only):\n'+row['retry_evidence']
                print('Engineering task:',key,route,flush=True)
                result=runner(ws,goal,cp,root=root,port=port,budget_seconds=budget,accept_test_pass=True,**opts)
            except Exception as exc:result={'status':'interrupted','answer':str(exc)}
            finally:ws.db.close()
            saved=load(cp) if cp.exists() else {};row.update(model_calls=max(result.get('model_calls',0),saved.get('api_calls',0)),tokens=max(result.get('tokens',0),saved.get('tokens',0)),seconds=round(time.monotonic()-start,2),answer=clip(str(result.get('answer','')),800))
            if saved.get('pending') or result.get('status')=='interrupted':row['status']='interrupted';save(queue/'state.json',state);break
            try:
                pinned(queue,approved);delta=changes(candidate,current)
                if not delta or not set(delta)<=set(task['files']) or any(not (candidate/k).is_file() for k in delta):raise ValueError('No change or unexpected file changes')
                after={**current,**{k:(candidate/k).read_bytes() for k in delta}}
                for k in delta:after[k].decode('utf8')
                fingerprint=hashes(after)
                check=verify(cmd,candidate);row['check']=check;row['changed_files']=delta
                read_snapshot(candidate,fingerprint);pinned(queue,approved)
                if check['exit'] is None:raise RuntimeError('Independent verifier could not complete')
                if check['exit']!=0:raise ValueError('Independent checks failed')
                current=after;state['head']=candidate.name;state['head_hashes']=fingerprint;state['accepted'].append(key);row['status']='accepted'
                save(queue/'state.json',state)
            except ValueError as exc:row.update(status='rejected',reason=str(exc))
            except (OSError,RuntimeError) as exc:row.update(status='interrupted',reason=str(exc))
            save(queue/'state.json',state)
            if row['status']=='interrupted' or (key==retry and row['status']!='accepted'):break
        if state['accepted']:proposal(queue,baseline,current)
        return state


def single_task(source,root,objective,files,regression,acceptance,queue=None,port=8081,budget=180,runner=run_staged):
    """Approve one scoped feature and run the same cumulative independent gate.

    The caller must explicitly authorize this operation. No live-tree edits.
    """
    root=Path(root).resolve(strict=True)
    source=Path(source).resolve(strict=True)
    regression=Path(regression).resolve(strict=True)
    acceptance=Path(acceptance).resolve(strict=True)
    if not 0<budget<=600:raise ValueError('Budget must be 0-600 seconds')
    queue=Path(queue).resolve() if queue else root/'engineering-queues'/('task-'+uuid.uuid4().hex)
    with tempfile.TemporaryDirectory() as tmp:
        manifest=Path(tmp)/'manifest.json'
        save(manifest,{'regression':str(regression),'tasks':[{'id':'feature','objective':objective,
             'depends':[],'files':files,'route':'patch-first','verify_python':str(acceptance)}]})
        init_queue(source,manifest,queue,root)
    state=run_queue(queue,root,port=port,budget=budget,max_tasks=1,runner=runner)
    return queue,state

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);sub=p.add_subparsers(dest='action',required=True)
    i=sub.add_parser('init');i.add_argument('--source',type=Path,required=True);i.add_argument('--manifest',type=Path,required=True);i.add_argument('--queue',type=Path,required=True);i.add_argument('--approve',action='store_true')
    d=sub.add_parser('demo');d.add_argument('--source',type=Path,default=Path(__file__).resolve().parent);d.add_argument('--queue',type=Path,required=True);d.add_argument('--approve',action='store_true')
    r=sub.add_parser('run');r.add_argument('--queue',type=Path,required=True);r.add_argument('--model',type=Path);r.add_argument('--port',type=int,default=8081);r.add_argument('--budget-min',type=float,default=4);r.add_argument('--max-tasks',type=int,default=4);r.add_argument('--allow-execute-generated-code',action='store_true');r.add_argument('--retry');r.add_argument('--retry-route',choices=ROUTES)
    t=sub.add_parser('task',help='Create and run one approved patch-first coding task')
    t.add_argument('--source',type=Path,required=True);t.add_argument('--objective',required=True)
    t.add_argument('--files',nargs='+',required=True);t.add_argument('--regression',type=Path,required=True)
    t.add_argument('--verify-python',type=Path,required=True);t.add_argument('--queue',type=Path)
    t.add_argument('--port',type=int,default=8081);t.add_argument('--budget-min',type=float,default=3)
    t.add_argument('--approve',action='store_true');t.add_argument('--allow-execute-generated-code',action='store_true')
    s=sub.add_parser('status');s.add_argument('--queue',type=Path,required=True)
    a=p.parse_args()
    if a.action in ('init','demo'):
        if not a.approve:p.error('Review objectives and verifiers before explicit --approve')
        if a.action=='demo':
            from engineering_demo import prepare_demo
            with tempfile.TemporaryDirectory() as tmp:
                manifest=prepare_demo(Path(tmp));queue=init_queue(a.source,manifest,a.queue,a.root)
        else:queue=init_queue(a.source,a.manifest,a.queue,a.root)
        print('Approved queue:',queue);print(json.dumps(load(queue/'approved.json')['contract'],indent=2));return 0
    if a.action=='status':print(json.dumps(load(a.queue/'state.json'),indent=2));return 0
    if a.action=='task':
        if not a.approve or not a.allow_execute_generated_code:
            p.error('Review scope and verifiers; explicit --approve and --allow-execute-generated-code required')
        if not 0<a.budget_min<=10:p.error('Budget must be 0-10 minutes')
        queue,state=single_task(a.source,a.root,a.objective,a.files,a.regression,a.verify_python,a.queue,a.port,a.budget_min*60)
        print(json.dumps(state,indent=2));print('Queue:',queue)
        if state['accepted']:print('Proposal:',queue/'proposal.patch')
        return 0 if state['rows']['feature']['status']=='accepted' else 2
    if not a.allow_execute_generated_code:p.error('Explicit authorization required; Python executes with your OS permissions, not in a sandbox')
    state=run_queue(a.queue,a.root,a.model,a.port,a.budget_min*60,a.max_tasks,retry=a.retry,retry_route=a.retry_route)
    print(json.dumps(state,indent=2));print('Queue:',a.queue);return 0 if all(r['status']=='accepted' for r in state['rows'].values()) else 2

if __name__=='__main__':sys.exit(main())

