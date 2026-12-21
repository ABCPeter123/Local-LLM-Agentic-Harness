"""Measure a native, SSD-persisted lookup cache in isolated server runs."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import time

import engine
import unified_local_ai as runtime
from jarvis_acceleration import tuning


TRAIN = (
    'Write a standalone HTML inventory table with a header, CSS and 30 product rows. '
    'Use consistent table markup and distinct product names and quantities. Return only HTML.',
    'Write a standalone HTML reading-list table with a header, CSS and 30 book rows. '
    'Use consistent table markup and distinct titles and authors. Return only HTML.',
    'Write Python code for a least-recently-used cache with get and put methods '
    'and unit tests for eviction. Return code only.',
)
WORKLOADS = {
    'related_html': 'Write a standalone HTML travel table with a header, CSS and 30 destination rows. '
                    'Use consistent table markup and distinct cities and prices. Return only HTML.',
    'related_code': 'Write Python code for an in-memory priority queue with insert, cancel and pop, '
                    'stable FIFO ties and unit tests. Return code only.',
    'new_prose': 'Explain how a database transaction works, using a concrete example. '
                 'Write a clear, self-contained explanation of about 300 words.',
}


def server_command(root, helptext, settings, mode, cache, key, lookup_options=None, draft=None):
    cmd=engine.command(root,8081,helptext,depth=2,config=settings,prompt_lookup=True)
    spec=cmd.index('--spec-type')+1
    cmd[spec]='ngram-cache' if mode=='seed' else (
        'draft-mtp,ngram-mod' if mode=='baseline' else 'draft-mtp,ngram-mod,ngram-cache')
    if draft:
        for flag in ('--spec-draft-model','--spec-draft-ngl','--spec-draft-n-max'):
            if flag not in helptext:raise ValueError('Runtime lacks '+flag)
        cmd[spec]='draft-simple,ngram-mod'
        cmd[cmd.index('--spec-draft-n-max')+1]=str(draft['depth'])
        model=engine.validate_model(root,draft['model'])
        cmd.extend(['--spec-draft-model',str(model),'--spec-draft-ngl',str(draft['layers'])])
    for flag,value in (lookup_options or {}).items():
        if flag not in ('--spec-ngram-mod-n-match','--spec-ngram-mod-n-min','--spec-ngram-mod-n-max'):
            raise ValueError('Unsupported lookup option: '+flag)
        if flag not in helptext or int(value)<1:
            raise ValueError('Unavailable or invalid lookup option: '+flag)
        cmd.extend([flag,str(int(value))])
    if mode!='baseline':
        if '--lookup-cache-dynamic' not in helptext:
            raise RuntimeError('This runtime does not support a dynamic lookup cache')
        cmd.extend(['--lookup-cache-dynamic',str(cache)])
    return cmd+['--api-key',key]


@contextlib.contextmanager
def probe_server(root, settings, mode, cache, log_path, lookup_options=None, draft=None):
    engine.ensure_port(8081)
    runtime.wait_cool(75,90)
    if (runtime.gpu()['vram_mib'] or 0)>1200:
        raise RuntimeError('Another GPU model may be running')
    helptext=runtime.inspect(root/engine.EXE,'--help')
    key=secrets.token_hex(24)
    cmd=server_command(root,helptext,settings,mode,cache,key,lookup_options,draft)
    if os.name!='nt':
        raise RuntimeError('This probe currently requires Windows console signals')
    with log_path.open('w',encoding='utf8') as log:
        proc=subprocess.Popen(cmd,cwd=str((root/engine.EXE).parent),stdout=log,
                              stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        guard=None
        shutdown='already exited'
        try:
            api=runtime.API(8081,key)
            with runtime.ThermalGuard(proc,85) as guard:
                try:
                    api.ready(proc)
                    yield api
                except Exception:
                    if guard.reason:
                        engine.check_guard(guard)
                    raise
                engine.check_guard(guard)
        finally:
            if proc.poll() is None:
                try:
                    proc.send_signal(signal.CTRL_BREAK_EVENT)
                    proc.wait(timeout=25)
                    shutdown='graceful signal sent'
                except (OSError,subprocess.TimeoutExpired):
                    if proc.poll() is None:
                        shutdown='forced termination'
                        proc.terminate()
                        try:proc.wait(timeout=10)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait()
            temps=[s['temp'] for s in guard.samples if s.get('temp') is not None] if guard else []
            status={'guard_reason':guard.reason if guard else '',
                    'max_sampled_temp_c':max(temps,default=None),
                    'exit_code':proc.poll(),'shutdown':shutdown}
            log_path.with_suffix('.status.json').write_text(json.dumps(status,indent=2),encoding='utf8')


def sample(api, prompt, tokens):
    start=time.monotonic()
    reply=api.request('/v1/chat/completions',{
        'model':'local-benchmark','messages':[{'role':'user','content':prompt}],
        'max_tokens':tokens,'temperature':0,'seed':42,'stream':False,'cache_prompt':False,
        'chat_template_kwargs':{'enable_thinking':False}},timeout=120)
    content=reply['choices'][0]['message'].get('content') or ''
    return {'wall_seconds':round(time.monotonic()-start,3),
            'timings':reply.get('timings') or {},
            'finish_reason':reply['choices'][0].get('finish_reason'),
            'content_sha256':hashlib.sha256(content.encode()).hexdigest()}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=Path(r'E:\LocalAI'))
    parser.add_argument('--tokens',type=int,default=384,choices=range(128,1025))
    args=parser.parse_args()
    root=args.root.resolve()
    stamp=time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)
    out=root/'jarvis-state'/('ssd-lookup-probe-'+stamp)
    cache_dir=root/'jarvis-cache'/'ssd-lookup-probes'/stamp
    out.mkdir(parents=True,exist_ok=False);cache_dir.mkdir(parents=True,exist_ok=False)
    settings={'--ctx-size':'16384',**tuning('auto')['settings']}
    seed=cache_dir/'seed.bin'
    (out/'settings.json').write_text(json.dumps({'settings':settings,'tokens':args.tokens,
        'cache_dir':str(cache_dir),'model':str(engine.MODEL)},indent=2),encoding='utf8')
    print('Logs',out,'Cache',cache_dir,flush=True)
    with (out/'results.jsonl').open('x',encoding='utf8',buffering=1) as results:
        for mode in ('baseline','seed','cold','warm'):
            cache={'baseline':None,'seed':seed,'cold':cache_dir/'cold.bin','warm':cache_dir/'warm.bin'}[mode]
            if mode=='warm':
                if not seed.is_file() or not seed.stat().st_size:
                    raise RuntimeError('Native server did not save a usable seed cache')
                shutil.copy2(seed,cache)
            print('Starting',mode,flush=True)
            with probe_server(root,settings,mode,cache,out/(mode+'-server.log')) as api:
                prompts=enumerate(TRAIN,1) if mode=='seed' else WORKLOADS.items()
                for name,prompt in prompts:
                    row={'mode':mode,'workload':name,**sample(api,prompt,args.tokens)}
                    results.write(json.dumps(row)+'\n')
                    print(mode,name,'decode',row['timings'].get('predicted_per_second'),
                          'wall',row['wall_seconds'],flush=True)
            if mode!='baseline':
                print(mode,'cache bytes',cache.stat().st_size if cache.exists() else 'not saved',flush=True)


if __name__=='__main__':
    main()
