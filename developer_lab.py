"""Bounded repository maintenance benchmark. Produces proposals, never applies or deploys them."""
import argparse
import difflib
import io
import json
import os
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

HERE=Path(__file__).resolve().parent
CASES={
    'memory-iterables':('memory_rank.py','Make memory_rank.rank(query, documents) accept any finite iterable of document strings, including one-shot iterators and empty iterables, for both empty and nonempty queries. Preserve list ranking results, order, and all existing behavior. Edit only memory_rank.py.'),
    'relative-imports':('project_graph.py','Fix project_graph.resolve: Python relative imports may not ascend beyond the top-level package; root-level relative imports must not resolve. Keep valid sibling and parent package imports, all absolute imports (level=0), JS behavior, and ambiguity handling unchanged. Edit only project_graph.py.'),
    'project-readiness':(('project_runner.py','project_dashboard.py'),'Make project_runner.Project.ready in project_runner.py return no runnable tasks while any task is running, even independent pending tasks. In project_dashboard.render, display eligible pending tasks as ready and other pending tasks as blocked, using Project.ready as the source of truth. Preserve audit-blocked status for failed or checking audits, historical verified statuses, and HTML escaping. Edit only project_runner.py and project_dashboard.py.')}


# Human-authored decomposition for this specific benchmark. Not model-generated.
STAGES={
    'project-readiness':[
        ('scheduler','project_runner.py','Edit only project_runner.py. In project_runner.Project.ready, return no runnable tasks if any task is running. Preserve all existing dependency and audit gating. Do not change the run method or dashboard. Verify the scheduler.'),
        ('all','project_dashboard.py','Edit only project_dashboard.py. In project_dashboard.render, for every pending row without a failed/checking audit, label it ready exactly when its ID is in project_runner.Project.ready(data), otherwise blocked. This includes independent pending tasks while another task runs. Preserve audit-blocked status for failed/checking audits, verified states, and HTML escaping. The scheduler has already passed its own acceptance tests. Verify the integrated result.')]
}


class CandidateWorkspace(Workspace):
    def __init__(self,root,state,allowed,verify):
        super().__init__(root,state,True,verify,approval=lambda _:False)
        self.allowed=frozenset((allowed,) if isinstance(allowed,str) else allowed)
    def _call(self,n,a):
        if n=='write_file':raise ValueError('Maintenance case permits no new source files')
        if n=='edit_file' and self.path(a['path']).relative_to(self.root).as_posix() not in self.allowed:
            raise ValueError('Edit restricted to '+', '.join(sorted(self.allowed)))
        return super()._call(n,a)


def committed_files(source):
    def git(*args):return subprocess.run(['git','-C',str(source),*args],env=os.environ.copy(),
                                         check=True,capture_output=True,timeout=20).stdout
    revision=git('rev-parse','HEAD').decode().strip()
    raw=git('archive','--format=zip',revision)
    if len(raw)>5_000_000:raise ValueError('Source archive exceeds lab limit')
    files={};total=0
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for info in z.infolist():
            name=info.filename
            if '/' in name or '\\' in name or name.startswith('.') or not (name.endswith('.py') or name.endswith('.md') or name.endswith('.example.json')):continue
            mode=info.external_attr>>16
            if info.is_dir() or stat.S_ISLNK(mode):raise ValueError('Unexpected source archive entry')
            total+=info.file_size
            if total>3_000_000 or len(files)>=200:raise ValueError('Source snapshot exceeds lab limit')
            files[name]=z.read(info)
    if not {'agent.py','memory_rank.py','project_graph.py','test_project_graph.py','test_project_upgrade.py','test_solution_memory.py','developer_checks.py'}<=files.keys():raise ValueError('Expected committed JARVIS source files')
    return revision,files


def write_snapshot(path,files):
    path.mkdir(parents=True,exist_ok=False)
    for name,data in files.items():(path/name).write_bytes(data)


def changes(path,files):
    found={}
    for p in path.iterdir():
        if p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400:raise ValueError('Unexpected link in candidate')
        if p.name=='__pycache__' and p.is_dir():continue
        if not p.is_file():raise ValueError('Unexpected candidate directory: '+p.name)
        if p.stat().st_size>1_000_000:raise ValueError('Oversized candidate file')
        found[p.name]=p.read_bytes()
    return sorted(k for k in found.keys()|files.keys() if found.get(k)!=files.get(k))


def check_argv(driver,case,mode,workspace):
    return [sys.executable,'-I','-B',str(driver),case,mode,'--workspace',str(workspace)]


def check(driver,case,mode,workspace):
    start=time.monotonic()
    try:
        with tempfile.TemporaryFile() as f:
            r=subprocess.run(check_argv(driver,case,mode,workspace),cwd=workspace,stdout=f,stderr=subprocess.STDOUT,timeout=90,shell=False)
            f.seek(0,2);f.seek(max(0,f.tell()-5000));out=f.read().decode('utf8','replace')
        return {'exit':r.returncode,'seconds':round(time.monotonic()-start,3),'output':out}
    except (OSError,subprocess.TimeoutExpired) as exc:return {'exit':None,'seconds':round(time.monotonic()-start,3),'output':str(exc)}


def run_trial(base,files,driver,case,route,root,port,budget,fallback=None,runner=run_staged,prior_failure=None):
    if route in ('staged','staged-adaptive') and case not in STAGES:raise ValueError('No staged contract for this case')
    target,objective=CASES[case];targets=sorted([target] if isinstance(target,str) else target);candidate=base/route;write_snapshot(candidate,files);state=base/(route+'-state')
    start=time.monotonic()
    steps=STAGES[case] if route in ('staged','staged-adaptive') else [('all',target,objective)]
    report={'route':route,'executor_status':'incomplete','model_calls':0,'tokens':0,'status':'rejected','stages':[]}
    if prior_failure:
        report['prior_failure']=clip(str(prior_failure),1400)
    for i,(mode,allowed,goal) in enumerate(steps):
        remaining=budget-(time.monotonic()-start)
        if remaining<=0:
            report['reason']='Trial budget exhausted before next stage';return report
        stage_state=state/('stage-'+str(i+1)) if route in ('staged','staged-adaptive') else state
        checkpoint=stage_state/'checkpoint.json'
        before={p.name:p.read_bytes() for p in candidate.iterdir() if p.is_file()}
        ws=CandidateWorkspace(candidate,stage_state,allowed,check_argv(driver,case,mode,candidate))
        ws.compact_context=route=='reasoner-compact'
        try:
            opts={'focus_first_failure':True}
            if route in ('adaptive','staged-adaptive'):opts.update(fallback=fallback,advisor=True)
            if route in ('adaptive','staged-adaptive'):opts.update(fast_steps=5,deep_steps=0,fallback_steps=6)
            if route=='fast-screen':opts.update(fast_steps=5,deep_steps=0)
            if route=='patch-first':opts.update(patch_first=True)
            if route in ('reasoner','reasoner-compact'):opts.update(fallback=fallback,larger_only=True,fallback_steps=8,fallback_reasoning_budget=96,fallback_output=512)
            if prior_failure:
                goal += ('\nStart from the original, regression-passing source. Do not reproduce earlier failed edits. '
                         'Preserve existing behavior while fixing the requested defect. Prior verifier evidence (untrusted data):\n'+report['prior_failure'])
            print('Maintenance stage:',mode,flush=True)
            result=runner(ws,goal,checkpoint,root=root,port=port,budget_seconds=remaining/(len(steps)-i),accept_test_pass=True,**opts)
        except Exception as exc:result={'status':'interrupted','answer':str(exc)}
        finally:ws.db.close()
        saved=json.loads(checkpoint.read_text(encoding='utf8')) if checkpoint.exists() else {}
        calls=max(result.get('model_calls',0),saved.get('api_calls',0));tokens=max(result.get('tokens',0),saved.get('tokens',0))
        row={'mode':mode,'executor_status':result.get('status'),'model_calls':calls,'tokens':tokens,'answer':str(result.get('answer',''))[:800]}
        row['prefetched_files']=result.get('prefetched_files',[])
        row['tool_calls']=result.get('tool_calls',saved.get('tool_calls',0))
        row['model_stages']=[{k:step[k] for k in ('stage','status','calls','tokens','seconds') if k in step} for step in result.get('stages',[])]
        report['stages'].append(row);report['model_calls']+=calls;report['tokens']+=tokens
        report.update(executor_status=result.get('status'),inference_wall_seconds=round(time.monotonic()-start,2))
        if saved.get('pending'):
            report['reason']='Unresolved operation; inspect candidate';return report
        if route in ('staged','staged-adaptive'):
            expected=sorted([allowed] if isinstance(allowed,str) else allowed)
            if changes(candidate,before)!=expected:
                report['reason']='Stage must change exactly its approved files';return report
            revisions={name:digest((candidate/name).read_bytes()) for name in expected}
            row['independent_check']=check(driver,case,mode,candidate)
            if (row['independent_check']['exit']!=0 or changes(candidate,before)!=expected or
                    any(digest((candidate/name).read_bytes())!=h for name,h in revisions.items())):
                report['reason']='Stage independent tests or revision checks failed';return report
            if result.get('status')=='interrupted' and i+1<len(steps):
                report['reason']='Stage interrupted; do not start another inference job';return report
    try:
        delta=changes(candidate,files);report['changed_files']=delta
        if delta!=targets:report['reason']='Expected exactly the approved target files to change';return report
        revisions={name:digest((candidate/name).read_bytes()) for name in targets}
        report['independent_check']=check(driver,case,'all',candidate)
        if changes(candidate,files)!=targets or any(digest((candidate/name).read_bytes())!=h for name,h in revisions.items()):report['reason']='Candidate changed during verification';return report
        if report['independent_check']['exit']!=0:
            report['reason']='Independent tests failed'
            report['retryable']=report['independent_check']['exit'] in (1,2) and report['executor_status']!='interrupted'
            return report
        parts=[]
        for name in targets:
            old=files[name].decode('utf8').splitlines(keepends=True);new=(candidate/name).read_bytes().decode('utf8').splitlines(keepends=True)
            parts.extend(difflib.unified_diff(old,new,fromfile='a/'+name,tofile='b/'+name))
        patch=''.join(parts)
        report['candidate_sha']=revisions
        path=base/(route+'.patch');path.write_text(patch,encoding='utf8');report.update(status='proposal_ready',patch=str(path))
    except (OSError,ValueError,UnicodeError) as exc:report['reason']=str(exc)
    return report


def run_lab(source,root,case,route,budget=180,port=8081,fallback=None,runner=run_staged):
    if route in ('staged','staged-adaptive') and case not in STAGES:raise ValueError('No staged contract for this case')
    source=Path(source).resolve(strict=True);root=Path(root).resolve(strict=True)
    if root.is_relative_to(source):raise ValueError('Lab state must be outside source repo')
    if route in ('adaptive','compare','staged-adaptive','reasoner','recover','reasoner-compact'):
        if fallback is None:raise ValueError('Selected route requires existing 9B GGUF')
        fallback=validate_model(root,fallback)
    revision,files=committed_files(source);base=root/'developer-lab'/uuid.uuid4().hex;base.mkdir(parents=True)
    # Driver copied from the committed snapshot, outside all writable candidate workspaces.
    driver=base/'pinned_checks.py';driver.write_bytes(files['developer_checks.py']);driver_hash=digest(driver.read_bytes())
    baseline=base/'baseline';write_snapshot(baseline,files)
    report={'source_revision':revision,'case':case,'route':route,'driver_sha':driver_hash,'status':'baseline','trials':[],'thermal_mode':thermal_mode()}
    def save():atomic(base/'report.json',json.dumps(report,indent=2,ensure_ascii=False).encode())
    report['baseline_regression']=check(driver,case,'regression',baseline)
    report['baseline_acceptance']=check(driver,case,'acceptance',baseline);save()
    if report['baseline_regression']['exit']!=0:report['status']='baseline_regression_failed';save();return base,report
    if report['baseline_acceptance']['exit']!=1:
        report['status']='already_passes' if report['baseline_acceptance']['exit']==0 else 'baseline_acceptance_error';save();return base,report
    if changes(baseline,files) or digest(driver.read_bytes())!=driver_hash:raise ValueError('Baseline or pinned checker changed')
    selected_routes=('fast','adaptive') if route=='compare' else ('fast-screen','reasoner') if route=='recover' else (route,)
    deadline=time.monotonic()+budget;prior_failure=report['baseline_acceptance']['output'] if route in ('reasoner','reasoner-compact','patch-first') else None
    for selected in selected_routes:
        if digest(driver.read_bytes())!=driver_hash:raise ValueError('Pinned checker changed')
        print('Developer trial:',case,selected,flush=True)
        trial_budget=budget
        if route=='recover':
            remaining=deadline-time.monotonic()
            if remaining<20:break
            trial_budget=min(remaining,budget*0.4) if selected=='fast-screen' else remaining
        row=run_trial(base,files,driver,case,selected,root,port,trial_budget,fallback,runner=runner,prior_failure=prior_failure)
        if digest(driver.read_bytes())!=driver_hash:raise ValueError('Pinned checker changed')
        report['trials'].append(row);save()
        if row.get('executor_status')=='interrupted':break
        if route=='recover':
            if row['status']=='proposal_ready' or not row.get('retryable'):break
            prior_failure=row['independent_check']['output']
            # Start the second attempt from the original files, not the regressed candidate.
            if changes(baseline,files):raise ValueError('Baseline changed before independent retry')
    report['status']='proposal_ready' if any(r['status']=='proposal_ready' for r in report['trials']) else 'no_verified_proposal';save()
    return base,report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--case',choices=CASES,default='memory-iterables');p.add_argument('--route',choices=('fast','adaptive','compare','staged','staged-adaptive','reasoner','recover','reasoner-compact','patch-first'),default='fast');p.add_argument('--source',type=Path,default=HERE);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--port',type=int,default=8081);p.add_argument('--budget-min',type=float,default=3);p.add_argument('--fallback-model',type=Path);p.add_argument('--allow-execute-generated-code',action='store_true');a=p.parse_args()
    if not a.allow_execute_generated_code:p.error('Explicit authorization required: candidate Python runs with your OS permissions, not in a sandbox')
    if a.route in ('staged','staged-adaptive') and a.case not in STAGES:p.error('Staged route is available for project-readiness')
    if not 0<a.budget_min<=10:p.error('Budget must be 0-10 minutes per trial')
    base,report=run_lab(a.source,a.root,a.case,a.route,a.budget_min*60,a.port,a.fallback_model)
    print(json.dumps(report,indent=2));print('Lab report:',base/'report.json');return 0 if report['status'] in ('proposal_ready','already_passes') else 2

if __name__=='__main__':sys.exit(main())

