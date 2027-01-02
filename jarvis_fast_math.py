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
    # Support "18% of 2,450, plus 37" and similar comma-grouped percentage expressions.
    pct_match=re.fullmatch(
        r"\s*(?:please\s+)?(?:what\s+is|what['’]s|calculate|compute|evaluate|solve)\s+"
        r"(\d+(?:\.\d+)?)\s*%\s+of\s+\$?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)"
        r"(?:\s*,?\s*(plus|minus|\+|-)\s*\$?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?))?\s*[?]?\s*",
        task,re.I)
    if pct_match:
        rate_s,base_s,op,tail_s=pct_match.groups()
        rate=Decimal(rate_s);base=Decimal(base_s.replace(',',''))
        value=base*rate/Decimal(100)
        if op and tail_s:
            tail=Decimal(tail_s.replace(',',''))
            value=value+tail if op.lower() in ('plus','+') else value-tail
        formatted=format(value.normalize(),'f') if value!=0 else '0'
        if '.' in formatted:formatted=formatted.rstrip('0').rstrip('.')
        expr=f'{rate_s}% of {base_s}'+(f' {op} {tail_s}' if op and tail_s else '')
        return {'status':'verified','answer':f'{expr} = {formatted}'}
    match=re.fullmatch(r"\s*(?:please\s+)?(?:what\s+is|what['’]s|calculate|compute|evaluate|solve)\s+"
                       r"([\d,\s.+*/%()\-]+?)\s*[?]?\s*",task,re.I)
    if not match:return None
    expression=match[1].strip()
    # Reject bare dates like 2026-01-01 or 12/25/2026 and slang ratios like 24/7.
    if re.fullmatch(r'\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4}|24/7|50/50|9/11',expression):return None
    cleaned_expr=re.sub(r'(?<=\d),(?=\d{3}(?!\d))','',expression)
    if ',' in cleaned_expr:return None
    try:
        tree=ast.parse(cleaned_expr,mode='eval')
        if not any(isinstance(node,ast.BinOp) for node in ast.walk(tree)):return None
        result=display(calculate(cleaned_expr))
    except SyntaxError:return None
    except ZeroDivisionError:
        return {'status':'verified','answer':'Division by zero is undefined.'}
    except (ValueError,OverflowError):
        return {'status':'completed_unverified','answer':'This calculation exceeds the supported limits.'}
    return {'status':'verified','answer':expression+' = '+result}
