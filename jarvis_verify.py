"""Bounded checks for changed files in a Jarvis workspace."""
import argparse
import ast
from html.parser import HTMLParser
import os
from pathlib import Path
import re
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


def imported_modules(path):
    """Find direct Python imports for selecting focused tests."""
    if path.stat().st_size > 150000:
        return set()
    tree=ast.parse(path.read_text(encoding='utf8'))
    imports=set()
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):imports.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node,ast.ImportFrom) and node.module:imports.add(node.module.split('.')[0])
    return imports


def check(root,changed):
    root=Path(root).resolve(); errors=[];notes=[];modules=set();tests=set();sources={};covered=set()
    browser_covered=set()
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
                sources[p]=p.stem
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
            elif p.name.endswith('.browser.json'):
                import json
                from jarvis_app_check import check_plan
                check_plan(json.loads(p.read_text(encoding='utf8')))
                notes.append('Browser plan parsed: '+name)
            elif p.suffix.lower()=='.css':
                notes.append('CSS source: '+name)
            elif p.suffix.lower() in ('.js','.mjs','.cjs'):
                node=shutil.which('node')
                if node:
                    r=subprocess.run([node,'--check',str(p)],capture_output=True,text=True,
                                     timeout=max(.1,min(8,deadline-time.monotonic())))
                    if r.returncode:errors.append(name+': '+r.stderr[-1200:])
                    else:notes.append('JavaScript syntax: '+name)
                else:notes.append('JavaScript syntax skipped, Node.js unavailable: '+name)
            else:notes.append('No static checker for '+name)
        except (OSError,UnicodeError,SyntaxError,ValueError,subprocess.TimeoutExpired) as exc:
            errors.append(name+': '+str(exc))
    from jarvis_browser_workspace import check_page,pages_for_changes
    pages=pages_for_changes(root,changed,deadline)
    if len(pages)>3:notes.append('Browser checks unavailable for pages beyond the first three.')
    for page in pages[:3]:
        name=page.relative_to(root).as_posix()
        if time.monotonic()>=deadline:
            errors.append('Scoped check time budget reached.');break
        report,behavioral,files=check_page(root,page,timeout=max(.1,min(15,deadline-time.monotonic())))
        if report.get('error'):
            message=report['error']
            if any(s in message for s in ('Node.js is required','could not start','failed to start','time limit')):
                notes.append('Browser checks unavailable: '+name+' — '+message)
            else:errors.append(name+': '+message)
            continue
        failed=[c.get('name','case')+': '+c.get('error','failed') for c in report.get('cases',[]) if not c.get('passed')]
        if failed or not report.get('cases'):
            errors.append(name+': browser failed: '+'; '.join(failed)[:1800]);continue
        if behavioral:
            browser_covered.update(files)
            notes.append('Browser behavior passed: '+name)
        else:notes.append('Browser load passed: '+name)
    # Select only tests that import a changed Python module. Never discover the whole suite.
    if modules:
        candidates=[]
        for folder in (root,root/'tests'):
            if folder.is_dir():candidates.extend(sorted(folder.glob('test*.py'))[:300])
        for p in candidates:
            if p in tests:continue
            try:
                if imported_modules(p) & modules:tests.add(p)
            except (OSError,UnicodeError,SyntaxError):continue
    if len(tests)>3:
        notes.append('More matching tests exist. Running the first three; run the full suite explicitly for complete coverage.')
    runner=Path(__file__).with_name('jarvis_test_runner.py')
    for p in sorted(tests)[:3]:
        if time.monotonic()>=deadline:
            errors.append('Scoped check time budget reached.');break
        env={**os.environ,'PYTHONPATH':str(root)+os.pathsep+os.environ.get('PYTHONPATH','')}
        try:
            r=subprocess.run([sys.executable,'-B',str(runner),'--root',str(root),p.stem],
                             cwd=p.parent,env=env,capture_output=True,text=True,
                             timeout=max(.1,min(15,deadline-time.monotonic())))
            output=r.stdout+'\n'+r.stderr
            counts=re.findall(r'(?m)^Ran (\d+) tests? in ',output)
            skipped=re.search(r'\bskipped=(\d+)',output)
            if r.returncode==5 and counts and int(counts[-1])==0:
                notes.append('No unit tests executed: '+str(p.relative_to(root)))
            elif r.returncode:errors.append(str(p.relative_to(root))+': '+output[-1600:])
            else:
                if not counts or int(counts[-1])<=int(skipped[1] if skipped else 0):
                    notes.append('No unit tests executed: '+str(p.relative_to(root)))
                    continue
                notes.append('Unit tests passed: '+str(p.relative_to(root)))
                covered.add(p.stem)
                try:covered.update(imported_modules(p))
                except (OSError,UnicodeError,SyntaxError):pass
        except subprocess.TimeoutExpired:
            errors.append('Focused test timed out after 15s: '+str(p.relative_to(root)))
        except OSError as exc:errors.append(str(exc))
    untested=[str(p.relative_to(root)) for p,module in sources.items() if module not in covered]
    untested.extend(name for name in changed if
                    ((root/name).suffix.lower() in ('.html','.htm','.js','.mjs','.css') or
                     name.endswith('.browser.json')) and (root/name).resolve() not in browser_covered)
    if untested and not errors:
        notes.append('Behavioral checks unavailable for: '+', '.join(untested))
    if not notes and not errors:notes.append('No applicable static checks.')
    return errors,notes


def main():
    p=argparse.ArgumentParser();p.add_argument('--workspace',required=True,type=Path)
    p.add_argument('--changed',nargs='+',required=True);a=p.parse_args()
    errors,notes=check(a.workspace,a.changed)
    for line in notes:print(line)
    for line in errors:print('FAIL:',line)
    skipped=any(line.startswith(('No static checker','JavaScript syntax skipped','No applicable',
                                 'Behavioral checks unavailable','No unit tests executed',
                                 'Browser checks unavailable')) for line in notes)
    return 1 if errors else 3 if skipped else 0


if __name__=='__main__':raise SystemExit(main())
