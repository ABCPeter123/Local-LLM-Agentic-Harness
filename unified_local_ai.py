"""Unified local AI optimization tournament for Windows / GTX 1050 Ti.
Downloads verified weights to E:, never executes model-generated code.
Third-party PascalForge binary installation is opt-in. Standard library only.
"""
import argparse, ast, csv, json, os, re, secrets, shutil, socket, statistics, subprocess, threading, time, urllib.request, urllib.parse, hashlib, zipfile, sys
from pathlib import Path

ROOT = Path(r'E:\LocalAI')
MODEL = ROOT / 'models' / 'ollama' / 'blobs' / 'sha256-a9d0a3e1d8c91732a3812becd31f8d4a8ff57414903f226306069f0437e2ac50'
CUDA = ROOT / 'runtimes' / 'cuda124' / 'llama-server.exe'
BASE = {'--ctx-size':'8192','--threads':'4','--threads-batch':'6','--batch-size':'128','--ubatch-size':'64','--flash-attn':'on','--cache-type-k':'q8_0','--cache-type-v':'q8_0','--cache-ram':'256'}
SHORT = 'Explain binary search trees in detail with Python examples.'
LONG = '\n'.join(f'Component {i}: The repository has a Python service that reads data, validates input, returns structured JSON, and handles failures. Its tests check malformed input, duplicate records and missing fields. Review these constraints before proposing any change.' for i in range(1,29)) + '\nDescribe a concrete testing and refactoring plan with Python examples. Include edge cases and explain each step.'
CODE = 'def total(values):\n    result = 0\n    for value in values:\n        result += value\n    return result\n\ndef average(values):\n    return total(values) / len(values) if values else 0'
TOOL_REQUEST = 'Use the read_file tool to read config.json, then return only the numeric value in the file.'
TOOL = {'type':'function','function':{'name':'read_file','description':'Read a text file','parameters':{'type':'object','properties':{'path':{'type':'string'}},'required':['path']}}}


def inspect(exe, flag):
    kw = {'capture_output':True,'text':True,'errors':'replace','timeout':40}
    if os.name == 'nt': kw['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    r = subprocess.run([str(exe),flag],**kw)
    if r.returncode: raise RuntimeError(f'{exe} {flag} failed: {r.stderr[-1200:]}')
    return r.stdout + '\n' + r.stderr


def device_for(exe, kind):
    text = inspect(exe,'--list-devices')
    devices = re.findall(r'^\s*('+kind+r'\d+)\s*:\s*([^\r\n]+)',text,re.M|re.I)
    matches = [d for d,desc in devices if '1050 ti' in desc.lower()]
    if len(matches)!=1: raise RuntimeError(f'Cannot uniquely identify GTX 1050 Ti: {text}')
    return matches[0]


def gpu():
    kw = {'text':True,'timeout':8}
    if os.name == 'nt': kw['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    r = subprocess.check_output(['nvidia-smi','--query-gpu=name,temperature.gpu,memory.used,clocks.sm,clocks.mem','--format=csv,noheader,nounits'],**kw)
    rows = [line.split(',') for line in r.strip().splitlines()]
    row = next(x for x in rows if '1050 ti' in x[0].lower())
    return dict(zip(('temp','vram_mib','sm_mhz','mem_mhz'),(int(x.strip()) if x.strip().isdigit() else None for x in row[1:])))


def wait_cool(target, limit, guard=None):
    deadline = time.monotonic()+limit
    while True:
        if guard is not None and (guard.reason or guard.proc.poll() is not None):
            raise RuntimeError(guard.reason or "Inference server exited during cooldown")
        g = gpu()
        if g['temp'] is None: raise RuntimeError('GPU temperature unavailable; stopping instead of running blind')
        if g['temp']<=target: return
        if time.monotonic()>=deadline: raise RuntimeError(f'GPU still {g["temp"]} C after cooldown; stop and improve cooling before retrying')
        print(f'Cooling: {g["temp"]} C (target <= {target})',flush=True)
        time.sleep(10)


class ThermalGuard:
    def __init__(self,proc,limit):
        self.proc,self.limit=proc,limit
        self.samples=[]; self.last_sample_at=0; self.reason=''; self.done=threading.Event()
        self.thread=threading.Thread(target=self.loop,daemon=True)
    def loop(self):
        failures=0
        while not self.done.is_set() and self.proc.poll() is None:
            try:
                g=gpu(); self.samples.append(g); self.last_sample_at=time.monotonic()
                if g['temp'] is None: raise ValueError('Temperature missing')
                failures=0
                if self.limit is not None and g['temp']>=self.limit:
                    self.reason=f'Temperature reached {g["temp"]} C (benchmark cutoff {self.limit} C)'
            except Exception as e:
                failures+=1
                if self.limit is not None and failures>=3: self.reason=f'GPU monitoring failed: {e}'
            if self.reason:
                if self.proc.poll() is None: self.proc.terminate()
                return
            self.done.wait(3)
    def __enter__(self): self.thread.start(); return self
    def __exit__(self,*_): self.done.set(); self.thread.join(timeout=10)


class API:
    def __init__(self,port,key): self.port,self.key=port,key
    def request(self,path,data=None,timeout=300):
        req=urllib.request.Request(f'http://127.0.0.1:{self.port}{path}',data=None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+self.key})
        with urllib.request.urlopen(req,timeout=timeout) as r: return json.load(r)
    def stream_chat(self,path,data,timeout=300,on_delta=None):
        from jarvis_stream import stream_chat
        return stream_chat(self.port,self.key,path,data,timeout,on_delta)
    def ready(self,proc):
        deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            if proc.poll() is not None: raise RuntimeError(f'Server exited: {proc.returncode}')
            try:
                if self.request('/health',timeout=2).get('status')=='ok': return
            except (OSError,ValueError): pass
            time.sleep(1)
        raise RuntimeError('Server readiness timed out')
    def chat(self,messages,tokens=128,cache=False,**extra):
        payload={'model':'local-benchmark','messages':messages,'max_tokens':tokens,'temperature':0,'seed':42,'stream':False,'cache_prompt':cache,'chat_template_kwargs':{'enable_thinking':False},**extra}
        start=time.monotonic(); r=self.request('/v1/chat/completions',payload)
        choice=r['choices'][0]; t=r['timings']
        if t.get('predicted_n',0)<=0: raise RuntimeError(f'Empty generation: {t}')
        return {'seconds':time.monotonic()-start,'timings':t,'message':choice['message'],'finish':choice.get('finish_reason')}


def user(text): return {'role':'user','content':text}
def code_ok(text):
    text=re.sub(r'^```(?:python)?\s*|\s*```$','',text.strip(),flags=re.I)
    try: return ast.dump(ast.parse(text))==ast.dump(ast.parse(CODE.replace('total(','sum_values(')))
    except SyntaxError: return False


def run_tasks(api,index,cool=lambda: None):
    # A unique run marker early in the prefix prevents reuse across repetitions.
    prefix=[{'role':'system','content':f'Benchmark case {index:06d}. You are a concise Python coding agent.'},user(LONG)]
    cool()
    short=api.chat([user(SHORT)],256,False)
    cool()
    cold=api.chat(prefix,128,False)
    answer=cold['message'].get('content') or ''
    warm=api.chat(prefix+[{'role':'assistant','content':answer},user('List three edge cases and a short test for each.')],128,True)
    cool()
    code=api.chat([user('Return only Python code. Rename total to sum_values and update its call; change nothing else.\n'+CODE)],256,False)
    cool()
    tool=api.chat([user(TOOL_REQUEST)],128,False,tools=[TOOL])
    ok=False; follow=None
    try:
        call=tool['message']['tool_calls'][0]; fn=call['function']; args=fn['arguments']; args=json.loads(args) if isinstance(args,str) else args
        if fn['name']=='read_file' and args=={'path':'config.json'}:
            follow=api.chat([user(TOOL_REQUEST),tool['message'],{'role':'tool','tool_call_id':call['id'],'content':'{"value":42}'}],64,True,tools=[TOOL])
            ok=(follow['message'].get('content') or '').strip()=='42'
    except (KeyError,IndexError,TypeError,ValueError): pass
    return {'short':short,'cold':cold,'warm':warm,'code':code,'tool':tool,'follow':follow,'code_ok':code_ok(code['message'].get('content') or ''),'tool_ok':ok}


def summarize(name,runs,first,samples,err):
    row={'profile':name,'status':'failed' if err else 'ok','runs':len(runs),'first_request_s':round(first['seconds'],2) if first else '', 'short_gen_tps':'','cold_prompt_tps':'','cold_gen_tps':'','warm_cached_tokens':'','warm_s':'','estimated_turn_s':'','code_passes':sum(r['code_ok'] for r in runs),'tool_passes':sum(r['tool_ok'] for r in runs),'peak_temp_c':max((s['temp'] for s in samples if s['temp'] is not None),default=''),'peak_vram_mib':max((s['vram_mib'] for s in samples if s['vram_mib'] is not None),default=''),'error':err}
    if runs:
        def med(section,key): return statistics.median(float(r[section]['timings'].get(key,0)) for r in runs)
        pp=med('cold','prompt_per_second'); tg=med('cold','predicted_per_second')
        row.update(short_gen_tps=round(med('short','predicted_per_second'),2),cold_prompt_tps=round(pp,2),cold_gen_tps=round(tg,2),warm_cached_tokens=med('warm','cache_n'),warm_s=round(statistics.median(r['warm']['seconds'] for r in runs),2),estimated_turn_s=round(1500/pp+256/tg,2) if pp>0 and tg>0 else '')
    return row


def save(out,rows,name,cmd,runs,first,samples,row):
    (out/(name+'.json')).write_text(json.dumps({'command':cmd,'first_request':first,'runs':runs,'gpu_samples':samples,'summary':row},indent=2),encoding='utf-8')
    with (out/'results.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(row)); w.writeheader(); w.writerows(rows)


# These are release archives, not arbitrary executable URLs. The hashes were
# obtained from the GitHub release asset API for the pinned release tags.
HOST_ZIP = ('llama-b13171-bin-win-cpu-x64.zip','5d91f747a77f5418ba825ec7f6b7a51c31fdbada720a51ad6ba3c3982525fbef',25741203)
STOCK_ZIP = ('llama-b13171-bin-win-cuda-12.4-x64.zip','eeb76673d161f9711eccc069628d922ed2e21447f9204908a8b51c48bf07207b',377856069)
FORGE_ZIP = ('PascalForge-v0.1.3-b13171-win-x64-cuda12.6-sm61-ggml-cuda.zip','3bd7f9992eba6e547365420802f7afb2f16506e4d05a87d28cd647ce590ff888',23815889)
GH = 'https://github.com/ggml-org/llama.cpp/releases/download/b13171/'
PF = 'https://github.com/Cerset/PascalForge/releases/download/v0.1.3/'
NV = 'https://developer.download.nvidia.com/compute/cuda/redist/'
MTP_REPO='unsloth/Qwen3.5-4B-MTP-GGUF'
# All filenames checked against published model trees. MTP builds contain the head.
CANDIDATES = [
    ('mtp-q3km',MTP_REPO,'Qwen3.5-4B-Q3_K_M.gguf',True),
    ('mtp-udq4',MTP_REPO,'Qwen3.5-4B-UD-Q4_K_XL.gguf',True),
    ('mtp-udq3',MTP_REPO,'Qwen3.5-4B-UD-Q3_K_XL.gguf',True),
    ('mtp-q4zero',MTP_REPO,'Qwen3.5-4B-Q4_0.gguf',True),
    ('mixed-iq3m','Xylolabs/Qwen3.5-4B-GGUF','Qwen3.5-4B-IQ3_M.gguf',False),
]

def sha256(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(8*1024*1024),b''): h.update(b)
    return h.hexdigest()

def valid(path,size,digest):
    return path.is_file() and path.stat().st_size==int(size) and sha256(path)==digest.lower()

def gguf(path):
    with Path(path).open('rb') as f: return f.read(4)==b'GGUF'

def jget(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'LocalAI-benchmark/1.0'}),timeout=45) as r:
        return json.load(r)

def atomic_json(path,data):
    tmp=path.with_suffix(path.suffix+'.tmp'); tmp.write_text(json.dumps(data,indent=2),encoding='utf-8'); os.replace(tmp,path)

def download(url,target,digest,size,offline=False):
    target=Path(target); target.parent.mkdir(parents=True,exist_ok=True)
    if valid(target,size,digest): return target
    if target.exists(): raise RuntimeError(f'Existing file does not match published SHA256: {target}; not overwriting it')
    if offline: raise RuntimeError(f'Offline: missing {target}')
    part=target.with_suffix(target.suffix+'.part')
    if part.exists() and part.stat().st_size>int(size): raise RuntimeError(f'Oversized partial file {part}')
    if not valid(part,size,digest):
        left=int(size)-(part.stat().st_size if part.exists() else 0)
        if shutil.disk_usage(target.parent).free < max(0,left)+2*1024**3: raise RuntimeError('Not enough disk space (2 GiB reserve)')
        curl=shutil.which('curl.exe') or shutil.which('curl')
        if not curl: raise RuntimeError('curl.exe not found')
        if part.exists() and part.stat().st_size==int(size): raise RuntimeError(f'Invalid complete partial download: {part}; remove it manually')
        print(f'Downloading {target.name} ({int(size)/1e9:.2f} GB) to {target.parent}',flush=True)
        cmd=[curl,'-fL','--retry','3','--connect-timeout','30','--continue-at','-','-o',str(part),url]
        subprocess.run(cmd,check=True)
    if not valid(part,size,digest): raise RuntimeError(f'Download hash/size mismatch: {part}')
    os.replace(part,target); return target

def model_metadata(root,repo,filename,offline):
    cache=root/'metadata'; cache.mkdir(parents=True,exist_ok=True)
    record=cache/(repo.replace('/','--')+'--'+filename+'.json')
    if record.exists(): return json.loads(record.read_text(encoding='utf-8'))
    if offline: raise RuntimeError(f'No cached metadata for {repo}/{filename}')
    info=jget('https://huggingface.co/api/models/'+repo+'?blobs=true')
    entry=next((x for x in info.get('siblings',[]) if x['rfilename']==filename),None)
    if not entry or not entry.get('lfs',{}).get('sha256') or not info.get('sha'): raise RuntimeError(f'No verifiable published LFS metadata for {repo}/{filename}')
    item={'revision':info['sha'],'size':entry['lfs'].get('size') or entry['size'],'sha256':entry['lfs']['sha256']}
    atomic_json(record,item); return item

def find_existing(root,filename,digest,size):
    # Search known model stores only, not the user's entire drive or credentials.
    home=Path.home(); local=Path(os.environ.get('LOCALAPPDATA',str(home/'AppData/Local')))
    roots=[root/'models',home/'.cache/huggingface/hub',home/'.cache/lm-studio/models',home/'.lmstudio/models',home/'.ollama/models/blobs',local/'LM Studio/models']
    for folder in roots:
        if not folder.is_dir(): continue
        for candidate in (folder.rglob(filename),folder.rglob(digest),folder.rglob('sha256-'+digest)):
            for p in candidate:
                try:
                    if valid(p,size,digest): return p
                except OSError: continue
    return None

def get_model(root,repo,filename,offline):
    m=model_metadata(root,repo,filename,offline); size,digest=m['size'],m['sha256']
    target=root/'models'/'tournament'/repo.replace('/','--')/filename
    if valid(target,size,digest): return target
    existing=find_existing(root,filename,digest,size)
    if existing:
        # E: source can be reused directly. C: sources get a verified copy; original retained.
        if existing.resolve().drive.lower()==root.resolve().drive.lower():
            print('Reusing',existing,flush=True); return existing
        if target.exists(): raise RuntimeError(f'Conflicting destination {target}')
        target.parent.mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(target.parent).free < int(size)+2*1024**3: raise RuntimeError('Not enough disk space for verified copy')
        part=target.with_suffix(target.suffix+'.copy')
        shutil.copyfile(existing,part)
        if not valid(part,size,digest): raise RuntimeError('Existing model copy failed verification')
        os.replace(part,target); print('Copied existing model to E:; original retained:',existing,flush=True); return target
    url='https://huggingface.co/'+repo+'/resolve/'+m['revision']+'/'+urllib.parse.quote(filename)+'?download=true'
    p=download(url,target,digest,size,offline)
    if not gguf(p): raise RuntimeError(f'Not a GGUF: {p}')
    return p

def extract_flat(z,dst,names=None):
    # Only regular files with selected basenames are extracted, no path traversal.
    dst.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(z) as archive:
        seen=set()
        for item in archive.infolist():
            if item.is_dir(): continue
            name=Path(item.filename.replace('\\','/')).name
            if name in ('','.','..') or (names is not None and name.lower() not in names): continue
            if name.lower() in seen: raise RuntimeError(f'Duplicate archive basename {name}')
            seen.add(name.lower())
            with archive.open(item) as fi,(dst/name).open('wb') as fo: shutil.copyfileobj(fi,fo)
    return seen

def install_forge(root,offline):
    # No registry changes, compiler, driver install or global PATH modification.
    cache=root/'downloads'/'pascalforge-v013'; cache.mkdir(parents=True,exist_ok=True)
    patched=root/'runtimes'/'pascalforge-v013-b13171'; stock=root/'runtimes'/'stock-b13171-cuda126'
    marker=patched/'verified-install.json'
    if marker.is_file() and (stock/'llama-server.exe').is_file() and (patched/'llama-server.exe').is_file():
        recorded=json.loads(marker.read_text(encoding='utf-8'))
        if all(sha256(Path(p))==h for p,h in recorded.items()): return stock/'llama-server.exe',patched/'llama-server.exe'
        raise RuntimeError('Existing PascalForge installation hash check failed; not overwriting')
    if marker.exists(): raise RuntimeError('Existing PascalForge installation incomplete; inspect before replacing')
    for folder in (patched,stock):
        if folder.exists() and any(folder.iterdir()): raise RuntimeError(f'Nonempty unmanaged runtime folder {folder}; not overwriting')
    manifest=cache/'redistrib_12.6.3.json'
    if not manifest.exists():
        if offline: raise RuntimeError('Missing NVIDIA manifest in offline mode')
        atomic_json(manifest,jget(NV+manifest.name))
    redist=json.loads(manifest.read_text(encoding='utf-8'))
    files=[]
    for name in ('cuda_cudart','libcublas'):
        x=redist[name]['windows-x86_64']; rel=x['relative_path']; files.append((NV+rel,Path(rel).name,x['sha256'],int(x['size'])))
    packages=[(GH+HOST_ZIP[0],*HOST_ZIP),(GH+STOCK_ZIP[0],*STOCK_ZIP),(PF+FORGE_ZIP[0],*FORGE_ZIP),*files]
    paths=[download(url,cache/fn,digest,size,offline) for url,fn,digest,size in packages]
    # Extract only executable/DLL companions for vendor packages; use separate directories.
    extract_flat(paths[0],patched); extract_flat(paths[1],stock)
    extract_flat(paths[2],patched,{'ggml-cuda.dll'})
    if not sha256(patched/'ggml-cuda.dll').startswith('ad2b4697'): raise RuntimeError('PascalForge plugin hash prefix differs from publisher instructions')
    names={'cudart64_12.dll','cublas64_12.dll','cublaslt64_12.dll'}
    for z in paths[3:]: extract_flat(z,patched,names)
    for n in names:
        if not (patched/n).is_file(): raise RuntimeError(f'Missing CUDA 12.6 library {n}')
        shutil.copyfile(patched/n,stock/n)
    recorded={str(p):sha256(p) for folder in (stock,patched) for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ('.exe','.dll')}
    atomic_json(marker,recorded)
    return stock/'llama-server.exe',patched/'llama-server.exe'

# No execution of untrusted generated Python: compare parsed AST and known outputs.
MATH_CASES=[('Calculate 17*23+41. Return only the integer.','432'),('How many integers from 1 to 100 inclusive are divisible by 3 or 5? Return only the integer.','47'),('A list has 4, 8, 12 and 20. Return only its arithmetic mean as an integer.','11')]

def workload(api,i,cool):
    r=run_tasks(api,i,cool)
    r['math']=[]
    for prompt,answer in MATH_CASES:
        cool(); x=api.chat([user(prompt)],48,False)
        r['math'].append({'answer':answer,'passed':(x['message'].get('content') or '').strip()==answer,'response':x})
    cool()
    # A reproducible retrieval challenge, with no access to actual private files.
    text='\n'.join(f'Issue {j:03}: module=worker_{j}, status=closed, token=ID{j*7919%100003:05}' for j in range(1,145))
    x=api.chat([user(text+'\nReturn only the token for Issue 097.')],48,False)
    r['recall']=x; r['recall_ok']=(x['message'].get('content') or '').strip()==f'ID{97*7919%100003:05}'
    return r

def drafts(runs):
    n=k=0
    for run in runs:
        for item in list(run.values())+[x['response'] for x in run['math']]:
            if isinstance(item,dict) and 'timings' in item:
                n+=int(item['timings'].get('draft_n') or 0); k+=int(item['timings'].get('draft_n_accepted') or 0)
    return n,k

def quality(row):
    return row.get('correct',0)/max(1,row.get('checks',0))

def spec_flags(helptext,mode,depth):
    if mode=='none': return ['--spec-type','none'] if '--spec-type' in helptext else []
    token='draft-mtp' if mode=='mtp' and 'draft-mtp' in helptext else ('mtp' if mode=='mtp' and re.search(r'(?<![\w-])mtp(?![\w-])',helptext) else mode)
    if '--spec-type' not in helptext or token not in helptext: return None
    result=['--spec-type',token]
    if mode=='mtp' and '--spec-draft-n-max' in helptext: result+=['--spec-draft-n-max',str(depth)]
    return result


def offload(log):
    matches=re.findall(r'offloaded\s+(\d+)\s*/\s*(\d+)\s+layers',log,re.I)
    return '/'.join(matches[-1]) if matches else ''

def write_summary(out,rows):
    atomic_json(out/'results.json',rows)
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with (out/'results.csv.tmp').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
    os.replace(out/'results.csv.tmp',out/'results.csv')

class StopSweep(Exception): pass

def test_case(a,out,rows,engine,model_name,model,layers,mode='none',depth=2,extra=None):
    label,exe,dev,helptext=engine
    extra=extra or []
    name=f'{label}--{model_name}--L{layers}--{mode}'+(f'{depth}' if mode=='mtp' else '')
    old=next((r for r in rows if r['profile']==name),None)
    if old and (old['status']=='ok' or not a.retry_failed):
        print('Resume: skipping',name,flush=True); return old
    flags=spec_flags(helptext,mode,depth)
    if flags is None:
        print('Unsupported speculative mode:',name,flush=True); return None
    if old: rows.remove(old)
    wait_cool(a.cool_to,a.cooldown_limit)
    if gpu()['vram_mib'] is not None and gpu()['vram_mib']>1200: raise StopSweep('High idle VRAM usage; close other model servers/LM Studio before continuing')
    print('\nTesting',name,flush=True)
    cmd=[str(exe),'-m',str(model),'--device',dev,'--fit','off','--gpu-layers',str(layers),'--parallel','1','--jinja','--host','127.0.0.1','--port',str(a.port)]
    for k,v in BASE.items():
        if k in helptext: cmd.extend([k,v])
    cmd+=flags+extra
    if '--alias' in helptext: cmd+=['--alias','local-benchmark']
    key=secrets.token_hex(16) if '--api-key' in helptext else ''
    launch=cmd+(['--api-key',key] if key else [])
    api=API(a.port,key); proc=None; guard=None; first=None; runs=[]; err=''; logpath=out/(name+'.log')
    started=time.monotonic()
    try:
        with logpath.open('w',encoding='utf-8') as log:
            proc=subprocess.Popen(launch,cwd=str(Path(exe).parent),stdout=log,stderr=subprocess.STDOUT)
            with ThermalGuard(proc,a.max_temp) as guard:
                api.ready(proc)
                cold_start=time.monotonic()-started
                cool=lambda:wait_cool(a.cool_to,a.cooldown_limit,guard)
                cool(); first=api.chat([user(SHORT)],64,False)
                print(f'Server load {cold_start:.2f}s; first request {first["seconds"]:.2f}s',flush=True)
                for i in range(a.repeats):
                    r=workload(api,i+1,cool); runs.append(r)
                    atomic_json(out/(name+'.partial.json'),{'command':cmd,'runs':runs})
                    print(f'Run {i+1}: gen {r["short"]["timings"]["predicted_per_second"]:.2f}; prefill {r["cold"]["timings"]["prompt_per_second"]:.2f}; code {r["code_ok"]}; tool {r["tool_ok"]}; math {sum(t["passed"] for t in r["math"])}/3; recall {r["recall_ok"]}',flush=True)
    except Exception as e: err=str(e); print('Failed:',err,flush=True)
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=15)
            except subprocess.TimeoutExpired: proc.kill(); proc.wait()
    if guard and guard.reason: err=guard.reason
    samples=guard.samples if guard else []
    logtext=logpath.read_text(encoding='utf-8',errors='replace') if logpath.exists() else ''
    dn,da=drafts(runs)
    if not dn:
        matches=re.findall(r'(\d+)\s+accepted\s*/\s*(\d+)\s+generated',logtext,re.I)
        da=sum(int(x) for x,y in matches); dn=sum(int(y) for x,y in matches)
    row=summarize(name,runs,first,samples,err)
    correct=sum(int(r['code_ok'])+int(r['tool_ok'])+sum(t['passed'] for t in r['math'])+int(r['recall_ok']) for r in runs)
    row.update(engine=label,model=model_name,model_path=str(model),model_bytes=Path(model).stat().st_size,layers_requested=layers,layers_reported=offload(logtext),spec_mode=mode,spec_depth=depth if mode=='mtp' else '',draft_proposed=dn,draft_accepted=da,draft_acceptance=round(da/dn,4) if dn else '',spec_verified=(mode=='none' or dn>0),correct=correct,checks=len(runs)*6,quality_pct=round(correct/max(1,len(runs)*6)*100,2),measured_workload_s=round(statistics.median(sum(v['seconds'] for v in list(r.values()) if isinstance(v,dict) and 'seconds' in v)+sum(t['response']['seconds'] for t in r['math']) for r in runs),2) if runs else '')
    rows.append(row)
    atomic_json(out/(name+'.json'),{'command':cmd,'first_request':first,'runs':runs,'gpu_samples':samples,'summary':row})
    write_summary(out,rows)
    if (guard and guard.reason) or any(x in logtext.lower() for x in ('errordevicelost','device lost','cudaerrordevice','illegal memory access','no kernel image','cuda error: unknown error','cuda error: launch failed','unspecified launch failure','error_device_lost')):
        raise StopSweep(err or 'GPU execution fault. Restart Windows if driver reset, then resume.')
    return row


def ranked(rows,repeats,model=None,mode=None):
    return sorted([r for r in rows if r.get('status')=='ok' and r.get('runs')==repeats and r.get('spec_verified') and r.get('estimated_turn_s') not in ('',None) and (model is None or r.get('model')==model) and (mode is None or r.get('spec_mode')==mode)],key=lambda r:(-quality(r),r['estimated_turn_s'],r.get('measured_workload_s') or float('inf')))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT); p.add_argument('--model',type=Path,default=MODEL)
    p.add_argument('--vulkan',default=shutil.which('llama-server.exe') or shutil.which('llama-server')); p.add_argument('--cuda',type=Path,default=CUDA)
    p.add_argument('--pascalforge',action='store_true',help='Download and execute pinned third-party PascalForge plugin and official matching host/runtime libraries')
    p.add_argument('--forge-exe',type=Path,help='Already installed PascalForge executable')
    p.add_argument('--offline',action='store_true'); p.add_argument('--baseline-only',action='store_true'); p.add_argument('--no-full',action='store_true',help='Skip experimental 99-layer tests')
    p.add_argument('--repeats',type=int,default=2); p.add_argument('--port',type=int,default=8081); p.add_argument('--cool-to',type=int,default=70); p.add_argument('--max-temp',type=int,default=85); p.add_argument('--cooldown-limit',type=int,default=600)
    p.add_argument('--resume',action='store_true',help='Resume latest tournament, skipping previously recorded profiles'); p.add_argument('--retry-failed',action='store_true')
    p.add_argument('--extra-model',type=Path,action='append',default=[],help='Optional local GGUF (including custom compiler output)'); p.add_argument('--moe-model',type=Path,help='Optional local MoE GGUF; CPU expert offload, mmap; not the LookAtMyQuant packed runtime')
    p.add_argument('--self-test',action='store_true')
    a=p.parse_args()
    if a.self_test: return self_test()
    if os.name!='nt': p.error('This benchmark is intended for Windows; use --self-test elsewhere')
    if not a.model.is_file() or not gguf(a.model): p.error('Original model missing or not a GGUF')
    if not 50<=a.cool_to<a.max_temp<=85 or a.repeats<1: p.error('Invalid temperature or repetition settings')
    with socket.socket() as s:
        if s.connect_ex(('127.0.0.1',a.port))==0: p.error('Port busy: close running inference server')
    a.root=a.root.resolve(); a.model=a.model.resolve(); a.extra_model=[m.resolve() for m in a.extra_model]
    if a.moe_model: a.moe_model=a.moe_model.resolve()
    a.root.mkdir(parents=True,exist_ok=True)
    for k in ('TMP','TEMP','HF_HOME','LLAMA_CACHE'):
        path=a.root/('temp' if k in ('TMP','TEMP') else Path('cache')/k.lower()); path.mkdir(parents=True,exist_ok=True); os.environ[k]=str(path)
    base=a.root/'benchmarks-unified'; base.mkdir(exist_ok=True)
    latest=sorted((x for x in base.iterdir() if x.is_dir()),reverse=True)
    if a.resume:
        if not latest: p.error('No run to resume')
        out=latest[0]
    else:
        out=base/time.strftime('%Y%m%d-%H%M%S'); out.mkdir(exist_ok=False)
    rows=json.loads((out/'results.json').read_text(encoding='utf-8')) if (out/'results.json').exists() else []
    setup_file=out/'setup.json'; config={'repeats':a.repeats,'baseline_only':a.baseline_only,'pascalforge':a.pascalforge,'forge_exe':str(a.forge_exe),'no_full':a.no_full,'root':str(a.root),'model':str(a.model),'extra_model':[str(x) for x in a.extra_model],'moe_model':str(a.moe_model),'vulkan':str(a.vulkan),'cuda':str(a.cuda)}
    if setup_file.exists() and json.loads(setup_file.read_text(encoding='utf-8'))!=config: p.error('Resume requires the original options (except --resume, --retry-failed, cooling and offline options)')
    atomic_json(setup_file,config)
    engines=[]; skips=[]
    def add_engine(label,exe,kind):
        try:
            if not exe or not Path(exe).is_file(): raise RuntimeError('missing executable')
            exe=Path(exe).resolve(); dev=device_for(exe,kind); h=inspect(exe,'--help')
            engines.append((label,exe,dev,h)); print('Engine:',label,dev,flush=True)
        except Exception as e: skips.append({'engine':label,'error':str(e)}); print('Skipping engine',label,e,flush=True)
    add_engine('vulkan',a.vulkan,'Vulkan'); add_engine('cuda124',a.cuda,'CUDA')
    if a.pascalforge:
        try:
            stock,forge=install_forge(a.root,a.offline); add_engine('stock13171',stock,'CUDA'); add_engine('forge13171',forge,'CUDA')
        except Exception as e: skips.append({'engine':'PascalForge setup','error':str(e)}); print('PascalForge setup skipped:',e,flush=True)
    elif a.forge_exe: add_engine('forge-local',a.forge_exe,'CUDA')
    atomic_json(out/'skipped.json',skips)
    if not engines: p.error('No supported inference engine found')
    lookup={e[0]:e for e in engines}; models={'original':a.model}
    def persist_skip(label,e):
        skips.append({'candidate':label,'error':str(e)}); atomic_json(out/'skipped.json',skips); print('Skipping',label,e,flush=True)
    try:
        # 1. Exact same existing weights on each runtime; isolate backend changes first.
        for e in engines: test_case(a,out,rows,e,'original',a.model,30)
        base_rank=ranked(rows,a.repeats,'original','none')
        if not base_rank: raise StopSweep('No backend completed the baseline; see logs')
        # Top two reliable backends; always use at least one if only one passes.
        chosen=[lookup[r['engine']] for r in base_rank if r['engine'] in lookup][:2]
        if not a.baseline_only:
            # 2. Published small GGUF variants; compare MTP off/on on same model/backend.
            for name,repo,filename,has_mtp in CANDIDATES:
                try: model=get_model(a.root,repo,filename,a.offline)
                except Exception as e: persist_skip(name,e); continue
                models[name]=model
                # PascalForge's Q4_0 kernels deserve a matched upstream control,
                # even when a different backend won the general-purpose baseline.
                selected=chosen
                if name=='mtp-q4zero':
                    special=[lookup[r['engine']] for r in base_rank if r['engine'] in ('stock13171','forge13171') and r['engine'] in lookup]
                    if len(special)==2: selected=special
                for engine in selected:
                    r=test_case(a,out,rows,engine,name,model,30)
                    if r and r['status']=='ok' and has_mtp:
                        test_case(a,out,rows,engine,name,model,30,'mtp',2)
            # Optional user-provided compiler output or larger local model.
            for i,m in enumerate(a.extra_model):
                if not m.is_file() or not gguf(m): persist_skip(str(m),'missing/non-GGUF'); continue
                name=f'extra{i+1}'; models[name]=m; test_case(a,out,rows,chosen[0],name,m,30)
            if a.moe_model:
                if a.moe_model.is_file() and gguf(a.moe_model) and '--cpu-moe' in chosen[0][3]:
                    models['moe']=a.moe_model; test_case(a,out,rows,chosen[0],'moe',a.moe_model,30,extra=['--cpu-moe'])
                else: persist_skip('moe','Missing local GGUF or --cpu-moe flag')
            # 3. Draft depth 4 on best verified MTP result; compare to depth 2.
            mtp=ranked(rows,a.repeats,mode='mtp')
            if mtp:
                r=mtp[0]; engine=lookup.get(r['engine']); model=models.get(r['model'])
                if engine and model: test_case(a,out,rows,engine,r['model'],model,30,'mtp',4)
            # 4. Minimal-memory speculation on original best backend.
            test_case(a,out,rows,chosen[0],'original',a.model,30,'ngram-simple')
            # 5. Riskier full-residency tests last; smaller quants first; never retry known failed original Vulkan.
            if not a.no_full:
                viable=[r for r in ranked(rows,a.repeats,mode='none') if r['model'] in models and r['model'] not in ('original','moe')]
                if viable:
                    r=min(viable,key=lambda x:(-quality(x),x['model_bytes'],x['estimated_turn_s']))
                    e=lookup.get(r['engine']); m=models[r['model']]
                    if e:
                        full=test_case(a,out,rows,e,r['model'],m,99)
                        if full and full['status']=='ok' and r['model'].startswith('mtp-'): test_case(a,out,rows,e,r['model'],m,99,'mtp',2)
                cuda_candidates=[r for r in base_rank if r['engine']!='vulkan']
                if cuda_candidates:
                    e=lookup.get(cuda_candidates[0]['engine'])
                    if e: test_case(a,out,rows,e,'original',a.model,99)
    except (StopSweep,RuntimeError) as e:
        print('Stopped safely:',e,flush=True)
    finally:
        best=ranked(rows,a.repeats)
        if best:
            atomic_json(out/'ranking.json',best)
            print('\nRanked by correctness, then estimated agent turn:',flush=True)
            for r in best[:10]: print(f'{r["profile"]}: {r["correct"]}/{r["checks"]}, {r["estimated_turn_s"]} s, {r["cold_gen_tps"]} t/s, drafts {r["draft_accepted"]}/{r["draft_proposed"]}',flush=True)
            # Compare actual speculative pairs only if same backend, weights, layers and checks.
            pairs=[]
            for r in best:
                if r['spec_mode']=='none': continue
                control=next((x for x in best if x['engine']==r['engine'] and x['model']==r['model'] and x['layers_requested']==r['layers_requested'] and x['spec_mode']=='none'),None)
                if control:
                    left=json.loads((out/(control['profile']+'.json')).read_text(encoding='utf-8'))['runs']
                    right=json.loads((out/(r['profile']+'.json')).read_text(encoding='utf-8'))['runs']
                    texts=[(a[k]['message'].get('content'),b[k]['message'].get('content')) for a,b in zip(left,right) for k in ('short','cold','code','recall')]
                    pairs.append({'spec':r['profile'],'control':control['profile'],'turn_speedup':round(control['estimated_turn_s']/r['estimated_turn_s'],3),'quality_delta_points':round(r['quality_pct']-control['quality_pct'],2),'exact_text_matches':sum(x==y for x,y in texts),'exact_text_checks':len(texts)})
            atomic_json(out/'speculation_pairs.json',pairs)
        print('Results:',out,flush=True)
        print('Resume with the same options plus --resume. Use --retry-failed only after reviewing logs.',flush=True)


def self_test():
    import tempfile, unittest
    class Checks(unittest.TestCase):
        def test_spec(self):
            self.assertEqual(spec_flags('--spec-type draft-mtp --spec-draft-n-max','mtp',2),['--spec-type','draft-mtp','--spec-draft-n-max','2'])
            self.assertIsNone(spec_flags('--spec-type ngram-simple','mtp',2))
        def test_rank(self):
            rows=[dict(status='ok',runs=2,spec_verified=True,estimated_turn_s=10,correct=10,checks=12),dict(status='ok',runs=2,spec_verified=True,estimated_turn_s=30,correct=12,checks=12),dict(status='ok',runs=2,spec_verified=False,estimated_turn_s=1,correct=12,checks=12)]
            self.assertEqual(ranked(rows,2)[0]['estimated_turn_s'],30)
            self.assertEqual(len(ranked(rows,2)),2)
        def test_hash_and_extract(self):
            with tempfile.TemporaryDirectory() as d:
                p=Path(d); z=p/'test.zip'
                with zipfile.ZipFile(z,'w') as f: f.writestr('../bad.dll',b'GGUFtest'); f.writestr('skip.exe',b'x')
                self.assertEqual(extract_flat(z,p/'out',{'bad.dll'}),{'bad.dll'})
                target=p/'out/bad.dll'; self.assertTrue(gguf(target)); self.assertTrue(valid(target,8,hashlib.sha256(b'GGUFtest').hexdigest())); self.assertFalse((p/'bad.dll').exists())
        def test_offload(self): self.assertEqual(offload('load_tensors: offloaded 32/33 layers to GPU'),'32/33')
        def test_drafts(self): self.assertEqual(drafts([{'math':[],'short':{'timings':{'draft_n':4,'draft_n_accepted':3}}}]),(4,3))
        def test_code(self): self.assertTrue(code_ok(CODE.replace('total(','sum_values('))); self.assertFalse(code_ok('pass'))
        def test_csv(self):
            with tempfile.TemporaryDirectory() as d:
                p=Path(d); write_summary(p,[{'profile':'a','status':'ok'},{'profile':'b','status':'failed','error':'oops'}]); self.assertEqual(len(list(csv.DictReader((p/'results.csv').open()))),2)
        def test_math(self): self.assertEqual(17*23+41,432); self.assertEqual(sum(i%3==0 or i%5==0 for i in range(1,101)),47)
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Checks)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1

if __name__=='__main__': sys.exit(main() or 0)

