"""Keep a bounded set of current workspace source windows for coding tasks."""
from collections import OrderedDict
from pathlib import Path
import os


class SourceContext:
    def __init__(self, workspace):
        self.ws = workspace
        self.windows = OrderedDict()

    def _path(self, value):
        """Resolve only editable workspace paths, using the normal path checks."""
        try:
            raw = Path(value)
            if raw.is_absolute() and getattr(self.ws, 'system_read', False):
                value = raw.relative_to(self.ws.root).as_posix()
            return self.ws.path(value)
        except (OSError, ValueError, TypeError):
            return None

    def _key(self, args):
        path = self._path(args.get('path'))
        if path is None:
            return None
        try:
            return (os.path.normcase(str(path)), max(1, int(args.get('start', 1))),
                    int(args['column']) if 'column' in args else None)
        except (TypeError, ValueError, KeyError):
            return None

    def remember(self, args, result):
        key = self._key(args)
        if key is None or not isinstance(result, str) or len(result) > 2800:
            return
        path = self._path(args['path'])
        revision = self.ws.read_hash.get(str(path))
        if not revision or ('revision ' + revision[:12] not in result and
                            '"revision": "' + revision[:12] + '"' not in result):
            return
        self.windows[key] = (path, revision, result)
        self.windows.move_to_end(key)
        while len(self.windows) > 12 or sum(len(x[2]) for x in self.windows.values()) > 24000:
            self.windows.popitem(last=False)

    def lookup(self, args):
        """Return current, stale or missing evidence. Recheck bytes before reuse."""
        key = self._key(args)
        if key is None:
            return 'unavailable', ''
        if key not in self.windows:
            return 'missing', ''
        path, revision, result = self.windows[key]
        from agent import digest
        try:
            # Revalidate path restrictions as well as content before exposing a window.
            checked = self.ws.path(path.relative_to(self.ws.root).as_posix())
            raw, _ = self.ws.read(checked)
            if digest(raw) != revision:
                raise ValueError('Source changed')
        except (OSError, ValueError, UnicodeError):
            self.windows.pop(key, None)
            return 'stale', ''
        self.ws.read_hash[str(checked)] = revision
        self.windows.move_to_end(key)
        return 'current', result

    def pins(self, messages, budget=3000):
        """Retain recent source that was removed from the conversation on compaction."""
        visible = [m.get('content', '') for m in messages if m.get('role') == 'tool']
        result = []
        for key in reversed(list(self.windows)):
            path, _, content = self.windows[key]
            if any(content in text for text in visible if isinstance(text, str)):
                continue
            args = {'path':path.relative_to(self.ws.root).as_posix(), 'start':key[1]}
            if key[2] is not None:
                args['column'] = key[2]
            status, current = self.lookup(args)
            if status != 'current':
                continue
            entry = 'FILE ' + args['path'] + '\n' + current
            if len(entry) + sum(map(len, result)) <= budget:
                result.append(entry)
            if len(result) >= 2:
                break
        return '\n\n'.join(result)
