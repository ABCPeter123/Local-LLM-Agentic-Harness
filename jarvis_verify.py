"""Bounded checks for changed files in a Jarvis workspace."""
import argparse
import ast
from html.parser import HTMLParser
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.parse import unquote, urlsplit


class Assets(HTMLParser):
    def __init__(self):
        super().__init__();self.refs=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='script' and attrs.get('src'):self.refs.append(attrs['src'])
        if tag=='link' and 'stylesheet' in (attrs.get('rel') or '').lower() and attrs.get('href'):
            self.refs.append(attrs['href'])


def check(root,changed):
    root=Path(root).resolve(); errors=[];notes=[];modules=set();tests=set()
    deadline=time.monotonic()+50
    for name in changed:
        if time.monotonic()>=deadline:
            errors.append('Scoped check time budget reached.');break
        p=(root/name).resolve()
        if not p.is_relative_to(root) or not p.is_file():
            errors.append('Missing or invalid file: '+name);continue
        try:
            if p.suffix.lower()=='.py':
                ast.parse(p.read_text(encoding='utf8'),filename=name)
                modules.add(p.stem)
                if p.name.startswith('test_'):tests.add(p)
                notes.append('Python syntax: '+name)
            elif p.suffix.lower() in ('.html','.htm'):
                html=Assets();html.feed(p.read_text(encoding='utf8'));html.close()
                for ref in html.refs:
                    url=urlsplit(ref)
                    if url.scheme or url.netloc or not url.path:continue
                    asset=((root if url.path.startswith('/') else p.parent)/unquote(url.path).lstrip('/')).resolve()
                    if not asset.is_relative_to(root) or not asset.is_file():
                        errors.append(name+': missing local asset '+ref)
                notes.append('HTML parsed: '+name)
            elif p.suffix.lower()=='.js':
                node=shutil.which('node')
                if node:
                    r=subprocess.run([node,'--check',str(p)],capture_output=True,text=True,
                                     timeout=max(.1,min(8,deadline-time.monotonic())))
                    if r.returncode:errors.append(name+': '+r.stderr[-1200:])
                    else:notes.append('JavaScript syntax: '+name)
                else:notes.append('JavaScript syntax skipped, Node.js unavailable: '+name)
            else:notes.append('No static checker for '+name)
        except (OSError,UnicodeError,SyntaxError,subprocess.TimeoutExpired) as exc:
            errors.append(name+': '+str(exc))
    # Select only tests that import a changed Python module. Never discover the whole suite.
    if modules:
        candidates=[]
        for folder in (root,root/'tests'):
            if folder.is_dir():candidates.extend(sorted(folder.glob('test*.py'))[:300])
        for p in candidates:
            if p in tests:continue
            try:
                if p.stat().st_size>150000:continue
                tree=ast.parse(p.read_text(encoding='utf8'))
                imports=set()
                for node in ast.walk(tree):
                    if isinstance(node,ast.Import):imports.update(a.name.split('.')[0] for a in node.names)
                    elif isinstance(node,ast.ImportFrom) and node.module:imports.add(node.module.split('.')[0])
                if imports & modules:tests.add(p)
            except (OSError,UnicodeError,SyntaxError):continue
    if len(tests)>3:
        notes.append('More matching tests exist. Running the first three; run the full suite explicitly for complete coverage.')
    for p in sorted(tests)[:3]:
        if time.monotonic()>=deadline:
            errors.append('Scoped check time budget reached.');break
        env={**os.environ,'PYTHONPATH':str(root)+os.pathsep+os.environ.get('PYTHONPATH','')}
        try:
            r=subprocess.run([sys.executable,'-m','unittest',p.stem],cwd=p.parent,env=env,
                             capture_output=True,text=True,timeout=max(.1,min(15,deadline-time.monotonic())))
            if r.returncode:errors.append(str(p.relative_to(root))+': '+(r.stdout+r.stderr)[-1600:])
            else:notes.append('Unit tests passed: '+str(p.relative_to(root)))
        except subprocess.TimeoutExpired:
            errors.append('Focused test timed out after 15s: '+str(p.relative_to(root)))
        except OSError as exc:errors.append(str(exc))
    if not notes and not errors:notes.append('No applicable static checks.')
    return errors,notes


def main():
    p=argparse.ArgumentParser();p.add_argument('--workspace',required=True,type=Path)
    p.add_argument('--changed',nargs='+',required=True);a=p.parse_args()
    errors,notes=check(a.workspace,a.changed)
    for line in notes:print(line)
    for line in errors:print('FAIL:',line)
    skipped=any(line.startswith(('No static checker','JavaScript syntax skipped','No applicable')) for line in notes)
    return 1 if errors else 3 if skipped else 0


if __name__=='__main__':raise SystemExit(main())
