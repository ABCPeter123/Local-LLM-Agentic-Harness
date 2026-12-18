"""Bounded, verifier-guided Python candidate search.

Mutations use source syntax only. They never inspect test source or reference
answers. A caller must independently verify every candidate.
"""
import ast
import copy
import re
from collections import deque


def paths(node, path=()):
    yield path, node
    for field, value in ast.iter_fields(node):
        if isinstance(value, ast.AST):
            yield from paths(value, path + (field,))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, ast.AST):
                    yield from paths(item, path + (field, index))


def replace(tree, path, value):
    if not path:
        return value
    parent = tree
    for part in path[:-1]:
        parent = parent[part] if isinstance(part, int) else getattr(parent, part)
    key = path[-1]
    if isinstance(key, int):
        parent[key] = value
    else:
        setattr(parent, key, value)
    return tree


def name(value, ctx=None):
    return ast.Name(id=value, ctx=ctx or ast.Load())


def call(function, *args):
    return ast.Call(func=name(function), args=list(args), keywords=[])


def decimal(value):
    module = call('__import__', ast.Constant('decimal'))
    return ast.Call(func=ast.Attribute(value=module, attr='Decimal', ctx=ast.Load()),
                    args=[value], keywords=[])


def scaled_integer_variant(tree, path, node):
    """Format integer ratios with a power-of-ten denominator without floats."""
    if not (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='format'
            and len(node.args)==2 and not node.keywords and isinstance(node.args[0],ast.BinOp)
            and isinstance(node.args[0].op,ast.Div) and isinstance(node.args[1],ast.Constant)
            and isinstance(node.args[1].value,str)):
        return None
    match=re.fullmatch(r'\.(\d{1,2})f',node.args[1].value)
    divisor=node.args[0].right
    if not match or not isinstance(divisor,ast.Constant) or type(divisor.value) is not int:
        return None
    places=int(match.group(1))
    if places>12 or divisor.value!=10**places:
        return None
    used={n.id for _,n in paths(tree) if isinstance(n,ast.Name)}
    used.update(n.name for _,n in paths(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)))
    helper='_localai_format_scaled'
    while helper in used:helper+='_' 
    replacement=call(helper,copy.deepcopy(node.args[0].left),ast.Constant(places))
    result=replace(copy.deepcopy(tree),path,ast.copy_location(replacement,node))
    function=ast.parse(f'''def {helper}(value, places):
    scale = 10 ** places
    if not isinstance(value, int):
        return format(value / scale, f'.{{places}}f')
    whole, fraction = divmod(abs(value), scale)
    sign = '-' if value < 0 else ''
    if not places:
        return sign + str(whole)
    return f'{{sign}}{{whole}}.{{fraction:0{{places}}d}}'
''').body[0]
    index=0
    if result.body and isinstance(result.body[0],ast.Expr) and isinstance(result.body[0].value,ast.Constant) and isinstance(result.body[0].value.value,str):
        index=1
    while index<len(result.body) and isinstance(result.body[index],ast.ImportFrom) and result.body[index].module=='__future__':
        index+=1
    result.body.insert(index,function)
    return result


def scaled_string_variant(tree):
    """Repair multiple integer-ratio string conversions in one candidate."""
    result=copy.deepcopy(tree)
    matches=[]
    for path,node in paths(result):
        if not (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='str'
                and len(node.args)==1 and not node.keywords and isinstance(node.args[0],ast.BinOp)
                and isinstance(node.args[0].op,ast.Div)):
            continue
        divisor=node.args[0].right
        if not isinstance(divisor,ast.Constant) or type(divisor.value) is not int or divisor.value<10:
            continue
        places=len(str(divisor.value))-1
        if places<=12 and divisor.value==10**places:
            matches.append((path,node,places))
    if not matches:return None
    for path,node,places in matches:
        result=replace(result,path,call('format',node.args[0],ast.Constant('.'+str(places)+'f')))
    for path,node in paths(result):
        variant=scaled_integer_variant(result,path,node)
        if variant is not None:
            helper=next(n.name for n in variant.body if isinstance(n,ast.FunctionDef)
                        and n.name.startswith('_localai_format_scaled'))
            class ReplaceFormats(ast.NodeTransformer):
                def visit_Call(self, n):
                    n=self.generic_visit(n)
                    if (isinstance(n.func,ast.Name) and n.func.id=='format' and len(n.args)==2
                            and isinstance(n.args[0],ast.BinOp) and isinstance(n.args[0].op,ast.Div)
                            and isinstance(n.args[1],ast.Constant) and isinstance(n.args[1].value,str)):
                        m=re.fullmatch(r'\.(\d{1,2})f',n.args[1].value)
                        d=n.args[0].right
                        if m and isinstance(d,ast.Constant) and type(d.value) is int and d.value==10**int(m.group(1)):
                            return call(helper,n.args[0].left,ast.Constant(int(m.group(1))))
                    return n
            return ReplaceFormats().visit(variant)
    return None


def recursive_guard_variants(tree):
    """Add a recursion-stack guard to a recognizable visited-set traversal."""
    used = {n.id for _, n in paths(tree) if isinstance(n, ast.Name)}
    active = '_localai_active'
    while active in used:
        active += '_'
    for outer_path, outer in paths(tree):
        if not isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for index, inner in enumerate(outer.body):
            if not isinstance(inner, ast.FunctionDef) or len(inner.body) < 3:
                continue
            guard = inner.body[0]
            if not (isinstance(guard, ast.If) and not guard.orelse and len(guard.body) == 1
                    and isinstance(guard.body[0], ast.Return) and guard.body[0].value is None
                    and isinstance(guard.test, ast.Compare) and len(guard.test.ops) == 1
                    and isinstance(guard.test.ops[0], ast.In)
                    and isinstance(guard.test.left, ast.Name)
                    and isinstance(guard.test.comparators[0], ast.Name)):
                continue
            arg = guard.test.left.id
            visited = guard.test.comparators[0].id
            recursive = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                            and n.func.id == inner.name for _, n in paths(inner))
            add_seen = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                           and isinstance(n.func.value, ast.Name) and n.func.value.id == visited
                           and n.func.attr == 'add' and len(n.args) == 1
                           and isinstance(n.args[0], ast.Name) and n.args[0].id == arg
                           for _, n in paths(inner))
            if not recursive or not add_seen:
                continue
            mappings = sorted({n.func.value.id for _, n in paths(inner)
                               if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                               and n.func.attr == 'get' and isinstance(n.func.value, ast.Name)
                               and n.args and isinstance(n.args[0], ast.Name) and n.args[0].id == arg})
            for mapping in [*mappings, None]:
                result = copy.deepcopy(tree)
                target = result
                for part in outer_path:
                    target = target[part] if isinstance(part, int) else getattr(target, part)
                fn = target.body[index]
                check = ast.If(test=ast.Compare(left=name(arg), ops=[ast.In()], comparators=[name(active)]),
                               body=[ast.Raise(exc=call('ValueError', ast.Constant('cycle detected')), cause=None)],
                               orelse=[])
                prefix = []
                if mapping:
                    prefix.append(ast.If(test=ast.Compare(left=name(arg), ops=[ast.NotIn()],
                                                        comparators=[name(mapping)]),
                                         body=[ast.Raise(exc=call('ValueError', ast.Constant('missing dependency')),
                                                         cause=None)], orelse=[]))
                enter = ast.Expr(value=ast.Call(func=ast.Attribute(value=name(active), attr='add', ctx=ast.Load()),
                                                args=[name(arg)], keywords=[]))
                leave = ast.Expr(value=ast.Call(func=ast.Attribute(value=name(active), attr='discard', ctx=ast.Load()),
                                                args=[name(arg)], keywords=[]))
                fn.body = prefix + [check, fn.body[0], enter,
                                    ast.Try(body=fn.body[1:], handlers=[], orelse=[], finalbody=[leave])]
                target.body.insert(index, ast.Assign(targets=[name(active, ast.Store())], value=call('set')))
                yield 'recursion-stack' + ('-and-missing-key' if mapping else ''), result


def axis_bound_variants(tree):
    """Infer index-loop bounds from the containers indexed inside the loop."""
    parents={id(child):parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    options=[]
    for path,node in paths(tree):
        if not (isinstance(node,(ast.For,ast.comprehension)) and isinstance(node.target,ast.Name)
                and isinstance(node.iter,ast.Call) and isinstance(node.iter.func,ast.Name)
                and node.iter.func.id=='range' and len(node.iter.args)==1 and not node.iter.keywords):
            continue
        var=node.target.id
        later={var}
        if isinstance(node,ast.comprehension):
            owner=parents.get(id(node))
            if not isinstance(owner,(ast.GeneratorExp,ast.ListComp,ast.SetComp,ast.DictComp)):
                continue
            generators=owner.generators
            position=next(i for i,g in enumerate(generators) if g is node)
            earlier={n.id for g in generators[:position] for n in ast.walk(g.target) if isinstance(n,ast.Name)}
            for generator in generators[position+1:]:
                later.update(n.id for n in ast.walk(generator.target) if isinstance(n,ast.Name))
            for nested in ast.walk(owner):
                if isinstance(nested,ast.comprehension) and nested is not node:
                    later.update(n.id for n in ast.walk(nested.target) if isinstance(n,ast.Name) and n.id not in earlier)
            scope=owner
        else:
            scope=node
            for nested in ast.walk(node):
                if isinstance(nested,(ast.For,ast.comprehension)) and nested is not node:
                    later.update(n.id for n in ast.walk(nested.target) if isinstance(n,ast.Name))
        bounds=[]
        for sub in ast.walk(scope):
            if not (isinstance(sub,ast.Subscript) and isinstance(sub.slice,ast.Name) and sub.slice.id==var):
                continue
            value=copy.deepcopy(sub.value)
            if not isinstance(value,(ast.Name,ast.Subscript,ast.Attribute)):
                continue
            # A later index is not bound yet. A representative row can
            # supply the width for rectangular containers.
            class FirstRow(ast.NodeTransformer):
                def visit_Subscript(self,n):
                    n=self.generic_visit(n)
                    if isinstance(n.slice,ast.Name) and n.slice.id in later:
                        n.slice=ast.Constant(0)
                    return n
            value=FirstRow().visit(value)
            if any(isinstance(n,ast.Name) and n.id in later for n in ast.walk(value)):
                continue
            bound=call('len',value)
            if ast.unparse(bound)==ast.unparse(node.iter.args[0]):
                continue
            if all(ast.unparse(bound)!=ast.unparse(old) for old in bounds):
                bounds.append(bound)
        if bounds:
            options.append((path+('iter','args',0),bounds))
    if len(options)>1:
        result=copy.deepcopy(tree)
        for path,bounds in options:
            result=replace(result,path,copy.deepcopy(bounds[0]))
        yield 'index-bounds-together',result
    for path,bounds in options:
        for bound in bounds:
            yield 'index-bound-'+ast.unparse(bound),replace(copy.deepcopy(tree),path,copy.deepcopy(bound))


def mutations(tree):
    yield from axis_bound_variants(tree)
    scaled=scaled_string_variant(tree)
    if scaled is not None:
        yield 'exact-scaled-strings',scaled
    yield from recursive_guard_variants(tree)
    params = sorted({arg.arg for _, fn in paths(tree)
                     if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                     for arg in fn.args.posonlyargs + fn.args.args
                     if arg.arg not in ('self', 'cls')})
    for path, node in paths(tree):
        variants = []
        scaled=scaled_integer_variant(tree,path,node)
        if scaled is not None:
            yield 'exact-scaled-integer',scaled
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'isinstance'
                and len(node.args) == 2 and isinstance(node.args[1], ast.Name)
                and node.args[1].id in ('list','tuple','dict','set','str','int','float')):
            for kind in ('dict','list','tuple','set','str','int','float'):
                if kind != node.args[1].id:
                    changed=copy.deepcopy(node);changed.args[1]=name(kind)
                    variants.append(('check-type-' + kind,changed))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            variants.append(('decimal-division', ast.BinOp(left=decimal(copy.deepcopy(node.left)), op=ast.Div(),
                                                         right=decimal(copy.deepcopy(node.right)))))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'str'
                and len(node.args) == 1 and not node.keywords
                and any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) for _, n in paths(node.args[0]))):
            for places in (2, 1, 3, 0, 4, 6):
                variants.append(('fixed-format-' + str(places),
                                 call('format', copy.deepcopy(node.args[0]), ast.Constant('.' + str(places) + 'f'))))
        if isinstance(node, (ast.For, ast.comprehension)) and isinstance(node.iter, ast.Name):
            transposed = copy.deepcopy(node)
            transposed.iter = call('zip', ast.Starred(value=copy.deepcopy(node.iter), ctx=ast.Load()))
            variants.append(('iterate-columns', transposed))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'range' and len(node.args) == 1:
            for param in params:
                variants.append(('range-length-' + param, call('range', call('len', name(param)))))
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Subscript):
            swapped = copy.deepcopy(node)
            swapped.slice, swapped.value.slice = swapped.value.slice, swapped.slice
            variants.append(('swap-indices', swapped))
        for label, value in variants:
            yield label, replace(copy.deepcopy(tree), path, ast.copy_location(value, node))


def candidates(source, *, limit=32, depth=2, max_expansions=160):
    """Yield distinct compilable source variants in deterministic breadth-first order."""
    if not 1 <= limit <= 100 or not 1 <= depth <= 2:
        raise ValueError('Use 1-100 candidates and depth 1-2')
    root = ast.parse(source)
    canonical = ast.unparse(root)
    seen = {canonical}
    queue = deque([(root, (), 0)])
    count = expansions = 0
    while queue and count < limit and expansions < max_expansions:
        tree, history, level = queue.popleft()
        expansions += 1
        for label, variant in mutations(tree):
            try:
                ast.fix_missing_locations(variant)
                text = ast.unparse(variant) + '\n'
                compile(text, 'candidate.py', 'exec')
            except (ValueError, TypeError, SyntaxError, RecursionError):
                continue
            key = text.strip()
            if key in seen:
                continue
            seen.add(key)
            chain = history + (label,)
            yield chain, text
            count += 1
            if count >= limit:
                return
            if level + 1 < depth and len(queue) < max_expansions:
                queue.append((variant, chain, level + 1))
