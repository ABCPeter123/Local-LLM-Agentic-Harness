"""Short paired V5/V6 evaluation; no downloads. Generated code is NOT sandboxed."""
import argparse, json, sys, time
from pathlib import Path
from agent import Agent, Workspace, atomic
from engine import ROOT, server
from evaluate import QUICK_CASES

MULTI=(
    'order-policy',
    'Implement all three requirements: in pricing.py, validate quantity is a positive integer (not bool) and price is a nonnegative integer (not bool), raising ValueError otherwise. In discounts.py, reject unknown tiers with ValueError and preserve existing discount percentages. In orders.py, apply the discount once, rounding the discount down to integer cents; preserve all public functions and return keys. All requirements must be verified together.',
    {'pricing.py':'def subtotal(price, quantity):\n    return price * quantity\n',
     'discounts.py':'def percent(tier):\n    return {"gold":20,"silver":10}.get(tier,0)\n',
     'orders.py':'from pricing import subtotal\nfrom discounts import percent\n\ndef order(price, quantity, tier):\n    total = subtotal(price, quantity)\n    return {"subtotal":total,"total":total-percent(tier)}\n'},
    '''from pricing import subtotal
from discounts import percent
from orders import order
import random

def reject(fn,*args):
    try: fn(*args)
    except ValueError: return
    raise AssertionError((fn.__name__,args))
for invalid in (True,False,0,-1,1.5,'2',None):
    reject(subtotal,5,invalid)
    reject(order,5,invalid,'gold')
for invalid in (True,False,-1,1.5,'2',None):
    reject(subtotal,invalid,2)
    reject(order,invalid,2,'gold')
for invalid in ('bronze','',None):
    reject(percent,invalid)
    reject(order,5,2,invalid)
assert percent('gold')==20 and percent('silver')==10 and percent('none')==0
rng=random.Random(42)
for _ in range(50):
    price=rng.randrange(1000); qty=rng.randrange(1,30)
    for tier,pct in [('gold',20),('silver',10),('none',0)]:
        total=price*qty
        assert order(price,qty,tier)=={'subtotal':total,'total':total-total*pct//100}
''')
# Explicitly define the valid undiscounted tier in the objective to avoid ambiguity.
MULTI=(MULTI[0],MULTI[1]+' The only valid tiers are gold, silver and none (zero percent).',MULTI[2],MULTI[3])
CASES=[QUICK_CASES[0],QUICK_CASES[1],MULTI]

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--port',type=int,default=8081);p.add_argument('--budget-min',type=float,default=4);p.add_argument('--steps',type=int,default=18);p.add_argument('--v6-only',action='store_true');p.add_argument('--allow-execute-generated-code',action='store_true');a=p.parse_args()
    if not a.allow_execute_generated_code:p.error('Explicit generated-code execution authorization required; not a sandbox')
    if a.budget_min<=0 or not 1<=a.steps<=30:p.error('Positive budget and 1–30 steps required')
    root=a.root.resolve();out=root/'agent-evaluation-v6'/time.strftime('%Y%m%d-%H%M%S');out.mkdir(parents=True,exist_ok=False)
    deadline=time.monotonic()+a.budget_min*60;rows=[]
    with server(root,a.port) as api:
        for i,(name,task,files,test) in enumerate(CASES):
            # Alternate order to mitigate thermal and warm-up ordering bias.
            modes=[True] if a.v6_only else ([False,True] if i%2==0 else [True,False])
            for smart in modes:
                if time.monotonic()>=deadline:break
                start=time.monotonic();mode='v6' if smart else 'v5';case_id=name+'-'+mode
                work=out/'workspaces'/case_id;state=out/'state'/case_id;work.mkdir(parents=True);state.mkdir(parents=True)
                for path,content in files.items():(work/path).write_text(content,encoding='utf8')
                verifier=state/'test.py';verifier.write_text('import sys\nsys.path.insert(0,'+repr(str(work))+')\n'+test,encoding='utf8')
                ws=Workspace(work,state,True,[sys.executable,str(verifier)],approval=lambda _:False)
                try:r=Agent(api,ws,task,state/'checkpoint.json',a.steps,smart=smart).run()
                finally:ws.db.close()
                r.update(case=name,mode=mode,seconds=round(time.monotonic()-start,2));rows.append(r);atomic(out/'results.json',json.dumps(rows,indent=2).encode())
                print(f'{case_id}: {r["status"]}; {r["seconds"]}s; {r["model_calls"]} calls; {r["tokens"]} tokens; prefetched {r["prefetched_files"]}',flush=True)
                if r['status']=='interrupted':print('Interrupted; stopping sweep.');return
            if time.monotonic()>=deadline:break
    for mode in ('v5','v6'):
        rr=[r for r in rows if r['mode']==mode]
        if rr:print(f'{mode}: {sum(r["status"]=="verified" for r in rr)}/{len(rr)} verified; {sum(r["seconds"] for r in rr):.2f}s total; {sum(r["model_calls"] for r in rr)} calls; {sum(r["tokens"] for r in rr)} tokens')
    pairs=[]
    for name,_,_,_ in CASES:
        left=next((r for r in rows if r['case']==name and r['mode']=='v5'),None);right=next((r for r in rows if r['case']==name and r['mode']=='v6'),None)
        if left and right:pairs.append({'case':name,'v5_status':left['status'],'v6_status':right['status'],'v5_seconds':left['seconds'],'v6_seconds':right['seconds'],'v5_calls':left['model_calls'],'v6_calls':right['model_calls']})
    atomic(out/'paired.json',json.dumps(pairs,indent=2).encode());print('Results:',out)
if __name__=='__main__':main()
