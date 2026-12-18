"""Run a second diagnostic pass over trusted assessment assertions.

The normal, unmodified checks remain the authority for scoring. This script
runs candidate code again to capture comparison values on failure.
"""
import ast
import json
import linecache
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
    tb=exc.__traceback__
    while tb:
        frame=tb.tb_frame
        if Path(frame.f_code.co_filename).name=='candidate.py':
            line=tb.tb_lineno
            names=frame.f_code.co_varnames[:frame.f_code.co_argcount+frame.f_code.co_kwonlyargcount]
            args={name:display(frame.f_locals[name]) for name in names if name in frame.f_locals}
            detail={'function':frame.f_code.co_name,'line':line,
                    'source':linecache.getline(frame.f_code.co_filename,line).strip()[:240]}
            if args:detail['arguments']=dict(list(args.items())[:6])
            result['candidate_frame']=detail
        tb=tb.tb_next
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


class CandidateCalls(ast.NodeTransformer):
    """Observe direct candidate calls in assertions without evaluating them twice."""
    def __init__(self,source,names):
        self.source=source;self.names=names

    def visit_Call(self,node):
        direct=isinstance(node.func,ast.Name) and node.func.id in self.names
        expression=ast.get_source_segment(self.source,node) if direct else None
        node=self.generic_visit(node)
        if not direct:return node
        thunk=ast.Lambda(args=ast.arguments(posonlyargs=[],args=[],kwonlyargs=[],
            kw_defaults=[],defaults=[]),body=node)
        call=ast.Call(func=ast.Name(id='__localai_track__',ctx=ast.Load()),
            args=[thunk,ast.Constant(expression or 'candidate call'),ast.Constant(node.lineno)],keywords=[])
        return ast.copy_location(call,node)


class Collect(Instrument):
    """Record failed assertions while preserving their original evaluation order."""
    def __init__(self,source,candidate_names=()):
        super().__init__(source)
        self.candidate_names=set(candidate_names)

    def tracked(self,value):
        # Only wrap direct calls to candidate functions in statement position.
        if not (isinstance(value,ast.Call) and isinstance(value.func,ast.Name)
                and value.func.id in self.candidate_names):return value
        expression=ast.get_source_segment(self.source,value) or value.func.id
        thunk=ast.Lambda(args=ast.arguments(posonlyargs=[],args=[],kwonlyargs=[],
            kw_defaults=[],defaults=[]),body=value)
        return ast.copy_location(ast.Call(func=ast.Name(id='__localai_track__',ctx=ast.Load()),
            args=[thunk,ast.Constant(expression),ast.Constant(value.lineno)],keywords=[]),value)

    def visit_Assign(self,node):
        node.value=self.tracked(node.value)
        return node

    def visit_Expr(self,node):
        node.value=self.tracked(node.value)
        return node

    def visit_Assert(self,node):
        def observe(test):
            # An AND must stop at its first false operand, just like the original.
            if isinstance(test,ast.BoolOp) and isinstance(test.op,ast.And):
                return ast.copy_location(ast.BoolOp(op=ast.And(),values=[observe(v) for v in test.values]),test)
            return self.observe_leaf(test,node)
        return ast.copy_location(ast.Expr(value=observe(node.test)),node)

    def observe_leaf(self,test,node):
        names=sorted({n.id for part in (test,node.msg) if part is not None
                      for n in ast.walk(part) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)})
        expression=ast.get_source_segment(self.source,test) or 'assertion'
        calls=CandidateCalls(self.source,self.candidate_names)
        if isinstance(test,ast.Compare) and len(test.ops)==1 and type(test.ops[0]).__name__ in OPS:
            args=[calls.visit(test.left),calls.visit(test.comparators[0]),ast.Constant(type(test.ops[0]).__name__)]
            helper='__localai_observe_compare__'
        else:
            args=[calls.visit(test)]
            helper='__localai_observe_truth__'
        args.extend([ast.Constant(expression),ast.Constant(node.lineno),
                     ast.Call(func=ast.Name(id='locals',ctx=ast.Load()),args=[],keywords=[]),
                     ast.Tuple(elts=[ast.Constant(n) for n in names],ctx=ast.Load())])
        if node.msg is not None:
            args.append(ast.Lambda(args=ast.arguments(posonlyargs=[],args=[],kwonlyargs=[],
                kw_defaults=[],defaults=[]),body=node.msg))
        call=ast.Call(func=ast.Name(id=helper,ctx=ast.Load()),args=args,keywords=[])
        return ast.copy_location(call,test)


def collect_failures(source,namespace):
    failures=[];last_call={}
    candidate_names={name for name,value in namespace.items() if callable(value) and not name.startswith('_')}
    def track(thunk,expression,line):
        last_call.clear()
        last_call.update(expression=expression[:300],line=line)
        try:value=thunk()
        except Exception as exc:
            last_call['raised']=type(exc).__name__+': '+str(exc)[:200]
            raise
        last_call.update(expression=expression[:300],returned=display(value),line=line)
        return value
    def recent_call(line):
        return dict(last_call) if last_call and 0<=line-last_call['line']<=6 else None
    def record(line,expression,local,names,message,**values):
        if len(failures)>=4:return
        row={'line':line,'assertion':expression[:300],**values}
        context={name:display(local[name]) for name in names if name in local and
                 type(local[name]) in (str,int,float,bool,list,tuple,dict,set,type(None))}
        if context:row['context']=context
        call=recent_call(line)
        if call:row['last_call']=call
        if message is not None:
            try:row['message']=display(message())
            except Exception:row['message']='<unavailable>'
        failures.append(row)
    def observe_compare(left,right,op,expression,line,local,names,message=None):
        ok=bool(OPS[op](left,right))
        if not ok:
            record(line,expression,local,names,message,left=display(left),right=display(right))
        return ok
    def observe_truth(value,expression,line,local,names,message=None):
        ok=bool(value)
        if not ok:record(line,expression,local,names,message,actual=display(value))
        return ok
    namespace['__localai_observe_compare__']=observe_compare
    namespace['__localai_observe_truth__']=observe_truth
    namespace['__localai_track__']=track
    tree=ast.fix_missing_locations(Collect(source,candidate_names).visit(ast.parse(source)))
    # Top-level statements share their namespace. A failed setup may cause
    # subsequent errors, so retain only the first exception and stop.
    for statement in tree.body:
        try:
            unit=ast.fix_missing_locations(ast.Module(body=[statement],type_ignores=[]))
            exec(compile(unit,'checks.py','exec'),namespace)
        except Exception as exc:
            if len(failures)<4:
                detail=describe(source,exc)
                call=recent_call(detail.get('line',-100))
                if call:detail['last_call']=call
                failures.append(detail)
            break
        if len(failures)>=4:break
    return {'failures':failures} if failures else {'message':'Instrumented checks completed without failure'}


def main():
    source=Path('checks.py').read_text(encoding='utf8')
    result={}
    try:
        namespace=runpy.run_path('candidate.py',run_name='candidate')
        if '--collect' in sys.argv[1:]:
            result=collect_failures(source,namespace)
            print(MARKER+json.dumps(result,ensure_ascii=True),flush=True)
            return
        namespace['__localai_compare__']=compare
        tree=ast.fix_missing_locations(Instrument(source).visit(ast.parse(source)))
        exec(compile(tree,'checks.py','exec'),namespace)
        result={'message':'Instrumented checks completed without failure'}
    except Exception as exc:
        result=describe(source,exc)
    print(MARKER+json.dumps(result,ensure_ascii=True),flush=True)


if __name__=='__main__':main()
