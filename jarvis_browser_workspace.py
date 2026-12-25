"""Run bounded browser checks against a workspace HTML page and its local assets."""
import base64
from html.parser import HTMLParser
import json
import mimetypes
import os
from pathlib import Path
import re
import time
from urllib.parse import quote, unquote, urljoin, urlsplit

from agent import SKIP, SECRET, reserved_path
from jarvis_app_check import check_plan, run_checks

ASSET_TYPES={'.js','.mjs','.css','.svg','.png','.jpg','.jpeg','.gif','.webp','.ico','.woff2'}


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs=[]

    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if tag in ('script','img','source') and attrs.get('src'):self.refs.append(attrs['src'])
        if tag=='link' and attrs.get('href') and any(
                rel in (attrs.get('rel') or '').lower().split() for rel in ('stylesheet','icon','modulepreload')):
            self.refs.append(attrs['href'])


def safe_file(root, path):
    root=Path(root).resolve();requested=Path(path)
    if not requested.is_absolute():requested=root/requested
    # Canonicalize both sides before containment checks. On Windows, callers
    # can mix an 8.3 path (for example RUNNER~1) with its long path spelling.
    path=requested.resolve(strict=False)
    if not path.is_relative_to(root):raise ValueError('Asset is outside the workspace')
    path=path.resolve(strict=True)
    if not path.is_relative_to(root):raise ValueError('Asset is outside the workspace')
    rel=path.relative_to(root)
    if any(p=='..' or p.lower() in SKIP or SECRET.search(p) or reserved_path(p) for p in rel.parts):
        raise ValueError('Asset path is not allowed')
    # Inspect the original spelling too, since resolve() follows links and
    # would hide a symlink or junction that points back inside the workspace.
    current=requested
    while True:
        try:
            info=current.lstat()
            if current.is_symlink() or getattr(info,'st_file_attributes',0)&0x400:
                raise ValueError('Linked assets are not supported')
        except FileNotFoundError:
            pass
        if current.resolve(strict=False)==root:break
        if current.parent==current:break
        current=current.parent
    if not path.is_file():raise ValueError('Invalid asset path')
    return path


def references(text, suffix):
    if suffix in ('.html','.htm'):
        parser=References();parser.feed(text);return parser.refs
    if suffix=='.css':
        return [m[1] or m[2] for m in re.finditer(
            r'''(?:url\(\s*['"]?([^'")\s]+)['"]?\s*\)|@import\s+['"]([^'"]+)['"])''',text,re.I)]
    if suffix in ('.js','.mjs'):
        return [m[1] for m in re.finditer(
            r'''(?:\bfrom\s*|\bimport\s*(?:\(\s*)?)['"]([^'"]+)['"]''',text)
            if m[1].startswith(('.','/'))]
    return []


def page_bundle(root, page):
    root=Path(root).resolve();page=safe_file(root,page)
    if page.suffix.lower() not in ('.html','.htm') or page.stat().st_size>8*1024*1024:
        raise ValueError('Invalid or oversized HTML page')
    page_url=quote('/'+page.relative_to(root).as_posix(),safe='/')
    html=page.read_text(encoding='utf8')
    assets={};files={page};pending=[(page_url,html,page.suffix.lower())];total=0
    while pending:
        parent,text,suffix=pending.pop()
        for ref in references(text,suffix):
            target=urlsplit(urljoin('http://jarvis-app.invalid'+parent,ref))
            if target.scheme!='http' or target.netloc!='jarvis-app.invalid':continue
            key=quote(target.path,safe='/%')
            if key in assets or key==page_url:continue
            try:path=safe_file(root,root/unquote(key).lstrip('/'))
            except (ValueError,OSError):continue  # The browser reports the missing resource.
            ext=path.suffix.lower()
            if ext not in ASSET_TYPES:continue
            size=path.stat().st_size
            if len(assets)>=64 or size>2*1024*1024 or total+size>8*1024*1024:
                raise ValueError('Browser asset limit exceeded')
            body=path.read_bytes();total+=len(body);files.add(path)
            mime={'.js':'text/javascript','.mjs':'text/javascript','.css':'text/css'}.get(
                ext,mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
            assets[key]={'type':mime,'body':base64.b64encode(body).decode('ascii')}
            if ext in ('.js','.mjs','.css'):
                pending.append((key,body.decode('utf8'),ext))
    return html,page_url,assets,files


def manifest_path(page):
    return Path(page).with_suffix('.browser.json')


def requested_page(task,history):
    """Resolve an explicit HTML open request or an unambiguous previous page."""
    direct=re.fullmatch(r'\s*(?:yes[,\s]+)?(?:please\s+)?(?:open|run|play|launch)\s+'
                        r'[`"]?([\w.-]+(?:[/\\][\w.-]+)*\.html?)[`"]?[.!\s]*',task,re.I)
    if direct:return direct[1].replace('\\','/')
    if not re.fullmatch(r'\s*(?:yes[,\s]+)?(?:please\s+)?(?:run|open|play|launch)(?:\s+it)?[.!\s]*',task,re.I):
        return None
    if not history:return None
    answer=str(history[-1].get('answer',''))
    paths=set(re.findall(r'(?<![\w./\\])([\w.-]+(?:[/\\][\w.-]+)*\.html?)(?![\w.])',answer,re.I))
    return next(iter(paths)).replace('\\','/') if len(paths)==1 else None


def interactive_task(task):
    if re.search(r'\b(?:tkinter|qt|wxpython|native desktop|terminal|command.line)\b',task,re.I):
        return False
    return bool(re.search(r'\b(?:browser app|web app|interactive (?:page|site|app)|'
                          r'(?:game|app|application)\b.{0,50}\b(?:ui|interface)|'
                          r'(?:ui|interface)\b.{0,50}\b(?:game|app))\b',task,re.I|re.S))


def repair_page_request(task,history):
    if not history or re.search(r'\.html?\b',task,re.I):return None
    if not re.search(r"\b(?:doesn['’]?t work|does not work|not working|broken|blank|"
                     r"no (?:cells|buttons|content|output|board)|crash(?:es|ed)?)\b",task,re.I):return None
    for turn in reversed(history[-6:]):
        paths=set(re.findall(r'(?<![\w./\\])([\w.-]+(?:[/\\][\w.-]+)*\.html?)(?![\w.])',
                             str(turn.get('answer','')),re.I))
        if paths:return next(iter(paths)).replace('\\','/') if len(paths)==1 else None
    return None

def check_page(root, page, timeout=15):
    try:
        page=safe_file(root,page)
        html,url,assets,files=page_bundle(root,page)
        manifest=manifest_path(page)
        if manifest.exists():
            manifest=safe_file(root,manifest)
            if manifest.stat().st_size>64000:raise ValueError('Browser checks are too large')
            cases=check_plan(json.loads(manifest.read_text(encoding='utf8')))
            files.add(manifest);behavioral=True
        else:
            cases=[['Page loads',[]]];behavioral=False
        report=run_checks(html,cases,document_path=url,assets=assets,timeout=timeout)
        return report,behavioral,files
    except (OSError,ValueError,UnicodeError,RecursionError) as exc:
        return {'error':str(exc)},False,set()


def pages_for_changes(root, changed, deadline):
    root=Path(root).resolve()
    wanted={(root/name).resolve() for name in changed
            if Path(name).suffix.lower() in ('.html','.htm','.js','.mjs','.css') or name.endswith('.browser.json')}
    pages={p for p in wanted if p.suffix.lower() in ('.html','.htm') and p.is_file() and p.is_relative_to(root)}
    other=wanted-pages
    if not other:return sorted(pages)
    # Bound discovery and skip dependency, cache and private directories.
    seen=0;html_count=0
    for folder,dirs,names in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if d.lower() not in SKIP and not d.startswith('.') and
                 d.lower() not in ('node_modules','venv','models','jarvis-state','__pycache__')]
        seen+=len(names)+len(dirs)
        if seen>20000 or html_count>250 or time.monotonic()>=deadline:break
        for name in names:
            if not name.lower().endswith(('.html','.htm')):continue
            html_count+=1
            page=Path(folder)/name
            try:
                _,_,_,files=page_bundle(root,page)
                if files & other or manifest_path(page) in other:pages.add(page.resolve())
            except (OSError,ValueError,UnicodeError):continue
    return sorted(pages)
