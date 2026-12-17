"""Opt-in, workspace-scoped historical verification receipts; never replay edits."""
import json
import time
from pathlib import Path
from agent import atomic, digest
from repo_index import terms


class SolutionMemory:
    def __init__(self, path, ws, trusted_tasks):
        self.path = Path(path)
        self.ws = ws
        self.allowed = {t['verify_python']:t['verifier_sha'] for t in trusted_tasks.values()}

    def load(self):
        if not self.path.exists(): return []
        data = json.loads(self.path.read_text(encoding='utf8'))
        if data.get('workspace') != str(self.ws.root) or data.get('version') != 1:
            raise ValueError('Memory belongs to a different workspace or version')
        rows = data['entries']
        if not isinstance(rows,list) or len(rows)>100: raise ValueError('Invalid memory records')
        return rows

    def current(self, row):
        try:
            verifier = row['verifier']
            if self.allowed.get(verifier) != row['verifier_sha']: return False
            if digest(Path(verifier).read_bytes()) != row['verifier_sha']: return False
            hashes = row['hashes']
            if not isinstance(hashes,dict) or not 1<=len(hashes)<=50: return False
            for rel, h in hashes.items():
                raw,_ = self.ws.read(self.ws.path(rel))
                if digest(raw)!=h: return False
            return True
        except (OSError,ValueError,UnicodeError,KeyError,TypeError): return False

    def remember(self, task, result):
        v = result.get('verification') or {}
        if result.get('status')!='verified' or v.get('exit')!=0 or v!=self.ws.verified: return False
        hashes=v.get('hashes')
        if not hashes or hashes!=self.ws.snapshot(): return False
        row={'objective':task['objective'][:800], 'hashes':hashes, 'verifier':task['verify_python'],
             'verifier_sha':task['verifier_sha'], 'verified_at':int(time.time()),
             'model_calls':result.get('model_calls',0), 'tokens':result.get('tokens',0)}
        if not self.current(row): return False
        rows=[r for r in self.load() if not (r.get('objective')==row['objective'] and r.get('verifier')==row['verifier'])]
        rows.append(row)
        atomic(self.path,json.dumps({'version':1,'workspace':str(self.ws.root),'entries':rows[-100:]},ensure_ascii=False,indent=2).encode())
        return True

    def retrieve(self, objective):
        q=set(terms(objective));ranked=[]
        if not q:return []
        for row in self.load():
            if not self.current(row):continue
            text=row['objective']+' '+' '.join(row['hashes'])
            overlap=q.intersection(terms(text))
            if overlap:ranked.append((len(overlap),row['verified_at'],row))
        ranked.sort(key=lambda r:(-r[0],-r[1]))
        return [{'historical_objective':r['objective'][:500], 'files':list(r['hashes'])[:12],
                 'verification':'Previously passed; recorded edited files and verifier still match. Recheck current task.'}
                for _,_,r in ranked[:3]]
