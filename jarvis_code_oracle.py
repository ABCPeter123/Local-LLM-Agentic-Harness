"""Check a small subset of generated merge functions without executing source.

Unsupported syntax fails the benchmark gate. The interpreter only operates on
bounded values and never imports, evaluates or compiles model-generated code.
"""
import ast
import operator


class Returned(Exception):
    def __init__(self, value):
        self.value = value


class LoopControl(Exception):
    def __init__(self, kind):
        self.kind = kind


COMPARISONS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
}


class Interpreter:
    def __init__(self, left, right):
        self.values = {'left': list(left), 'right': list(right)}
        self.remaining = 5000

    def tick(self):
        self.remaining -= 1
        if self.remaining < 0:
            raise ValueError('Operation limit reached')

    def bounded(self, value, depth=0, count=None):
        count = [0] if count is None else count
        count[0] += 1
        if depth > 4 or count[0] > 1024:
            raise ValueError('Value is too deeply nested')
        if value is None or type(value) is bool:
            return value
        if type(value) is int and abs(value) <= 1_000_000:
            return value
        if type(value) in (list, tuple, range) and len(value) <= 256:
            for item in value:
                self.bounded(item, depth + 1, count)
            return value
        raise ValueError('Unsupported or oversized value')

    def name(self, name):
        if not name or name.startswith('_') or len(name) > 60:
            raise ValueError('Unsupported name')
        return name

    def assign(self, target, value):
        self.bounded(value)
        if isinstance(target, ast.Name):
            name=self.name(target.id)
            if name in ('len','sorted','range','min','max'):
                raise ValueError('Cannot shadow a supported function')
            self.values[name] = value
        elif isinstance(target, (ast.Tuple, ast.List)) and len(target.elts) == len(value):
            for item, part in zip(target.elts, value):
                self.assign(item, part)
        else:
            raise ValueError('Unsupported assignment')

    def expression(self, node):
        self.tick()
        if isinstance(node, ast.Constant):
            return self.bounded(node.value)
        if isinstance(node, ast.Name):
            return self.values[self.name(node.id)]
        if isinstance(node, (ast.List, ast.Tuple)):
            values = [self.expression(item) for item in node.elts]
            return self.bounded(values if isinstance(node, ast.List) else tuple(values))
        if isinstance(node, ast.BinOp):
            left, right = self.expression(node.left), self.expression(node.right)
            if isinstance(node.op, ast.Add):
                return self.bounded(left + right)
            if isinstance(node.op, ast.Sub):
                return self.bounded(left - right)
        if isinstance(node, ast.UnaryOp):
            value = self.expression(node.operand)
            if isinstance(node.op, ast.Not):
                return not value
            if isinstance(node.op, ast.USub):
                return self.bounded(-value)
        if isinstance(node, ast.BoolOp):
            value = self.expression(node.values[0])
            for part in node.values[1:]:
                if isinstance(node.op, ast.And) and not value:
                    return value
                if isinstance(node.op, ast.Or) and value:
                    return value
                value = self.expression(part)
            return value
        if isinstance(node, ast.Compare):
            left = self.expression(node.left)
            for op, operand in zip(node.ops, node.comparators):
                right = self.expression(operand)
                if type(op) not in COMPARISONS:
                    raise ValueError('Unsupported comparison')
                if not COMPARISONS[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Subscript):
            value = self.expression(node.value)
            if isinstance(node.slice, ast.Slice):
                parts = [self.expression(x) if x else None for x in
                         (node.slice.lower, node.slice.upper, node.slice.step)]
                index = slice(*parts)
            else:
                index = self.expression(node.slice)
            return self.bounded(value[index])
        if isinstance(node, ast.Call) and not node.keywords:
            args = [self.expression(arg) for arg in node.args]
            if isinstance(node.func, ast.Name):
                name = self.name(node.func.id)
                functions = {'len': len, 'sorted': sorted, 'range': range, 'min': min, 'max': max}
                if name in functions:
                    return self.bounded(functions[name](*args))
            if isinstance(node.func, ast.Attribute) and node.func.attr in ('append', 'extend'):
                target = self.expression(node.func.value)
                if type(target) is list and len(args) == 1:
                    getattr(target, node.func.attr)(args[0])
                    self.bounded(target)
                    return None
        raise ValueError('Unsupported expression')

    def statements(self, nodes):
        for node in nodes:
            self.tick()
            if isinstance(node, ast.Return):
                raise Returned(self.expression(node.value) if node.value else None)
            if isinstance(node, ast.Assign):
                value = self.expression(node.value)
                for target in node.targets:
                    self.assign(target, value)
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                operation = ast.BinOp(left=node.target, op=node.op, right=node.value)
                self.assign(node.target, self.expression(operation))
            elif isinstance(node, ast.If):
                self.statements(node.body if self.expression(node.test) else node.orelse)
            elif isinstance(node, (ast.For, ast.While)):
                iterator = iter(self.expression(node.iter)) if isinstance(node, ast.For) else None
                while True:
                    self.tick()
                    if iterator is not None:
                        try:
                            self.assign(node.target, next(iterator))
                        except StopIteration:
                            break
                    elif not self.expression(node.test):
                        break
                    try:
                        self.statements(node.body)
                    except LoopControl as control:
                        if control.kind == 'break':
                            break
                if node.orelse:
                    raise ValueError('Loop else is unsupported')
            elif isinstance(node, ast.Break):
                raise LoopControl('break')
            elif isinstance(node, ast.Continue):
                raise LoopControl('continue')
            elif isinstance(node, ast.Expr):
                if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    continue
                self.expression(node.value)
            elif not isinstance(node, ast.Pass):
                raise ValueError('Unsupported statement')


def merge_behavior(fn):
    """Return whether the function merges sorted lists and preserves its inputs."""
    args = fn.args
    if (fn.decorator_list or fn.returns or args.defaults or args.kw_defaults or args.vararg
            or args.kwarg or args.kwonlyargs or args.posonlyargs
            or any(arg.annotation for arg in args.args)
            or len(list(ast.walk(fn))) > 250):
        return False
    cases = (([], []), ([1], []), ([], [-3, 2]), ([1, 3, 5], [2, 4, 6]),
             ([-4, 0, 0, 9], [-4, 1, 9]), ([1, 2, 2], [2, 2, 3]))
    try:
        for left, right in cases:
            machine = Interpreter(left, right)
            try:
                machine.statements(fn.body)
                return False
            except Returned as result:
                if (result.value != sorted(left + right)
                        or machine.values['left'] != left or machine.values['right'] != right):
                    return False
        return True
    except (ValueError, TypeError, IndexError, KeyError, OverflowError, RecursionError, LoopControl):
        return False
