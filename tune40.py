"""Offline sweep on the installed winning model. Preserves baseline and original runtime."""
import argparse,json,time
from pathlib import Path
from types import SimpleNamespace
import unified_local_ai as u
from engine import ROOT,EXE,MODEL,BASE,ensure_port

def profiles(extended=False):
    p=[('baseline',2,{}),('mtp1',1,{}),('mtp3',3,{}),('mtp4',4,{}),('mtp6',6,{}),('batch256',2,{'--batch-size':'256','--ubatch-size':'128'}),('batch512',2,{'--batch-size':'512','--ubatch-size':'128'}),('batch64',2,{'--batch-size':'64','--ubatch-size':'32'}),('threads2',2,{'--threads':'2'}),('fp16',2,{'--cache-type-k':'f16','--cache-type-v':'f16'}),('draft-gpu',2,{'--spec-draft-ngl':'99','--spec-draft-device':'CUDA0'}),('draft-ub32',2,{'--spec-draft-n-ubatch':'32'}),('draft-pmin',4,{'--spec-draft-p-min':'0.1'})]
    if extended: p.extend([('ctx16k',2,{'--ctx-size':'16384'}),('ctx32k',2,{'--ctx-size':'32768'}),('ctx4k',2,{'--ctx-size':'4096'})])
    return p

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--port',type=int,default=8081);p.add_argument('--resume',type=Path);p.add_argument('--retry-failed',action='store_true');p.add_argument('--extended',action='store_true');p.add_argument('--quick',action='store_true',help='Screen only baseline and MTP depths 1/3/4');p.add_argument('--repeats',type=int,default=2,choices=(1,2,3));p.add_argument('--profile',action='append');a=p.parse_args()
    a.cool_to=70;a.cooldown_limit=300;a.max_temp=85
    root=a.root.resolve();exe=root/EXE;model=root/MODEL
    if not exe.is_file() or not model.is_file(): p.error('Missing winner runtime/model; run unified optimizer first')
    ensure_port(a.port);helptext=u.inspect(exe,'--help');device=u.device_for(exe,'CUDA')
    if 'draft-mtp' not in helptext or '--spec-draft-n-max' not in helptext or '--api-key' not in helptext: p.error('Required flags unavailable')
    out=a.resume.resolve() if a.resume else root/'benchmarks-40plus'/time.strftime('%Y%m%d-%H%M%S');out.mkdir(parents=True,exist_ok=True)
    settings={'repeats':a.repeats,'model':str(model),'exe':str(exe),'extended':a.extended,'quick':a.quick}
    if (out/'settings.json').exists() and json.loads((out/'settings.json').read_text())!=settings:p.error('Resume requires same original flags')
    u.atomic_json(out/'settings.json',settings)
    rows=json.loads((out/'results.json').read_text()) if (out/'results.json').exists() else []
    pp=profiles(a.extended)
    if a.quick:pp=pp[:4]
    if a.profile:pp=[x for x in pp if x[0] in a.profile]
    try:
        for name,depth,config in pp:
            if any(k not in helptext for k in config):print('Skipping unsupported flags',name);continue
            u.BASE={**BASE,**config}
            # Unique engine label isolates each profile's checkpoint and logs.
            u.test_case(a,out,rows,(name,exe,device,helptext),'q4zero',model,99,'mtp',depth)
    except (u.StopSweep,RuntimeError,KeyboardInterrupt) as e: print('Sweep stopped:',e)
    finally:
        u.BASE=dict(BASE)
        best=u.ranked(rows,a.repeats)
        baseline=next((r for r in best if r['engine']=='baseline'),None)
        eligible=[r for r in best if baseline and r['correct']>=baseline['correct']]
        u.atomic_json(out/'ranking.json',best)
        u.atomic_json(out/'eligible.json',eligible)
        print('\nResults:',out)
        for r in best:print(f"{r['engine']}: {r['correct']}/{r['checks']} correct; {r['short_gen_tps']} short t/s; {r['cold_gen_tps']} long t/s; {r['estimated_turn_s']} s; {r['draft_acceptance']} acceptance")
        if eligible:print('Best estimated turn meeting baseline correctness:',eligible[0]['profile'])
        if baseline and eligible:
            fast=max(eligible,key=lambda r:r['short_gen_tps']);print('Highest short generation meeting baseline correctness:',fast['profile'],fast['short_gen_tps'])
        print('No configuration is installed automatically. Validate real agent task success and long context separately.')
if __name__=='__main__':main()
