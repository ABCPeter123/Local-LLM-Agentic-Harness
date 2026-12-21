"""Measure the installed local runtime with each Jarvis performance profile."""
import argparse
import ast
import contextlib
import os
import re
import sys
import json
import statistics
import time
from pathlib import Path

from engine import ROOT, server
from engine import BASE
from jarvis_acceleration import MODES, tuning
from jarvis_runtime_profile import launch_settings, save_profile
from unified_local_ai import user

PROMPT=('Write a concise Python function that merges sorted lists without modifying its inputs. '
        'Include a docstring and handle empty lists. Return only the function.')
TUNE_PROMPT=('Write only the Python function merge_sorted(left, right). Merge two sorted lists '
             'without changing either input. Include a docstring and handle empty lists.')
SMOKE_PROMPT='Return only a JSON object with the key "answer" and the integer value 42.'
MAX_CONFIGS=16
TUNE_CONTEXT='\n'.join(f'def transform_{i}(value):\n    return value + {i}\n' for i in range(48))


def reuse_prompt(index):
    # A fixed source prefix and changing suffix resemble repeated agent turns.
    return f'Reference source:\n{TUNE_CONTEXT}\nRequest {index}: {TUNE_PROMPT}'


def code_smoke(text):
    """Check shape and bounded merge behavior without executing generated code."""
    text=(text or '').strip()
    if len(text)>16000:return False
    fence=re.fullmatch(r'```(?:python)?\s*\n(.*?)\n```',text,re.S|re.I)
    if fence:text=fence.group(1)
    try:body=ast.parse(text).body
    except (SyntaxError,ValueError,RecursionError):return False
    if len(body)!=1 or not isinstance(body[0],ast.FunctionDef):return False
    fn=body[0]
    shape=(fn.name=='merge_sorted' and [a.arg for a in fn.args.args]==['left','right']
           and bool(ast.get_docstring(fn)) and any(isinstance(n,ast.Return) for n in ast.walk(fn)))
    if not shape:return False
    from jarvis_code_oracle import merge_behavior
    return merge_behavior(fn)


def json_smoke(text):
    try:return json.loads((text or '').strip())=={'answer':42}
    except (ValueError,TypeError):return False


def candidates(modes,depths=None,layers=None,threads=None,batch_threads=None,batch_sizes=None,
               checkpoint_steps=None,kv_types=None,cache_reuse=None):
    """Build one-variable-at-a-time comparisons around the existing launch defaults."""
    base={'mode':modes[0],'depth':2,'layers':99,'threads':None,'batch_threads':None,
          'batch_size':int(BASE['--batch-size']),'checkpoint_step':None,
          'kv_type':BASE['--cache-type-k'],'cache_reuse':None}
    result=[dict(base,name='baseline')]
    choices={'mode':modes,'depth':depths if depths is not None else [0,2,4,6],
             'layers':layers or [],'threads':threads or [],'batch_threads':batch_threads or [],
             'batch_size':batch_sizes or [],'checkpoint_step':checkpoint_steps or [],
             'kv_type':kv_types or [],'cache_reuse':cache_reuse or []}
    for key,values in choices.items():
        for value in values:
            if value==base[key] or any(c.get(key)==value for c in result):continue
            result.append(dict(base,**{key:value,'name':f'{key}={value}'}))
    if len(result)>MAX_CONFIGS:raise ValueError(f'At most {MAX_CONFIGS} configurations are allowed')
    return result


def tuning_sample(api,prompt,tokens,timeout,clock,cache=False):
    payload={'model':'local-benchmark','messages':[user(prompt)],'max_tokens':tokens,
             'temperature':0,'seed':42,'stream':False,'cache_prompt':cache,
             'chat_template_kwargs':{'enable_thinking':False}}
    start=clock()
    response=api.request('/v1/chat/completions',payload,timeout=timeout)
    seconds=max(.001,clock()-start)
    choice=response['choices'][0];timings=response.get('timings') or {}
    return {'seconds':seconds,'tokens':timings.get('predicted_n'),
            'decode_tps':timings.get('predicted_per_second'),
            'prefill_tps':timings.get('prompt_per_second'),
            'prompt_tokens':timings.get('prompt_n'),'cached_tokens':timings.get('cache_n'),
            'text':choice.get('message',{}).get('content') or '',
            'complete':choice.get('finish_reason')=='stop'}


def run_tuning(root,port,configs,runs=3,budget_seconds=900,request_timeout=90,*,
               thermal='manual',ssd_cache_dir=None,stage=False,server_factory=None,clock=time.monotonic):
    """Run bounded, sequential measurements. Never change the user's launch defaults."""
    if not 1<=len(configs)<=MAX_CONFIGS or not 1<=runs<=5:
        raise ValueError('Use 1 to 16 configurations and 1 to 5 runs')
    if budget_seconds<=0 or request_timeout<=0:raise ValueError('Time limits must be positive')
    factory=server_factory or server
    deadline=clock()+budget_seconds;rows=[];stop_reason=None
    # Freeze profile settings for the entire sweep to control changes in free RAM.
    profiles={mode:tuning(mode)['settings'] for mode in dict.fromkeys(c['mode'] for c in configs)}
    def remaining():return deadline-clock()
    def sample(api,prompt,tokens,cache=False):
        left=remaining()
        if left<=0:raise TimeoutError('Benchmark time budget reached')
        return tuning_sample(api,prompt,tokens,min(request_timeout,left),clock,cache)
    for cfg in configs:
        if remaining()<=0:
            stop_reason='Benchmark time budget reached';break
        row={'configuration':cfg,'eligible':False};start=clock()
        try:
            with factory(root,port,performance=cfg['mode'],layers=cfg['layers'],depth=cfg['depth'],
                         config={**profiles[cfg['mode']],**launch_settings(cfg)},
                         ssd_cache_dir=ssd_cache_dir,stage=stage,
                         thermal=thermal,cooldown_limit=max(1,min(60,remaining()))) as api:
                row['startup_seconds']=round(clock()-start,2)
                warmup=sample(api,reuse_prompt(0),192,cache=True)
                row['warmup_seconds']=round(warmup['seconds'],2)
                measured=[]
                for index in range(1,runs+1):
                    sample_row=sample(api,reuse_prompt(index),192,cache=True)
                    ok=sample_row.pop('complete') and code_smoke(sample_row.pop('text'))
                    sample_row.pop('text',None)
                    measured.append({**sample_row,'code_smoke':bool(ok)})
                smoke=sample(api,SMOKE_PROMPT,48)
                json_ok=smoke['complete'] and json_smoke(smoke['text'])
                row.update(runs=measured,median=summarize(measured),json_smoke=bool(json_ok),
                           eligible=bool(json_ok and all(r['code_smoke'] for r in measured)))
        except (OSError,ValueError,RuntimeError,KeyError,IndexError,TypeError,AttributeError) as exc:
            row['eligible']=False;row['error']=str(exc)
            if any(s in str(exc).lower() for s in ('other model servers','port ','gpu memory telemetry',
                                                   'winning runtime or model is missing')):
                stop_reason=str(exc)
        rows.append(row)
        if remaining()<=0 and not stop_reason:stop_reason='Benchmark time budget reached'
        if stop_reason:break
    eligible=[row for row in rows if row['eligible'] and row.get('median',{}).get('seconds') is not None]
    best=min(eligible,key=lambda row:row['median']['seconds']) if eligible else None
    return {'results':rows,'profile_settings':profiles,'winner':best['configuration'] if best else None,
            'winner_median_seconds':best['median']['seconds'] if best else None,
            'stop_reason':stop_reason,'selection':'lowest median reused-prefix request seconds among passing smoke checks'}


def summarize(rows):
    def median(key):
        vals=[float(r[key]) for r in rows if isinstance(r.get(key),(int,float))]
        return round(statistics.median(vals),2) if vals else None
    return {k:median(k) for k in ('decode_tps','prefill_tps','seconds','tokens')}


def measure(api,runs):
    rows=[]
    for _ in range(runs):
        result=api.chat([user(PROMPT)],tokens=96,cache=False)
        t=result['timings']
        rows.append({'prompt_tokens':t.get('prompt_n'),'cached_tokens':t.get('cache_n'), 'decode_tps':t.get('predicted_per_second'),'prefill_tps':t.get('prompt_per_second'),
                     'seconds':result['seconds'],'tokens':t.get('predicted_n')})
    return rows


def measure_reuse(api,runs):
    # A deterministic larger prefix exposes the effect of prompt reuse.
    prefix='\n'.join(f'def item_{i}(value): return value + {i}' for i in range(48))
    messages=[user(prefix+'\nSummarize the common behavior in one sentence.')]
    api.chat(messages,tokens=48,cache=True)
    rows=[]
    for _ in range(runs):
        result=api.chat(messages,tokens=48,cache=True)
        t=result['timings']
        rows.append({'decode_tps':t.get('predicted_per_second'),'prefill_tps':t.get('prompt_per_second'),
                     'seconds':result['seconds'],'tokens':t.get('predicted_n'),
                     'prompt_tokens':t.get('prompt_n'),'cached_tokens':t.get('cache_n')})
    return rows


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT)
    p.add_argument('--ssd-cache-dir',type=Path)
    p.add_argument('--modes',nargs='+',choices=MODES)
    p.add_argument('--runs',type=int,default=3)
    p.add_argument('--port',type=int,default=8081)
    p.add_argument('--stage-model',action='store_true')
    p.add_argument('--thermal-mode',choices=('manual','guarded'),default='manual')
    p.add_argument('--tune-runtime',action='store_true',help='Run an opt-in sequential runtime sweep')
    p.add_argument('--depths',nargs='+',type=int,help='MTP depths, default 0 2 4 6')
    p.add_argument('--gpu-layers',nargs='+',type=int,help='GPU layer counts to compare')
    p.add_argument('--threads',nargs='+',type=int,help='CPU inference thread counts to compare')
    p.add_argument('--batch-threads',nargs='+',type=int,help='CPU batch thread counts to compare')
    p.add_argument('--batch-size',nargs='+',type=int,help='Prompt batch sizes to compare')
    p.add_argument('--checkpoint-step',nargs='+',type=int,help='Context checkpoint minimum steps to compare')
    p.add_argument('--cache-reuse',nargs='+',type=int,help='Minimum cached chunk sizes to compare')
    p.add_argument('--kv-types',nargs='+',choices=('q8_0','f16','q4_0'),help='KV cache types to compare')
    p.add_argument('--budget-min',type=float,help='Soft sweep budget in minutes, default 15')
    p.add_argument('--request-timeout',type=float,help='Maximum seconds per sweep request, default 90')
    p.add_argument('--save-profile',type=Path,help='Save the winning runtime configuration for JARVIS')
    p.add_argument('--json',action='store_true',help='Print full machine-readable results')
    a=p.parse_args(argv)
    if not 1<=a.runs<=10:p.error('--runs must be between 1 and 10')
    if a.tune_runtime:
        if a.runs>5:p.error('--tune-runtime accepts at most 5 measured runs')
        if a.budget_min is not None and not 1<=a.budget_min<=60:p.error('--budget-min must be between 1 and 60')
        if a.request_timeout is not None and not 1<=a.request_timeout<=300:p.error('--request-timeout must be between 1 and 300')
        limits=[('depths',a.depths,0,8),('gpu-layers',a.gpu_layers,0,99),
                ('threads',a.threads,1,os.cpu_count() or 1),
                ('batch-threads',a.batch_threads,1,os.cpu_count() or 1),
                ('batch-size',a.batch_size,64,8192),('checkpoint-step',a.checkpoint_step,1,8192),
                ('cache-reuse',a.cache_reuse,0,8192)]
        for name,values,low,high in limits:
            if values and any(not low<=v<=high for v in values):p.error(f'--{name} values must be between {low} and {high}')
        try:
            configs=candidates(a.modes or ['auto'],a.depths,a.gpu_layers,a.threads,a.batch_threads,
                               a.batch_size,a.checkpoint_step,a.kv_types,a.cache_reuse)
        except ValueError as exc:p.error(str(exc))
        with contextlib.redirect_stdout(sys.stderr):
            report=run_tuning(a.root,a.port,configs,runs=a.runs,budget_seconds=(a.budget_min or 15)*60,
                              request_timeout=a.request_timeout or 90,thermal=a.thermal_mode,
                              ssd_cache_dir=a.ssd_cache_dir,stage=a.stage_model)
        if a.save_profile and report['winner'] and not report['stop_reason']:
            try:save_profile(a.save_profile,report['winner'],a.root)
            except (OSError,ValueError) as exc:
                print('Profile save failed:',exc,file=sys.stderr);return 2
            print('Saved runtime profile:',a.save_profile,file=sys.stderr)
        if a.json:print(json.dumps(report,indent=2))
        else:
            print('Configuration       Startup   Reuse median   Smoke')
            for row in report['results']:
                seconds=row.get('median',{}).get('seconds')
                startup=row.get('startup_seconds')
                print(f"{row['configuration']['name']:<20} {str(startup or '-'):>7}   {str(seconds or '-'):>14}   "
                      f"{'pass' if row['eligible'] else row.get('error','failed smoke')}")
            winner=report['winner']
            print('Lowest passing median request: '+(winner['name'] if winner else 'none'))
            if report['stop_reason']:print('Stopped: '+report['stop_reason'])
            print('Startup and warmup are reported separately. Use --json for configuration details.')
        return 1 if report['stop_reason'] or not report['winner'] else 0
    if any(v is not None for v in (a.depths,a.gpu_layers,a.threads,a.batch_threads,a.batch_size,
                                    a.checkpoint_step,a.cache_reuse,a.kv_types,a.budget_min,a.request_timeout,a.save_profile)):
        p.error('Runtime sweep options require --tune-runtime')
    a.modes=a.modes or list(MODES)
    results={}
    for mode in dict.fromkeys(a.modes):
        start=time.monotonic()
        with contextlib.redirect_stdout(sys.stderr):
            with server(a.root,a.port,performance=mode,ssd_cache_dir=a.ssd_cache_dir,stage=a.stage_model,
                        thermal=a.thermal_mode) as api:
                ready=round(time.monotonic()-start,2)
                rows=measure(api,a.runs);reuse=measure_reuse(api,a.runs)
                results[mode]={'startup_seconds':ready,'median':summarize(rows),'runs':rows,
                               'reused_prefix_median':summarize(reuse),'reused_prefix_runs':reuse,
                               'profile':getattr(api,'profile',{})}
    if a.json:print(json.dumps(results,indent=2))
    else:
        def fmt(value):
            return f'{value:.2f}' if isinstance(value,(int,float)) else 'n/a'
        print('Profile       Startup   Decode       Request    Reused prefix')
        for mode,row in results.items():
            m=row['median'];w=row['reused_prefix_median']
            print(f"{mode:<13} {row['startup_seconds']:>5.2f}s   {fmt(m['decode_tps']):>6} t/s   "
                  f"{fmt(m['seconds']):>5}s      {fmt(w['seconds']):>5}s")
        best=max(results,key=lambda mode:results[mode]['median']['decode_tps'] or 0)
        print('Highest measured decode speed: '+best)
        print('Use --json for full timings and cache support details.')
    return 0


if __name__=='__main__':raise SystemExit(main())
