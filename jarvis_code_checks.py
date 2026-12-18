"""Check newly introduced imports against local Python module exports."""
import ast
from pathlib import Path


def imports(tree):
    return {(n.level,n.module or '',a.name) for n in ast.walk(tree)
            if isinstance(n,ast.ImportFrom) for a in n.names if a.name!='*'}


def exports(tree):
    names=set()
    def visit(n):
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            names.add(n.name);return
        if isinstance(n,(ast.Import,ast.ImportFrom)):
            names.update(a.asname or a.name.split('.')[0] for a in n.names);return
        if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store):names.add(n.id)
        if isinstance(n,(ast.Lambda,ast.ListComp,ast.SetComp,ast.DictComp,ast.GeneratorExp)):return
        for child in ast.iter_child_nodes(n):visit(child)
    visit(tree)
    return names


def api_outline(source):
    tree=ast.parse(source);lines=[]
    for n in tree.body:
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and not n.name.startswith('_'):
            lines.append(f'{n.lineno}: {n.name}({ast.unparse(n.args)[:150]})')
        elif isinstance(n,ast.ClassDef) and not n.name.startswith('_'):
            methods=[m.name for m in n.body if isinstance(m,(ast.FunctionDef,ast.AsyncFunctionDef))
                     and not m.name.startswith('_')]
            lines.append(f'{n.lineno}: class {n.name} [{", ".join(methods[:14])}]')
    return '\n'.join(lines[:40]) or 'No public functions or classes found.'


def check_source(root,path,source,previous=''):
    root=Path(root).resolve();path=Path(path)
    try:new=ast.parse(source,filename=str(path))
    except SyntaxError as e:return 'Python syntax error at line '+str(e.lineno)+': '+e.msg
    try:old=imports(ast.parse(previous))
    except SyntaxError:old=set()
    for level,module,name in sorted(imports(new)-old):
        base=(root/path).parent if level else root
        for _ in range(max(0,level-1)):base=base.parent
        target=base.joinpath(*module.split('.')) if module else base
        candidates=(target.with_suffix('.py'),target/'__init__.py') if module else (target/'__init__.py',)
        file=next((p for p in candidates if p.is_file() and p.resolve().is_relative_to(root)),None)
        if not file:continue
        try:
            tree=new if file.resolve()==(root/path).resolve() else ast.parse(file.read_text(encoding='utf8'))
            known=exports(tree)
        except (OSError,UnicodeError,SyntaxError):continue
        if '__getattr__' in known or '*' in known or name in known:continue
        # An imported package member may be a submodule.
        if (target/(name+'.py')).is_file() or (target/name/'__init__.py').is_file():continue
        return (f'Local import {module or "."}.{name} does not exist in {file.relative_to(root)}. '
                f'Available names include {", ".join(sorted(n for n in known if not n.startswith("_"))[:16])}.')
    return ''
