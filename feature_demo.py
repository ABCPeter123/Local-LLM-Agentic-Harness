"""Fresh local Python feature project. No dependency on JARVIS defects."""
import argparse
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

from engine import ROOT
from engineering_queue import single_task

STARTER = '''def subtotal(items):
    return sum(price * quantity for price, quantity in items)


def checkout(items):
    return subtotal(items)
'''
REGRESSION = '''from cart import subtotal, checkout
items = [(250, 2), (375, 1)]
assert subtotal(items) == 875
assert checkout(items) == 875
assert checkout([]) == 0
'''
ACCEPTANCE = '''from cart import checkout
from discounts import apply_discount
items = [(250, 2), (375, 1)]
before = list(items)
assert apply_discount(875, None) == 875
assert apply_discount(875, "SAVE10") == 788
assert apply_discount(9, "SAVE10") == 9
assert apply_discount(0, "SAVE10") == 0
assert checkout(items, "SAVE10") == 788
assert checkout(items) == 875 and items == before
try:
    checkout(items, "UNKNOWN")
except ValueError:
    pass
else:
    raise AssertionError("unknown discount must raise ValueError")
'''
OBJECTIVE = (
    'Create discounts.py with apply_discount(subtotal, code=None). All amounts are integer cents. '
    'For None return subtotal unchanged. For "SAVE10" subtract floor(subtotal / 10). '
    'For any other code raise ValueError. Update cart.checkout(items, code=None) '
    'to call apply_discount(subtotal(items), code). Preserve subtotal and the old '
    'checkout(items) behavior. Do not mutate inputs or use dependencies outside the standard library.'
)


def prepare(root):
    """Create a separate, committed starter project and external verifiers."""
    root=Path(root).resolve(strict=True)
    base=root/'feature-demos'/('cart-'+uuid.uuid4().hex)
    source=base/'source';source.mkdir(parents=True,exist_ok=False)
    (source/'cart.py').write_text(STARTER,encoding='utf8')
    reg=base/'regression.py';reg.write_text(REGRESSION,encoding='utf8')
    check=base/'acceptance.py';check.write_text(ACCEPTANCE,encoding='utf8')
    def git(*args):
        try:
            # Passing the mapping preserves empty values after Windows environment changes.
            subprocess.run(['git','-C',str(source),*args],env=os.environ.copy(),
                           check=True,capture_output=True,timeout=20)
        except subprocess.CalledProcessError as exc:
            detail=exc.stderr.decode('utf8',errors='replace').strip()
            raise RuntimeError(f'git {args[0]} failed: {detail or exc.returncode}') from exc
    git('init');git('config','user.name','LocalAI Demo');git('config','user.email','demo@example.invalid')
    git('add','cart.py');git('commit','-m','Starter cart project')
    return source,reg,check


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--port',type=int,default=8081)
    p.add_argument('--budget-min',type=float,default=2);p.add_argument('--approve',action='store_true')
    p.add_argument('--allow-execute-generated-code',action='store_true')
    a=p.parse_args()
    if not a.approve or not a.allow_execute_generated_code:p.error('Review source and verifier; explicit approval and execution authorization required')
    if not 0<a.budget_min<=10:p.error('Budget must be 0-10 minutes')
    source,reg,check=prepare(a.root)
    queue,state=single_task(source,a.root,OBJECTIVE,['cart.py','discounts.py'],reg,check,port=a.port,budget=a.budget_min*60)
    print(json.dumps(state,indent=2));print('Starter repo:',source);print('Queue:',queue)
    if state['accepted']:print('Verified proposal:',queue/'proposal.patch')
    return 0 if state['accepted'] else 2


if __name__=='__main__':sys.exit(main())
