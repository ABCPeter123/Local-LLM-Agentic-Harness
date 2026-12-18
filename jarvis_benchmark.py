"""Measure the installed local runtime with each Jarvis performance profile."""
import argparse
import contextlib
import sys
import json
import statistics
import time
from pathlib import Path

from engine import ROOT, server
from jarvis_acceleration import MODES
from unified_local_ai import user

PROMPT=('Write a concise Python function that merges sorted lists without modifying its inputs. '
        'Include a docstring and handle empty lists. Return only the function.')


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
    p.add_argument('--modes',nargs='+',choices=MODES,default=list(MODES))
    p.add_argument('--runs',type=int,default=3)
    p.add_argument('--port',type=int,default=8081)
    p.add_argument('--stage-model',action='store_true')
    p.add_argument('--thermal-mode',choices=('manual','guarded'),default='manual')
    p.add_argument('--json',action='store_true',help='Print full machine-readable results')
    a=p.parse_args(argv)
    if not 1<=a.runs<=10:p.error('--runs must be between 1 and 10')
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
