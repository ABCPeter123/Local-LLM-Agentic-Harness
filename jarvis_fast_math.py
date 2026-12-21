"""Answer explicit arithmetic with the existing exact calculator."""
import ast
from decimal import Decimal, localcontext
from fractions import Fraction
import re

from agent import calculate


def display(value):
    fraction=Fraction(value)
    if fraction.denominator==1:return str(fraction.numerator)
    remaining=fraction.denominator
    twos=fives=0
    while remaining%2==0:remaining//=2;twos+=1
    while remaining%5==0:remaining//=5;fives+=1
    places=max(twos,fives)
    if remaining!=1 or places>24:return str(fraction)
    with localcontext() as context:
        context.prec=len(str(abs(fraction.numerator)))+places+4
        return format(Decimal(fraction.numerator)/Decimal(fraction.denominator),'f').rstrip('0').rstrip('.')


def answer(task):
    if not isinstance(task,str) or len(task)>300:return None
    match=re.fullmatch(r"\s*(?:please\s+)?(?:what\s+is|what['’]s|calculate|compute|evaluate|solve)\s+"
                       r"([\d\s.+*/%()\-]+?)\s*[?]?\s*",task,re.I)
    if not match:return None
    expression=match[1].strip()
    try:
        tree=ast.parse(expression,mode='eval')
        if not any(isinstance(node,ast.BinOp) for node in ast.walk(tree)):return None
        result=display(calculate(expression))
    except SyntaxError:return None
    except ZeroDivisionError:
        return {'status':'verified','answer':'Division by zero is undefined.'}
    except (ValueError,OverflowError):
        return {'status':'completed_unverified','answer':'This calculation exceeds the supported limits.'}
    return {'status':'verified','answer':expression+' = '+result}
