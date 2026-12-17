"""Recheck previously accepted tasks without loading an inference engine."""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from agent import atomic, digest


def mark_dirty(project):
    report={'identity':project.identity,'status':'checking','checks':[]}
    atomic(project.state/'audit.json',json.dumps(report,indent=2).encode())


def run_check(project, name, timeout=30):
    """Execute one explicitly authorized pinned verifier; caller holds lock."""
    task=project.tasks[name]
    p=Path(task['verify_python']);started=time.monotonic()
    row={'task':name,'status':'failed','exit':None}
    try:
        if digest(p.read_bytes())!=task['verifier_sha']:raise ValueError('Trusted verifier changed')
        with tempfile.TemporaryFile(dir=project.state) as f:
            r=subprocess.run([sys.executable,str(p)],cwd=project.workspace,stdout=f,stderr=subprocess.STDOUT,timeout=timeout,shell=False)
            f.seek(0,2);f.seek(max(0,f.tell()-1600));row['output']=f.read().decode('utf8','replace')
        row.update(exit=r.returncode,status='passed' if r.returncode==0 else 'failed')
    except (OSError,ValueError,subprocess.TimeoutExpired) as exc:row['output']=str(exc)[:1600]
    row['seconds']=round(time.monotonic()-started,3)
    return row


def audit(project, data, timeout=30):
    """Caller holds project workspace lock and authorizes executing the trusted tests."""
    mark_dirty(project)
    rows=[]
    for name in project.tasks:
        if data['tasks'][name]['status']!='verified':continue
        row=run_check(project,name,timeout);rows.append(row)
        print('Regression check:',name,row['status'],flush=True)
    report={'identity':project.identity,'checked_at':int(time.time()),'status':'not_checked' if not rows else ('passed' if all(r['status']=='passed' for r in rows) else 'failed'),'checks':rows}
    atomic(project.state/'audit.json',json.dumps(report,ensure_ascii=False,indent=2).encode())
    return report
