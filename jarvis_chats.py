"""Persistent, workspace-local conversations and bounded model context."""
import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


class ChatStore:
    def __init__(self, state):
        self.path = Path(state) / 'chats.sqlite3'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, created REAL NOT NULL,
                    updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
                    request TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'running', source TEXT NOT NULL,
                    checkpoint TEXT NOT NULL DEFAULT '', created REAL NOT NULL,
                    updated REAL NOT NULL, FOREIGN KEY(chat_id) REFERENCES chats(id));
                CREATE INDEX IF NOT EXISTS turns_chat ON turns(chat_id, id);
                CREATE TABLE IF NOT EXISTS turn_visuals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, turn_id INTEGER NOT NULL,
                    data TEXT NOT NULL, UNIQUE(turn_id, data),
                    FOREIGN KEY(turn_id) REFERENCES turns(id) ON DELETE CASCADE);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
        self.import_legacy(Path(state) / 'operations.jsonl')
        with self.db() as db:
            if not db.execute("SELECT 1 FROM settings WHERE key='active'").fetchone():
                self._new(db)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA journal_mode=WAL')
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _new(db, title='New chat'):
        ident, now = uuid.uuid4().hex, time.time()
        db.execute('INSERT INTO chats VALUES (?,?,?,?)', (ident, title, now, now))
        db.execute("INSERT OR REPLACE INTO settings VALUES ('active',?)", (ident,))
        return ident

    def new(self):
        with self.db() as db:
            return self._new(db)

    def active(self):
        with self.db() as db:
            row = db.execute("SELECT value FROM settings WHERE key='active'").fetchone()
            return row['value'] if row else None

    def select(self, ident):
        with self.db() as db:
            if not db.execute('SELECT 1 FROM chats WHERE id=?', (ident,)).fetchone():
                raise ValueError('Chat not found')
            db.execute("INSERT OR REPLACE INTO settings VALUES ('active',?)", (ident,))
        return ident

    def get(self, ident):
        with self.db() as db:
            row=db.execute('SELECT * FROM chats WHERE id=?',(ident,)).fetchone()
            return dict(row) if row else None

    def list(self, before=None, limit=100, query=''):
        limit = max(1, min(200, int(limit)))
        query = str(query or '').strip()[:100]
        with self.db() as db:
            cursor = None
            if before:
                cursor = db.execute('SELECT updated,id FROM chats WHERE id=?', (before,)).fetchone()
                if not cursor: raise ValueError('Invalid chat cursor')
            clauses, args = [], []
            if cursor:
                clauses.append('(c.updated,c.id)<(?,?)')
                args.extend((cursor['updated'],cursor['id']))
            if query:
                clauses.append('(instr(lower(c.title),lower(?))>0 OR EXISTS '
                    '(SELECT 1 FROM turns t WHERE t.chat_id=c.id AND '
                    '(instr(lower(t.request),lower(?))>0 OR instr(lower(t.answer),lower(?))>0)))')
                args.extend((query,query,query))
            where = ' WHERE '+ ' AND '.join(clauses) if clauses else ''
            rows = db.execute('SELECT c.* FROM chats c'+where+
                ' ORDER BY c.updated DESC,c.id DESC LIMIT ?', (*args,limit+1)).fetchall()
        return {'items': [dict(r) for r in rows[:limit]],
                'next': rows[limit-1]['id'] if len(rows)>limit else None}

    def page(self, ident, before=None, limit=100):
        limit = max(1, min(200, int(limit)))
        with self.db() as db:
            if not db.execute('SELECT 1 FROM chats WHERE id=?', (ident,)).fetchone():
                raise ValueError('Chat not found')
            rows = db.execute('SELECT * FROM turns WHERE chat_id=? AND (? IS NULL OR id<?) '
                              'ORDER BY id DESC LIMIT ?', (ident, before, before, limit+1)).fetchall()
            items=[dict(r) for r in reversed(rows[:limit])]
            visuals={row['id']:[] for row in items}
            if visuals:
                placeholders=','.join('?' for _ in visuals)
                for visual in db.execute('SELECT id,turn_id,data FROM turn_visuals WHERE turn_id IN ('+
                                         placeholders+') ORDER BY id',tuple(visuals)):
                    visuals[visual['turn_id']].append({**json.loads(visual['data']),'id':visual['id']})
            for row in items:row['visuals']=visuals[row['id']]
        return {'items': items,
                'before': rows[limit-1]['id'] if len(rows)>limit else None}

    def add_visual(self, turn, visual):
        fields=('kind','title','path','extension','labels','values')
        data=json.dumps({k:visual[k] for k in fields if k in visual},sort_keys=True,allow_nan=False)
        if len(data)>20000:raise ValueError('Visual exceeds the history limit')
        with self.db() as db:
            db.execute('INSERT OR IGNORE INTO turn_visuals(turn_id,data) VALUES (?,?)',(turn,data))

    def begin(self, ident, request, source='text'):
        now = time.time()
        with self.db() as db:
            row = db.execute('SELECT title FROM chats WHERE id=?', (ident,)).fetchone()
            if not row: raise ValueError('Chat not found')
            title = row['title']
            if title == 'New chat':
                title = ' '.join(request.split())[:70] or title
            db.execute('UPDATE chats SET title=?,updated=? WHERE id=?', (title, now, ident))
            return db.execute('INSERT INTO turns(chat_id,request,source,created,updated) VALUES (?,?,?,?,?)',
                              (ident, request, source, now, now)).lastrowid

    def finish(self, turn, result):
        now = time.time()
        with self.db() as db:
            db.execute('UPDATE turns SET answer=?,status=?,checkpoint=?,updated=? WHERE id=?',
                       (str(result.get('answer','')), str(result.get('status','incomplete')),
                        str(result.get('checkpoint','')), now, turn))
            db.execute('UPDATE chats SET updated=? WHERE id=(SELECT chat_id FROM turns WHERE id=?)',
                       (now, turn))

    def context(self, ident, exclude=None, limit=256, query=''):
        with self.db() as db:
            rows = db.execute('SELECT id,request,answer,status FROM turns WHERE chat_id=? '
                              'AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?',
                              (ident, exclude, exclude, limit)).fetchall()
            older = []
            words = sorted(set(re.findall(r'[a-z0-9_]{4,}', query.lower())) -
                           {'this','that','with','from','have','what','when','where','previous','again','please'})[:6]
            if len(rows)==limit and words:
                scores = '+'.join('(CASE WHEN instr(lower(request || \' \' || answer),?)>0 THEN 1 ELSE 0 END)'
                                  for _ in words)
                older = db.execute('SELECT id,request,answer,status,('+scores+') AS score FROM turns '
                                   'WHERE chat_id=? AND id<? AND score>0 ORDER BY score DESC,id DESC LIMIT 12',
                                   (*words,ident,rows[-1]['id'])).fetchall()
        combined = sorted([*older,*rows],key=lambda r:r['id'])
        return [{k:r[k] for k in ('request','answer','status')} for r in combined]

    def resume_turn(self, request, checkpoint):
        with self.db() as db:
            row = db.execute("SELECT id,chat_id FROM turns WHERE request=? AND "
                             "(checkpoint=? OR (checkpoint='' AND status IN ('running','interrupted'))) "
                             "ORDER BY id DESC LIMIT 1", (request, str(checkpoint))).fetchone()
        return (row['chat_id'], row['id']) if row else None

    def mark_running(self, turn):
        with self.db() as db:
            db.execute("UPDATE turns SET status='running',answer='',updated=? WHERE id=?", (time.time(), turn))

    def recover_stale(self):
        # A previous process may have exited before recording its answer.
        with self.db() as db:
            db.execute("UPDATE turns SET status='interrupted',answer=CASE WHEN answer='' THEN "
                       "'The previous session stopped before saving a reply.' ELSE answer END,updated=? "
                       "WHERE status='running'", (time.time(),))

    def import_legacy(self, path):
        # Old logs have no chat IDs, so preserve them in one clearly named chat.
        with self.db() as db:
            if db.execute("SELECT 1 FROM settings WHERE key='legacy_checked'").fetchone(): return
            if path.is_file():
                pairs, pending = [], None
                with path.open(encoding='utf8', errors='replace') as f:
                    for line in f:
                        try:
                            event = json.loads(line)
                            data = event.get('data', {})
                            if event.get('kind') == 'user' and data.get('text') and not data.get('chat_id'):
                                if pending: pairs.append(pending)
                                pending = [data['text'], '', 'interrupted', event.get('time') or time.time()]
                            elif event.get('kind') == 'answer' and pending and not data.get('chat_id'):
                                pending[1:3] = [str(data.get('text','')), str(data.get('status','incomplete'))]
                                pairs.append(pending); pending = None
                        except (ValueError, TypeError, AttributeError):
                            continue
                if pending: pairs.append(pending)
                if pairs:
                    ident, now = uuid.uuid4().hex, time.time()
                    db.execute('INSERT INTO chats VALUES (?,?,?,?)',
                               (ident, 'Earlier conversations', pairs[0][3], pairs[-1][3]))
                    db.executemany('INSERT INTO turns(chat_id,request,answer,status,source,created,updated) '
                                   'VALUES (?,?,?,?,?,?,?)',
                                   [(ident,q,a,s,'legacy',t,t) for q,a,s,t in pairs])
                    if not db.execute("SELECT 1 FROM settings WHERE key='active'").fetchone():
                        db.execute("INSERT INTO settings VALUES ('active',?)",(ident,))
            db.execute("INSERT INTO settings VALUES ('legacy_checked','1')")


def _cost(text):
    # Estimate prose cheaply. The agent checks the actual model token budget.
    data=str(text).encode('utf8')
    ascii_bytes=sum(b<128 for b in data)
    return (ascii_bytes+2)//3 + len(data)-ascii_bytes + 32


def chat_messages(history, context_size, query=''):
    """Return recent turns in order, plus bounded excerpts from older relevant turns."""
    budget = max(0, min(int(context_size * .30), 12000))
    if not history or budget < 256: return []
    recent, used, split = [], 0, len(history)
    for i in range(len(history)-1, -1, -1):
        turn = history[i]
        q, a = str(turn.get('request','')), str(turn.get('answer',''))
        if not a: a = 'Previous task status: '+str(turn.get('status','incomplete'))
        elif turn.get('status') in ('incomplete','interrupted'):
            a = 'Task status: '+turn['status']+'\n'+a
        cost = _cost(q)+_cost(a)
        if used+cost > budget*0.78:
            if not recent:
                # Keep both ends of a very long latest exchange within the budget.
                cap = max(32, int(budget*.95))
                q, a = q.encode('utf8')[:cap].decode('utf8','ignore'), a.encode('utf8')[-cap:].decode('utf8','ignore')
                recent = [{'role':'user','content':q+'\n[Excerpt]'},
                          {'role':'assistant','content':'[Excerpt]\n'+a}]
                split = i
            break
        recent[0:0] = [{'role':'user','content':q},{'role':'assistant','content':a}]
        used += cost
        split = i
    older = history[:split]
    if older:
        words = set(re.findall(r'[a-z0-9_]{3,}', query.lower()))
        ranked = sorted(enumerate(older), key=lambda x: (
            len(words & set(re.findall(r'[a-z0-9_]{3,}',
                (str(x[1].get('request',''))+' '+str(x[1].get('answer',''))).lower()))), x[0]), reverse=True)
        excerpts, room = [], int(budget*.20)
        for i, turn in ranked[:6]:
            excerpt = ('User: '+str(turn.get('request',''))[:240]+'\nJarvis: '+
                       str(turn.get('answer','') or turn.get('status',''))[:400])
            if _cost(excerpt)>room: continue
            excerpts.append((i,excerpt));room-=_cost(excerpt)
        if excerpts:
            recent.insert(0, {'role':'user','content':'Older exchanges, excerpts for context only:\n'+
                             '\n\n'.join(e for _,e in sorted(excerpts))})
    return recent
