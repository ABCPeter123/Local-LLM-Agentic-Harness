"""Bounded static local-import graph. No imports or execution of project code."""
import ast
import posixpath
import re
from collections import defaultdict
from pathlib import PurePosixPath

JS_EXT = ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.mts', '.cts', '.json')


def import_refs(path, source):
    """Return normalized reference candidates, not resolved filesystem paths."""
    p = PurePosixPath(path)
    refs = []
    if p.suffix == '.py':
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            return []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                refs.extend(('py', a.name, 0) for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ''
                if module:
                    refs.append(('py', module, node.level))
                refs.extend(('py', '.'.join(filter(None, (module, a.name))), node.level)
                            for a in node.names if a.name != '*')
    elif p.suffix in JS_EXT and p.suffix != '.json':
        # Conservative static relative imports; aliases and dynamic expressions are omitted.
        pattern = r'''(?m)^\s*(?:import\s+(?:[^;\n]*?\s+from\s+)?|export\s+[^;\n]*?\s+from\s+)["'](\.{1,2}/[^"'\n]+)["']'''
        refs.extend(('js', value, 0) for value in re.findall(pattern, source))
        refs.extend(('js', value, 0) for value in re.findall(r'''(?m)^\s*(?:const|let|var)\s+[^;\n]*?=\s*require\s*\(\s*["'](\.{1,2}/[^"'\n]+)["']\s*\)''', source))
    return list(dict.fromkeys(refs))[:160]


def resolve(path, ref, nodes):
    kind, name, level = ref
    if kind == 'py':
        suffix = name.replace('.', '/')
        if level:
            parent = PurePosixPath(path).parent
            parts = parent.parts
            if level-1 > len(parts):
                return None
            base = '/'.join(parts[:len(parts)-(level-1)])
            stems = [posixpath.join(base, suffix)]
        else:
            stems = [suffix, 'src/'+suffix]
        choices = {candidate for s in stems for candidate in (s+'.py', s+'/__init__.py') if candidate in nodes}
    else:
        stem = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
        if stem == '..' or stem.startswith('../') or stem.startswith('/'):
            return None
        if stem in nodes:
            return stem if stem != path else None
        choices = {candidate for ext in JS_EXT for candidate in (stem+ext, stem+'/index'+ext) if candidate in nodes}
        if not choices and stem.endswith('.js'):
            choices = {stem[:-3]+ext for ext in ('.ts','.tsx') if stem[:-3]+ext in nodes}
    # Never guess between multiple local modules with the same import spelling.
    return next(iter(choices)) if len(choices)==1 and path not in choices else None


class DependencyGraph:
    def __init__(self, imports):
        self.outgoing = {path:set() for path in imports}
        self.incoming = {path:set() for path in imports}
        nodes = set(imports)
        for path, refs in imports.items():
            for ref in refs:
                target = resolve(path, ref, nodes)
                if target:
                    self.outgoing[path].add(target)
                    self.incoming[target].add(path)

    @property
    def edge_count(self):
        return sum(map(len,self.outgoing.values()))

    def hints(self, path, limit=3):
        depends = sorted(self.outgoing.get(path,()))[:limit]
        callers = sorted(self.incoming.get(path,()))[:limit]
        parts = []
        if depends: parts.append('imports '+', '.join(depends))
        if callers: parts.append('used by '+', '.join(callers))
        return '; '.join(parts)

    def expand(self, scores):
        """One-hop recall from the two best lexical seeds; never boost above seed score."""
        result = dict(scores)
        seeds = sorted(((s,p) for p,s in scores.items() if s>0),key=lambda x:(-x[0],x[1]))[:2]
        for score,path in seeds:
            for peers, factor in ((self.outgoing.get(path,()),.46),(self.incoming.get(path,()),.44)):
                # Prefer already relevant neighbors; avoid fan-out through ubiquitous utilities.
                for peer in sorted(peers,key=lambda p:(-scores.get(p,0),p))[:3]:
                    result[peer] = max(result.get(peer,0), score*factor)
        return result
