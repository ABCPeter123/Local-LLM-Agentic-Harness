"""Windows llama.cpp benchmark for the user's GTX 1050 Ti. Standard library only."""
import argparse, csv, json, os, shutil, socket, statistics, subprocess, time, urllib.request
from pathlib import Path

ROOT = Path(r'E:\LocalAI')
MODEL = ROOT / 'models' / 'ollama' / 'blobs' / 'sha256-a9d0a3e1d8c91732a3812becd31f8d4a8ff57414903f226306069f0437e2ac50'
# name, context, flash, cache, generation threads, prompt threads, batch, microbatch
PROFILES = [
    ('baseline-8k',8192,'on','q8_0',6,6,64,32),
    ('batch-128',8192,'on','q8_0',6,6,128,64),
    ('batch-256',8192,'on','q8_0',6,6,256,128),
    ('threads-4',8192,'on','q8_0',4,6,128,64),
    ('prompt-12',8192,'on','q8_0',6,12,128,64),
    ('fp16-8k',8192,'off','f16',6,6,128,64),
]
SHORT = 'Explain binary search trees in detail with Python examples.'
LONG = '\n'.join([f'Component {i}: The repository has a Python service that reads data, validates input, returns structured JSON, and handles failures. Its tests check malformed input, duplicate records and missing fields. Review these constraints before proposing any change.' for i in range(1, 29)]) + '\nDescribe a concrete testing and refactoring plan with Python examples. Include edge cases and explain each step.'

def request(port, path, payload=None, timeout=300):
    body = None if payload is None else json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(f'http://127.0.0.1:{port}{path}', data=body, headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)

def ready(proc, port):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f'Server exited with code {proc.returncode}')
        try:
            if request(port,'/health',timeout=2).get('status') == 'ok': return
        except (OSError, ValueError): pass
        time.sleep(1)
    raise TimeoutError('Server did not become ready')

def query(port, prompt, tokens):
    r = request(port, '/v1/chat/completions', {'model':'qwen3.5','messages':[{'role':'user','content':prompt}], 'max_tokens':tokens,'temperature':0,'stream':False,'cache_prompt':False,'chat_template_kwargs':{'enable_thinking':False}})
    t = r['timings']
    if t['predicted_n'] < 32 or t['prompt_n'] <= 0 or t['predicted_per_second'] <= 0 or t['prompt_per_second'] <= 0:
        raise RuntimeError(f'Invalid or too-short benchmark: {t}')
    return t

def gpu():
    try:
        return subprocess.check_output(['nvidia-smi','--query-gpu=memory.used,temperature.gpu','--format=csv,noheader,nounits'], text=True, timeout=10).strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError): return ''

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--server',default=shutil.which('llama-server.exe') or shutil.which('llama-server'))
    p.add_argument('--model',type=Path,default=MODEL)
    p.add_argument('--output',type=Path,default=ROOT/'benchmarks')
    p.add_argument('--port',type=int,default=8081)
    p.add_argument('--device',default='Vulkan0')
    p.add_argument('--layers',type=int,default=30)
    p.add_argument('--repeats',type=int,default=2)
    p.add_argument('--cooldown',type=int,default=15)
    p.add_argument('--profile',choices=[x[0] for x in PROFILES],action='append')
    a=p.parse_args()
    if a.repeats<1 or a.cooldown<0: p.error('Invalid repeats or cooldown')
    if not a.server or not a.model.is_file(): p.error('Server or model file not found')
    with socket.socket() as s:
        if s.connect_ex(('127.0.0.1',a.port)) == 0: p.error('Port in use. Stop the existing server first (Ctrl+C).')
    out=a.output/time.strftime('%Y%m%d-%H%M%S'); out.mkdir(parents=True,exist_ok=False)
    rows=[]
    for name,ctx,flash,cache,threads,bthreads,batch,ubatch in PROFILES:
        if a.profile and name not in a.profile: continue
        args=[a.server,'-m',str(a.model),'--device',a.device,'--fit','off','--gpu-layers',str(a.layers),'--ctx-size',str(ctx),'--threads',str(threads),'--threads-batch',str(bthreads),'--batch-size',str(batch),'--ubatch-size',str(ubatch),'--flash-attn',flash,'--cache-type-k',cache,'--cache-type-v',cache,'--cache-ram','256','--parallel','1','--jinja','--host','127.0.0.1','--port',str(a.port)]
        print(f'\nTesting {name}',flush=True)
        proc=None; results=[]
        try:
            with (out/f'{name}.log').open('w',encoding='utf-8') as log:
                proc=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT)
                ready(proc,a.port)
                query(a.port,SHORT,64)
                for i in range(a.repeats):
                    short=query(a.port,SHORT,256)
                    long=query(a.port,LONG,128)
                    results.append({'short':short,'long':long,'gpu_mib_temp':gpu()})
                    print(f'Run {i+1}: short gen {short["predicted_per_second"]:.2f}, long prompt {long["prompt_per_second"]:.2f}, long gen {long["predicted_per_second"]:.2f}',flush=True)
            gen=statistics.median(x['long']['predicted_per_second'] for x in results)
            pp=statistics.median(x['long']['prompt_per_second'] for x in results)
            shortgen=statistics.median(x['short']['predicted_per_second'] for x in results)
            # Representative uncached agent turn: 1500 prompt + 256 output tokens.
            row={'profile':name,'status':'ok','short_gen_tps':round(shortgen,2),'long_gen_tps':round(gen,2),'long_prompt_tps':round(pp,2),'estimated_turn_seconds':round(1500/pp+256/gen,2),'gpu_mib_temp':results[-1]['gpu_mib_temp'],'error':''}
        except Exception as e:
            row={'profile':name,'status':'failed','short_gen_tps':'','long_gen_tps':'','long_prompt_tps':'','estimated_turn_seconds':'','gpu_mib_temp':gpu(),'error':str(e)}
            print(f'Failed: {e}',flush=True)
        finally:
            if proc and proc.poll() is None:
                proc.terminate()
                try: proc.wait(timeout=15)
                except subprocess.TimeoutExpired: proc.kill(); proc.wait()
        rows.append(row)
        (out/f'{name}.json').write_text(json.dumps({'command':args,'measurements':results,'summary':row},indent=2),encoding='utf-8')
        with (out/'results.csv').open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=list(row));w.writeheader();w.writerows(rows)
        log_text=(out/f'{name}.log').read_text(encoding='utf-8',errors='replace') if (out/f'{name}.log').exists() else ''
        if 'ErrorDeviceLost' in log_text or 'device lost' in log_text.lower():
            print('GPU device lost. Stopping sweep; restart Windows before retrying.',flush=True);break
        time.sleep(a.cooldown)
    valid=sorted((x for x in rows if x['status']=='ok'),key=lambda x:x['estimated_turn_seconds'])
    print('\nResults:',out/'results.csv')
    if valid: print('Fastest estimated uncached agent turn:',valid[0])
    else: print('No successful profiles. Inspect the log files.')

if __name__=='__main__': main()
