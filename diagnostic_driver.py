"""Run a second diagnostic pass over trusted assessment assertions.

The normal, unmodified checks remain the authority for scoring. This script
runs candidate code again to capture comparison values on failure.
"""
import ast
import json
import operator
import reprlib
import runpy
import sys
import traceback
from pathlib import Path

MARKER='LOCALAI_DIAGNOSTIC_JSON:'
PREVIEW=reprlib.Repr()
PREVIEW.maxstring=200;PREVIEW.maxlist=20;PREVIEW.maxtuple=20;PREVIEW.maxdict=12;PREVIEW.maxother=120
OPS={'Eq':operator.eq,'NotEq':operator.ne,'Lt':operator.lt,'LtE':operator.le,
     'Gt':operator.gt,'GtE':operator.ge,'Is':operator.is_,'IsNot':operator.is_not,
     'In':lambda a,b:a in b,'NotIn':lambda a,b:a not in b}


def display(value):
    try:return PREVIEW.repr(value)[:400]
    except Exception:return '<unavailable>'


def compare(left,right,op,expression,message=None):
    if not OPS[op](left,right):
        detail=f'{expression[:400]}; left={display(left)}; right={display(right)}'
        if message is not None:detail+='; message='+display(message())
        raise AssertionError(detail)


class Instrument(ast.NodeTransformer):
    def __init__(self,source):self.source=source
    def visit_Assert(self,node):
        # Leave chained comparisons unchanged. Evaluate custom messages only on failure.
        test=node.test
        if not isinstance(test,ast.Compare) or len(test.ops)!=1:
            return node
        op=type(test.ops[0]).__name__
        if op not in OPS:return node
        expression=ast.get_source_segment(self.source,test) or 'comparison'
        call=ast.Call(func=ast.Name(id='__localai_compare__',ctx=ast.Load()),
            args=[test.left,test.comparators[0],ast.Constant(op),ast.Constant(expression)],keywords=[])
        if node.msg is not None:
            call.args.append(ast.Lambda(args=ast.arguments(posonlyargs=[],args=[],kwonlyargs=[],
                kw_defaults=[],defaults=[]),body=node.msg))
        return ast.copy_location(ast.Expr(value=call),node)


def describe(source,exc):
    frames=traceback.extract_tb(exc.__traceback__)
    check=next((f for f in reversed(frames) if f.filename=='checks.py'),None)
    result={'exception':type(exc).__name__,'message':str(exc)[:1000]}
    if check:
        lines=source.splitlines()
        if 1<=check.lineno<=len(lines):
            result['line']=check.lineno;result['statement']=lines[check.lineno-1].strip()[:400]
        tb=exc.__traceback__
        while tb:
            frame=tb.tb_frame
            if frame.f_code.co_filename=='checks.py':
                names={}
                try:
                    tree=ast.parse(source)
                    nodes=[n for n in ast.walk(tree) if isinstance(n,ast.Name) and n.lineno==check.lineno
                           and isinstance(n.ctx,ast.Load)]
                    for node in nodes[:30]:
                        if node.id in frame.f_locals:
                            value=frame.f_locals[node.id]
                            if type(value) in (str,int,float,bool,list,tuple,dict,set,type(None)):
                                names[node.id]=display(value)
                except (ValueError,SyntaxError,RecursionError):pass
                if names:result['values']=names
            tb=tb.tb_next
    return result


def main():
    source=Path('checks.py').read_text(encoding='utf8')
    result={}
    try:
        namespace=runpy.run_path('candidate.py',run_name='candidate')
        namespace['__localai_compare__']=compare
        tree=ast.fix_missing_locations(Instrument(source).visit(ast.parse(source)))
        exec(compile(tree,'checks.py','exec'),namespace)
        result={'message':'Instrumented checks completed without failure'}
    except Exception as exc:
        result=describe(source,exc)
    print(MARKER+json.dumps(result,ensure_ascii=True),flush=True)


if __name__=='__main__':main()
