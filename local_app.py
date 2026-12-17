"""Loopback-only project console for approved LocalAI manifests (stdlib only)."""
import argparse
import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from agent import atomic
from engine import ROOT
from project_runner import Project, project_lock
from local_app_ui import PAGE

HERE = Path(__file__).resolve().parent


def read_json(path, default):
    return json.loads(path.read_text(encoding='utf8')) if path.exists() else default


def save_json(path, value):
    atomic(path, json.dumps(value, ensure_ascii=False, indent=2).encode())


class Console:
    def __init__(self, root, inference_port=8081):
        self.root = Path(root).resolve(strict=True)
        self.state = self.root/'agent-app'; self.state.mkdir(exist_ok=True)
        self.registry = self.state/'projects.json'; self.job_file = self.state/'job.json'
        self.inference_port = inference_port
        self.mu = threading.RLock(); self.child = None; self.closing = False
        self.projects = read_json(self.registry, {})
        self.job = read_json(self.job_file, {})

    def register(self, workspace, manifest):
        with self.mu:
            if not all(isinstance(x, str) and 0<len(x)<=2048 for x in (workspace,manifest)):
                raise ValueError('Provide workspace and approved manifest paths')
            work = Path(workspace).resolve(strict=True)
            if HERE.is_relative_to(work) or self.state.is_relative_to(work) or work.is_relative_to(self.state):
                raise ValueError('Use a project workspace separate from the harness and console state')
            project = Project(work,manifest,self.root); project.load()
            key = project.state.name
            row = {'workspace':str(work),'manifest':str(project.manifest),'identity':project.identity}
            if key in self.projects and self.projects[key] != row: raise ValueError('Registered contract changed; use a newly approved manifest path')
            self.projects[key] = row; save_json(self.registry,self.projects)
            return key

    def project(self, key):
        if not isinstance(key,str) or key not in self.projects: raise ValueError('Select a registered project')
        row = self.projects[key]
        p = Project(row['workspace'],row['manifest'],self.root)
        if p.identity != row['identity']: raise ValueError('Registered contract changed; review and register a new manifest')
        return p

    def refresh_job(self):
        if self.child is not None:
            code = self.child.poll()
            if code is not None:
                self.job.update(status='finished',exit=code,finished_at=int(time.time()))
                save_json(self.job_file,self.job);self.child=None
        return self.job

    def start(self, data):
        with self.mu:
            if self.closing: raise ValueError("Console is closing")
            self.refresh_job()
            if self.job.get('status')=='running':raise ValueError('A job is running or its previous state is unresolved; inspect the console state before restarting')
            if data.get('authorized') is not True:raise ValueError('Explicit execution authorization required')
            key=data.get('project');p=self.project(key);state=p.load()
            action=data.get('action')
            if action not in ('run','retry','audit','repair'):raise ValueError('Unsupported action')
            maximum=data.get('max_tasks',2);budget=data.get('budget',2)
            if type(maximum) is not int or not 1<=maximum<=10 or type(budget) is not int or not 1<=budget<=15:raise ValueError('Invalid task limits')
            flags=('accept','reuse','memory','regression')
            if any(type(data.get(k,False)) is not bool for k in flags):raise ValueError('Options must be boolean')
            if data.get('reuse') and not data.get('accept'):raise ValueError('Reuse requires test-based acceptance')
            if (p.lock_state/'runner.lock').exists():raise ValueError('Project workspace is locked; do not replay unresolved operations')
            from project_repair import guard_maintenance
            guard_maintenance(p)
            if any(r['status']=='running' for r in state['tasks'].values()):raise ValueError('Inspect interrupted task state before continuing')
            if action=='retry':
                retry=data.get('retry')
                if not isinstance(retry,str) or retry not in state['tasks'] or state['tasks'][retry]['status'] not in ('incomplete','interrupted'):raise ValueError('Select an incomplete or interrupted task')
            args=[sys.executable,'-u',str(HERE/'project_runner.py'),'run' if action=='retry' else action,'--workspace',str(p.workspace),'--manifest',str(p.manifest),'--root',str(self.root),'--port',str(self.inference_port),'--max-tasks',str(maximum),'--task-budget-min',str(budget),'--allow-execute-generated-code']
            if action=='retry':args+=['--retry',retry]
            if action in ('run','retry'):
                for keyflag,flag in zip(flags,('--accept-test-pass','--reuse-passing','--verified-memory','--regression-check')):
                    if data.get(keyflag):args.append(flag)
            return self.launch(args, key, action)

    def launch(self, args, key, action, ident=None):
        ident=ident or uuid.uuid4().hex;log=self.state/(ident+'.log')
        self.job={'id':ident,'project':key,'action':action,'status':'running','started_at':int(time.time())}
        save_json(self.job_file,self.job)
        try:
            with log.open('xb') as out:
                self.child=subprocess.Popen(args,cwd=HERE,stdout=out,stderr=subprocess.STDOUT,shell=False,env={**os.environ,'PYTHONIOENCODING':'utf-8'})
        except Exception:
            self.job.update(status='launch_failed');save_json(self.job_file,self.job);raise
        return self.job.copy()

    def snapshot(self, key=None):
        with self.mu:
            job=self.refresh_job().copy(); log=''
            ident=job.get('id','')
            if len(ident)==32 and all(c in '0123456789abcdef' for c in ident):
                path=self.state/(ident+'.log')
                if path.exists():
                    with path.open('rb') as f:
                        f.seek(0,2);f.seek(max(0,f.tell()-24000));log=f.read(24000).decode('utf8','replace')
            result={'projects':self.projects.copy(),'job':job,'log':log,'selected':None}
            if key:
                try:
                    p=self.project(key);data=p.load()
                    result['selected']={'id':key,'state':str(p.state),'tasks':[{'id':name,'objective':task['objective'],'depends':task['depends'],**data['tasks'][name]} for name,task in p.tasks.items()], 'ready':p.ready(data),'audit':read_json(p.state/'audit.json',{}),'repair':read_json(p.state/'repair.json',{}),'locked':(p.lock_state/'runner.lock').exists()}
                except (OSError,ValueError,RuntimeError,KeyError) as exc:result['selection_error']=str(exc)
            return result

    def wait(self):
        with self.mu:
            self.closing=True
            if self.child is not None:
                print('Waiting for the current bounded job to finish; no forced termination.',flush=True)
                self.child.wait();self.refresh_job()


def make_server(console, port=8765, token=None, page=PAGE):
    token=token or secrets.token_hex(32)
    nonce=secrets.token_hex(16)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send_bytes(self,status,body,kind):
            self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers();self.wfile.write(body)
        def respond(self,status,value):self.send_bytes(status,json.dumps(value,ensure_ascii=False).encode(),'application/json; charset=utf-8')
        def allowed(self,post=False):
            host=f'127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host')!=host:return False
            if post and self.headers.get('Origin')!='http://'+host:return False
            return hmac.compare_digest(self.headers.get('X-LocalAI-Token','').encode(),token.encode())
        def do_GET(self):
            path=urlsplit(self.path)
            if path.path=='/' and self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}':
                self.send_bytes(200,page.replace('__NONCE__',nonce).encode(),'text/html; charset=utf-8');return
            if not self.allowed():self.respond(403,{'error':'Unauthorized'});return
            if path.path!='/api/state':self.respond(404,{'error':'Unknown route'});return
            try:self.respond(200,console.snapshot(parse_qs(path.query).get('project',[None])[0]))
            except (OSError,ValueError,RuntimeError,KeyError) as exc:self.respond(400,{'error':str(exc)})
        def do_POST(self):
            if not self.allowed(True):self.respond(403,{'error':'Unauthorized origin or session'});return
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=8192 or self.headers.get_content_type()!='application/json':raise ValueError('Expected bounded JSON request')
                data=json.loads(self.rfile.read(size))
                if not isinstance(data,dict):raise ValueError('Expected JSON object')
                if self.path=='/api/register':result={'id':console.register(data.get('workspace'),data.get('manifest'))}
                elif self.path=='/api/start':result=console.start(data)
                elif self.path=='/api/assistant' and hasattr(console,'assistant'):result=console.assistant(data)
                else:self.respond(404,{'error':'Unknown route'});return
                self.respond(200,result)
            except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:self.respond(400,{'error':str(exc)})
    httpd=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    return httpd,token


def main(console_factory=Console, page=PAGE):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--port',type=int,default=8765);p.add_argument('--inference-port',type=int,default=8081)
    p.add_argument('--workspace');p.add_argument('--manifest');p.add_argument('--no-open',action='store_true');a=p.parse_args()
    if bool(a.workspace)!=bool(a.manifest):p.error('Provide both workspace and manifest')
    if not 1<=a.port<=65535 or not 1<=a.inference_port<=65535 or a.port==a.inference_port:p.error('Use distinct valid ports')
    c=console_factory(a.root,a.inference_port)
    with project_lock(c.state):
        c.projects=read_json(c.registry,{});c.job=read_json(c.job_file,{})
        if a.workspace:c.register(a.workspace,a.manifest)
        httpd,token=make_server(c,a.port,page=page)
        url=f'http://127.0.0.1:{httpd.server_port}/#{token}'
        print('Local project console:',url,flush=True)
        if not a.no_open:webbrowser.open(url)
        try:httpd.serve_forever()
        except KeyboardInterrupt:pass
        finally:httpd.server_close();c.wait()

if __name__=='__main__':main()
