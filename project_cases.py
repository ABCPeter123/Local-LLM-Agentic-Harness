"""Focused dependency and precision regression fixture; verifier stays outside workspace."""
EXACT_BILLING = (
    'billing-contract',
    'Repair billing.total, refunds.refund and allocation.part to use exact integer cents and floor percentage amounts, even beyond 2**53. Reject amounts that are negative or not actual integers (including bool), and percentages outside 0..100 or not actual integers, with ValueError. Accept only gold, silver and none tiers; reject invalid tiers including unhashable objects with ValueError. Keep public names, current rates and shared helper. Do not change unrelated modules.',
    {'billing.py':'from tariff import charge_discount\n\ndef total(cents,tier):\n    return cents-charge_discount(cents,tier)\n',
     'tariff.py':'from allocation import part\n\nRATES={"gold":20,"silver":10,"none":0}\n\ndef charge_discount(cents,tier):\n    return part(cents,RATES[tier])\n',
     'refunds.py':'from allocation import part\n\ndef refund(cents,percent):\n    return part(cents,percent)\n',
     'allocation.py':'def part(amount,percent):\n    return int(amount*percent/100)\n',
     **{f'unrelated_{i:02}.py':f'def format_label(value):\n    return "label_{i}:" + str(value)\n' for i in range(20)}},
    '''from billing import total
from refunds import refund
from allocation import part
import random

def reject(fn,*args):
    try: fn(*args)
    except ValueError: return
    raise AssertionError((fn.__name__,args))
for bad in (True,False,-1,1.25,'2',None):
    reject(part,bad,20); reject(total,bad,'gold'); reject(refund,bad,20)
for bad in (True,False,-1,101,1.25,'20',None):
    reject(part,100,bad); reject(refund,100,bad)
for bad in ('bronze','',None,[],{},True):
    reject(total,100,bad)
rng=random.Random(2026)
for amount in [0,1,99,100,2**53+1,2**80+123,10**100+999]+[rng.randrange(0,10**30) for _ in range(60)]:
    for tier,pct in [('gold',20),('silver',10),('none',0)]:
        assert type(total(amount,tier)) is int
        assert total(amount,tier)==amount-amount*pct//100
    for pct in (0,1,17,33,99,100):
        assert type(part(amount,pct)) is int
        assert part(amount,pct)==refund(amount,pct)==amount*pct//100
''')
