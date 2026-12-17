"""Human-reviewed source inspection and revision-pinned patch previews. Never writes source."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path

MAX_FILE = 1_000_000
MAX_WINDOW = 6000


def load_source(root, relative):
    root = Path(root).resolve(strict=True)
    rel = Path(relative)
    if rel.is_absolute() or rel.drive or not rel.parts or any(
        p in ('.', '..') or p.startswith('.') or ':' in p for p in rel.parts
    ):
        raise ValueError('Use a normal relative source path')
    path = root
    for part in rel.parts:
        path /= part
        if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
            raise ValueError('Linked paths are not supported')
    if not path.is_file() or path.suffix.lower() not in ('.py', '.html', '.css', '.js', '.ts', '.json'):
        raise ValueError('Select a supported text source file')
    if path.stat().st_size > MAX_FILE:
        raise ValueError('Source exceeds size limit')
    raw = path.read_bytes()
    text = raw.decode('utf-8')
    if '\x00' in text:
        raise ValueError('Binary source')
    return raw, text


def inspect_source(root, relative, start=1, column=1, limit=MAX_WINDOW):
    """Exact text, bounded by characters, including continuations of long lines."""
    raw, text = load_source(root, relative)
    lines = text.splitlines(keepends=True)
    if not 1 <= limit <= MAX_WINDOW or not 1 <= start <= len(lines) + 1 or column < 1:
        raise ValueError('Invalid source window')
    if start == len(lines) + 1 and column != 1:
        raise ValueError('Invalid EOF column')
    if start <= len(lines) and column > len(lines[start - 1]):
        raise ValueError('Column beyond line')
    segments = []
    line, offset, remaining = start, column - 1, limit
    while line <= len(lines) and remaining:
        chunk = lines[line - 1][offset:offset + remaining]
        segments.append({'line': line, 'column': offset + 1, 'text': chunk})
        remaining -= len(chunk)
        offset += len(chunk)
        if offset == len(lines[line - 1]):
            line, offset = line + 1, 0
    return {'path': relative, 'revision': hashlib.sha256(raw).hexdigest(),
            'line_count': len(lines), 'segments': segments,
            'next': {'start': line, 'column': offset + 1} if line <= len(lines) else None}


def preview_patch(root, relative, revision, edits):
    """Preview non-overlapping 1-based inclusive line replacements on pinned source."""
    raw, text = load_source(root, relative)
    if hashlib.sha256(raw).hexdigest() != revision:
        raise ValueError('Source revision changed; inspect again')
    if not isinstance(edits, list) or not 1 <= len(edits) <= 20:
        raise ValueError('Supply 1-20 line replacements')
    lines = text.splitlines(keepends=True)
    ranges = []
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {'start', 'end', 'replacement'}:
            raise ValueError('Each edit requires start, end, replacement')
        start, end, new = edit['start'], edit['end'], edit['replacement']
        if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
            raise ValueError('Invalid inclusive line range')
        if not isinstance(new, str) or len(new) > 30_000 or '\x00' in new:
            raise ValueError('Invalid replacement text')
        if '\r\n' in text and '\n' in new:
            new = new.replace('\r\n', '\n').replace('\n', '\r\n')
        if new and end < len(lines) and not new.endswith(('\n', '\r')):
            raise ValueError('Interior replacements must end with a newline')
        ranges.append((start, end, new))
    ranges.sort()
    if any(a[1] >= b[0] for a, b in zip(ranges, ranges[1:])):
        raise ValueError('Overlapping edits')
    for start, end, new in reversed(ranges):
        lines[start - 1:end] = [new]
    result = ''.join(lines)
    if len(result.encode('utf-8')) > MAX_FILE:
        raise ValueError('Candidate exceeds size limit')
    if relative.endswith('.py'):
        compile(result, relative, 'exec')
    diff = difflib.unified_diff(text.splitlines(keepends=True), result.splitlines(keepends=True),
                                fromfile='a/' + relative, tofile='b/' + relative)
    patch = ''.join(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n' for line in diff)
    return {'path': relative, 'base_revision': revision,
            'candidate_revision': hashlib.sha256(result.encode('utf-8')).hexdigest(),
            'patch': patch, 'source_modified': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    sub = parser.add_subparsers(dest='action', required=True)
    read = sub.add_parser('inspect')
    read.add_argument('path'); read.add_argument('--start', type=int, default=1)
    read.add_argument('--column', type=int, default=1); read.add_argument('--limit', type=int, default=MAX_WINDOW)
    preview = sub.add_parser('preview')
    preview.add_argument('path'); preview.add_argument('--revision', required=True)
    preview.add_argument('--edits', type=Path, required=True, help='User-reviewed JSON list of line replacements')
    args = parser.parse_args()
    if args.action == 'inspect':
        result = inspect_source(args.root, args.path, args.start, args.column, args.limit)
    else:
        if args.edits.stat().st_size > MAX_FILE:
            parser.error('Edits document exceeds size limit')
        result = preview_patch(args.root, args.path, args.revision, json.loads(args.edits.read_text(encoding='utf-8-sig')))
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
