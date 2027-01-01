"""Opt-in system file discovery and bounded, read-only document previews."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import zipfile
from xml.etree import ElementTree

from agent import SECRET, SKIP, read_page

DOCUMENTS = {'.pdf', '.docx', '.pptx', '.xlsx', '.zip'}
IMAGES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tiff'}
MAX_DOCUMENT = 32 * 1024 * 1024


def drives():
    if os.name != 'nt':
        return [str(Path('/'))]
    import ctypes
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return [chr(65 + i) + ':\\' for i in range(26) if mask & (1 << i)]


def read_path(ws, value):
    if not getattr(ws, 'system_read', False):
        return ws.path(value)
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        raise ValueError('A file or directory path is required')
    raw_text = value.strip()
    workspace_alias = re.match(r'^[/\\]workspace(?:[/\\](.*))?$', raw_text, re.I)
    if workspace_alias:
        sub = (workspace_alias.group(1) or '').lstrip('/\\')
        p = (ws.root / sub).resolve() if sub else ws.root.resolve()
    else:
        raw = Path(value).expanduser()
        if raw.drive and not raw.is_absolute():
            raise ValueError('Use an absolute path or a workspace-relative path')
        p = (raw if raw.is_absolute() else ws.root / raw).resolve()
        if not raw.is_absolute() and not p.exists():
            repo_root = Path(__file__).resolve().parent
            if ws.root.resolve() != repo_root.resolve():
                candidate = (repo_root / raw).resolve()
                if candidate.exists() and (candidate == repo_root or repo_root in candidate.parents):
                    p = candidate
    if any(SECRET.search(part) for part in p.parts):
        raise ValueError('Credential files are restricted')
    return p


def identity(ws, value):
    p = read_path(ws, value)
    return str(p.relative_to(ws.root)) if p.is_relative_to(ws.root) else str(p)


def system_list(ws, value, offset=0, limit=100):
    p = read_path(ws, value)
    if p.is_file():
        return identity(ws, str(p))
    if not p.is_dir():
        raise ValueError(f'Directory not found: {p}')
    rows, seen = [], 0
    offset, limit = max(0, int(offset)), max(1, min(100, int(limit)))
    for child in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.casefold())):
        if SECRET.search(child.name):
            continue
        if seen < offset:
            seen += 1
            continue
        if len(rows) >= limit:
            rows.append(f'[More entries: list_files offset={offset + limit}]')
            break
        try:
            rows.append(identity(ws, str(child)) + ('/' if child.is_dir() else ''))
            seen += 1
        except (OSError, ValueError):
            continue
    return '\n'.join(rows) or '(empty)'


def walk(ws, value, limit=20000, seconds=4, include_ignored=False):
    p = read_path(ws, value)
    if p.is_file():
        yield p
        return
    if not p.is_dir():
        raise ValueError(f'Directory not found: {p}')
    deadline, count = time.monotonic() + seconds, 0
    for folder, dirs, files in os.walk(p, followlinks=False):
        if time.monotonic() >= deadline:
            return
        keep = []
        for name in sorted(dirs):
            child = Path(folder) / name
            try:
                if ((include_ignored or name.lower() not in SKIP) and not SECRET.search(name) and not child.is_symlink()
                        and not getattr(child.lstat(), 'st_file_attributes', 0) & 0x400):
                    keep.append(name)
            except OSError:
                pass
        dirs[:] = keep
        for name in sorted(files):
            if count >= limit or time.monotonic() >= deadline:
                return
            count += 1
            if SECRET.search(name):
                continue
            child = Path(folder) / name
            try:
                if not child.is_symlink() and child.is_file():
                    yield child
            except OSError:
                continue


def find(ws, query, path='.', versions=False, limit=40, include_ignored=False):
    from jarvis_file_tools import VERSION_NAME
    q = str(query).strip().casefold()[:160]
    result = []
    for p in walk(ws, path, include_ignored=include_ignored):
        if q not in p.name.casefold() or (versions and not VERSION_NAME.search(p.name)):
            continue
        result.append(identity(ws, str(p)))
        if len(result) >= max(1, min(100, int(limit))):
            break
    return result


def search(ws, query, path='.'):
    q = str(query).casefold()
    if not q:
        raise ValueError('Empty search')
    hits, deadline = [], time.monotonic() + 3
    for p in walk(ws, path, limit=3000, seconds=3):
        if time.monotonic() >= deadline:
            break
        try:
            if p.suffix.lower() in DOCUMENTS | IMAGES:
                continue
            with p.open('rb') as raw:
                prefix = raw.read(4)
            encoding = 'utf-16' if prefix.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
            if encoding != 'utf-16' and b'\x00' in prefix:
                continue
            with p.open(encoding=encoding) as f:
                used, i = 0, 0
                while used < 16_000_000 and time.monotonic() < deadline:
                    line = f.readline(65537)
                    if not line:
                        break
                    i += 1
                    used += len(line)
                    match = q in line.casefold()
                    excerpt = line[:200].rstrip()
                    while len(line) == 65537 and not line.endswith('\n') and used < 16_000_000:
                        line = f.readline(65537)
                        used += len(line)
                        if not match and q in line.casefold():
                            match, excerpt = True, line[:200].rstrip()
                        if not line:
                            break
                    if match:
                        hits.append(f'{identity(ws, str(p))}:{i}: {excerpt}')
                        if len(hits) >= 30:
                            return '\n'.join(hits)
        except (OSError, UnicodeError):
            continue
    return '\n'.join(hits) or 'No matches in bounded search.'


def _office(p):
    with zipfile.ZipFile(p) as archive:
        names = archive.namelist()
        if p.suffix.lower() == '.zip':
            return '\n'.join(names[:200])
        selected = [n for n in names if n == 'word/document.xml' or
                    (n.startswith('ppt/slides/slide') and n.endswith('.xml')) or
                    n == 'xl/sharedStrings.xml' or
                    (n.startswith('xl/worksheets/sheet') and n.endswith('.xml'))]
        parts, total = [], 0
        for name in sorted(selected)[:40]:
            info = archive.getinfo(name)
            total += info.file_size
            if total > 4_000_000:
                break
            root = ElementTree.fromstring(archive.read(name))
            words = [e.text for e in root.iter() if e.text and
                     e.tag.rsplit('}', 1)[-1] in ('t', 'v')]
            parts.append(name + '\n' + ' '.join(words))
        return '\n'.join(parts)


def document_text(p):
    suffix = p.suffix.lower()
    if p.stat().st_size > MAX_DOCUMENT:
        raise ValueError('Document exceeds the 32 MB preview limit')
    if suffix in {'.docx', '.pptx', '.xlsx', '.zip'}:
        return _office(p)
    if suffix == '.pdf':
        for module in ('pypdf', 'PyPDF2'):
            try:
                lib = __import__(module)
            except ImportError:
                continue
            reader = lib.PdfReader(str(p))
            return '\n'.join((page.extract_text() or '')[:8000] for page in reader.pages[:30])
        tool = shutil.which('pdftotext')
        if tool:
            out = subprocess.run([tool, '-f', '1', '-l', '30', '-layout', str(p), '-'],
                                 capture_output=True, timeout=15, check=True)
            return out.stdout.decode('utf8', 'replace')
        raise ValueError('PDF text preview needs pypdf or pdftotext')
    if suffix in IMAGES:
        tool = shutil.which('tesseract')
        if tool:
            out = subprocess.run([tool, str(p), 'stdout'], capture_output=True,
                                 timeout=15, check=True)
            return out.stdout.decode('utf8', 'replace')
        return 'Image file. Install Tesseract for text extraction.'
    raise ValueError('Unsupported document type')


def preview(ws, p, args):
    if not p.is_file():
        raise ValueError('File not found: ' + str(p))
    suffix = p.suffix.lower()
    if suffix in DOCUMENTS | IMAGES:
        text = document_text(p)
        h = hashlib.sha256(text.encode('utf8')).hexdigest()
    else:
        size = p.stat().st_size
        if size > 4_000_000:
            return large_text_preview(p, args)
        raw = p.read_bytes()
        encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
        text = raw.decode(encoding)
        if '\x00' in text:
            raise ValueError('Binary file. Use file_info for metadata.')
        h = hashlib.sha256(raw).hexdigest()
    lines = text.splitlines()
    start = max(1, int(args.get('start', 1)))
    end = min(start + 79, int(args.get('end', start + 79)), len(lines))
    if 'column' in args:
        from context_windows import column_read
        return column_read(text, start, args['column'], h)
    return read_page(lines, start, end, h)


def large_text_preview(p, args):
    """Read bounded line windows from large logs and text files."""
    with p.open('rb') as raw:
        prefix = raw.read(4)
    encoding = 'utf-16' if prefix.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    start = max(1, int(args.get('start', 1)))
    end = min(start + 79, int(args.get('end', start + 79)))
    rows, used, line_number = [], 0, 0
    with p.open(encoding=encoding, errors='replace') as f:
        while line_number < end and used < 64_000_000:
            chunk = f.readline(65537)
            if not chunk:
                break
            line_number += 1
            used += len(chunk)
            long = len(chunk) == 65537 and not chunk.endswith('\n')
            while long:
                tail = f.readline(65537)
                used += len(tail)
                if not tail or tail.endswith('\n') or used >= 64_000_000:
                    break
            if line_number < start:
                continue
            line = chunk.rstrip('\r\n')
            if 'column' in args and line_number == start:
                line = line[max(0, int(args['column']) - 1):]
            row = f'{line_number}: {line[:2200]}' + (' [line truncated]' if long or len(line)>2200 else '')
            if sum(len(r)+1 for r in rows) + len(row) > 2400:
                line_number -= 1
                break
            rows.append(row)
        more = bool(f.read(1)) or line_number >= end
    result = 'Large text file, read-only preview.\n' + '\n'.join(rows)
    if not rows and used >= 64_000_000:
        return result + '\n[Scan limit reached before the requested line.]'
    if more:
        result += f'\n[More lines: read_file start={max(start, line_number + 1)}]'
    return result
