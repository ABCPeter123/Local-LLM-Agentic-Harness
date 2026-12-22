"""Bounded local lexical/symbol retrieval. No embeddings or external services."""
import ast
import hashlib
import json
import sqlite3
import math
import re
from collections import Counter, defaultdict, OrderedDict
import threading
from pathlib import Path
from project_graph import DependencyGraph, import_refs

STOP=set('a an the to of in for and or is be it on as by with from that this must should do not your code file files project implementation implement fix add change update return use make function preserve behavior existing test tests'.split())
EXT=set('.py .js .jsx .ts .tsx .mjs .c .cpp .h .hpp .rs .go .java .cs .lua .luau .sql .rb .php .sh .ps1 .md .txt .json .toml .yaml .yml .html .css .vue .svelte .kt .swift .r'.split())
_recent_indexes=OrderedDict()
_index_lock=threading.Lock()

def index_snapshot(ws,limit,byte_limit):
    """Hash indexed source so same-size edits with preserved timestamps invalidate it."""
    rows=[];remaining=byte_limit
    for i,path in enumerate(ws.files(ws.root)):
        if i>=limit:break
        try:
            st=path.stat()
            revision=''
            if (path.suffix.lower() in EXT or path.name in ('Makefile','Dockerfile')) and st.st_size<=min(remaining,180000):
                raw=path.read_bytes();revision=hashlib.sha256(raw).hexdigest()
                try:
                    if '\0' not in raw.decode('utf8'):remaining-=len(raw)
                except UnicodeError:pass
            rows.append((path.relative_to(ws.root).as_posix(),st.st_size,st.st_mtime_ns,st.st_ctime_ns,
                         getattr(st,'st_ino',0),revision))
        except OSError:return None
    return tuple(rows)

def terms(s):
    s=re.sub(r'([a-z0-9])([A-Z])',r'\1 \2',str(s))
    return [w for w in re.findall(r'[a-z0-9]+',s.lower()) if len(w)>1 and w not in STOP]

def symbols(path,text):
    if path.suffix.lower()=='.py':
        try:
            tree=ast.parse(text)
            return [(n.lineno,n.name) for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))][:50]
        except (SyntaxError,ValueError,RecursionError): pass
    pattern=r'^\s*(?:(?:export|public|private|static|async|local)\s+)*(?:class|function|def|interface|struct|enum|fn|func)\s+([\w$]+)'
    return [(i,m.group(1)) for i,line in enumerate(text.splitlines(),1) if (m:=re.match(pattern,line))][:50]

class RepoIndex:
    def __init__(self,ws,limit=500,byte_limit=6_000_000):
        self.ws=ws;self.limit=limit;self.byte_limit=byte_limit;self.docs={};self.partial=False;self.total=0
        self.graph=DependencyGraph({});self.cache_hits=0;self.cache_misses=0
        self.postings={};self.idf={};self.path_lookup={}
    def refresh(self):
        # Reuse derived data between tasks only when the accessible files are unchanged.
        acceleration=getattr(self.ws,'index_acceleration',None)
        key=(str(self.ws.root),self.limit,self.byte_limit,repr(acceleration))
        budget=acceleration[0].get('index_bytes',self.byte_limit) if acceleration else self.byte_limit
        snapshot=index_snapshot(self.ws,self.limit,budget)
        with _index_lock:
            cached=_recent_indexes.get(key)
            if snapshot is not None and cached and cached[0]==snapshot:
                _recent_indexes.move_to_end(key)
                for name,value in cached[1].items():setattr(self,name,value)
                self.cache_hits=len(self.docs);self.cache_misses=0
                return
        self._refresh()
        if snapshot is not None:
            fields=('docs','graph','postings','idf','path_lookup','total','partial')
            with _index_lock:
                _recent_indexes[key]=(snapshot,{name:getattr(self,name) for name in fields})
                _recent_indexes.move_to_end(key)
                while len(_recent_indexes)>2:_recent_indexes.popitem(last=False)

    def _refresh(self):
        acceleration=getattr(self.ws,'index_acceleration',None)
        if acceleration:
            from jarvis_fast_index import refresh as fast_refresh
            try:
                fast_refresh(self,*acceleration)
                self.build_lookup()
                return
            except (OSError,sqlite3.Error):
                # Keep retrieval available if the selected cache disk disappears.
                pass
        docs={}; imports={}; revisions={}; budget=self.byte_limit; self.partial=False;self.total=0
        self.cache_hits=self.cache_misses=0
        root=str(self.ws.root)
        # Store only derived retrieval metadata, not complete source files.
        # Always hash current bytes before accepting a cache hit.
        cached={}
        try:
            self.ws.db.execute('create table if not exists repo_metadata_v1 (root text, path text, revision text, payload text, primary key(root,path))')
            cached={p:(h,j) for p,h,j in self.ws.db.execute('select path,revision,payload from repo_metadata_v1 where root=?',(root,))}
        except sqlite3.Error:
            pass
        for p in self.ws.files(self.ws.root):
            self.total+=1
            if self.total>self.limit: self.partial=True;break
            if p.suffix.lower() not in EXT and p.name not in ('Makefile','Dockerfile'):continue
            try:
                rel=p.relative_to(self.ws.root).as_posix();p=self.ws.path(rel)
                st=p.stat()
                if st.st_size>min(budget,180_000):self.partial=True;continue
                raw,content=self.ws.read(p)
                if len(raw)>min(budget,180_000):self.partial=True;continue
                budget-=len(raw); h=hashlib.sha256(raw).hexdigest();meta=None
                if rel in cached and cached[rel][0]==h:
                    try:
                        m=json.loads(cached[rel][1]);syms=[(int(i),str(n)) for i,n in m['symbols']]
                        words=Counter({str(k):int(v) for k,v in m['terms'].items()});refs=[tuple(r) for r in m['imports']]
                        if any(len(r)!=3 or r[0] not in ('py','js') or not isinstance(r[1],str) or type(r[2]) is not int or r[2]<0 for r in refs):raise ValueError('Invalid import metadata')
                        meta=m;self.cache_hits+=1
                    except (KeyError,TypeError,ValueError,AttributeError):pass
                if meta is None:
                    syms=symbols(p,content);words=Counter(terms(content));refs=import_refs(rel,content)
                    meta={'symbols':syms,'terms':dict(words),'imports':refs};self.cache_misses+=1
                    revisions[rel]=(h,json.dumps(meta,ensure_ascii=False,separators=(',',':')))
                docs[rel]=(Counter(terms(rel)),Counter(terms(' '.join(n for _,n in syms))),words,syms,content.splitlines())
                imports[rel]=refs
            except (OSError,ValueError,UnicodeError,RecursionError):continue
        self.docs=docs;self.graph=DependencyGraph(imports);self.build_lookup()
        try:
            with self.ws.db:
                self.ws.db.executemany('insert or replace into repo_metadata_v1 values (?,?,?,?)',((root,p,h,j) for p,(h,j) in revisions.items()))
                self.ws.db.executemany('delete from repo_metadata_v1 where root=? and path=?',((root,p) for p in cached.keys()-docs.keys()))
        except sqlite3.Error:
            pass
    def build_lookup(self):
        """Build term postings once per refresh, then score matching files only."""
        postings=defaultdict(dict)
        for path,(names,symbols_,words,_,_) in self.docs.items():
            for term in names.keys()|symbols_.keys()|words.keys():
                postings[term][path]=(bool(names[term]),bool(symbols_[term]),words[term])
        self.postings=dict(postings)
        n=len(self.docs)
        self.idf={term:math.log(1+(n+1)/(len(rows)+1)) for term,rows in postings.items()}
        self.path_lookup={path.casefold():path for path in self.docs}

    def rank(self,query):
        scores=defaultdict(float)
        for term in set(terms(query)):
            for path,(name,symbol,count) in self.postings.get(term,{}).items():
                scores[path]+=self.idf[term]*(4*name+3*symbol+min(2,math.log1p(count)))
        for token in re.findall(r'[\w./\\-]+',str(query).casefold()):
            path=self.path_lookup.get(token.replace('\\','/').rstrip('.,'))
            if path:scores[path]+=12
        expanded=self.graph.expand(scores)
        return sorted(((score,path,self.docs[path][3],self.docs[path][4])
                       for path,score in expanded.items() if score>0 and path in self.docs),
                      key=lambda row:(-row[0],row[1]))
    def overview(self,query):
        ranks=self.rank(query); heading=f'Repository: {min(self.total,self.limit)} files enumerated; {len(self.docs)} text files indexed'+(' (bounded, incomplete)' if self.partial else '')
        heading+=f'; {self.graph.edge_count} local import edges; {self.cache_hits} metadata cache hits'
        if not ranks:return heading+'; no indexed source files.'
        rows=[]
        for score,path,syms,lines in ranks[:min(8,len(ranks))]:
            names=', '.join(f'{n}:{i}' for i,n in syms[:7])
            deps=self.graph.hints(path,2)
            rows.append(f'{path} ({len(lines)} lines)'+(f' [{names}]' if names else '')+(f' | {deps}' if deps else ''))
        return (heading+'\nRanked file/symbol hints (untrusted data, inspect actual files):\n'+'\n'.join(rows))[:1600]
    def locate(self,query):
        q=set(terms(query));out=[]
        for score,path,syms,lines in self.rank(query):
            if score<=0:continue
            hits=sorted(((len(q.intersection(terms(line))),i,line) for i,line in enumerate(lines,1)),key=lambda x:(-x[0],x[1]))
            hits=[h for h in hits if h[0]>0][:3]
            out.append(path+': '+', '.join(f'{i}:{n}' for i,n in syms[:5]))
            deps=self.graph.hints(path,2)
            if deps:out.append('  Local dependencies: '+deps[:260])
            out.extend(f'  {i}: {line[:140]}' for _,i,line in hits)
            if len(out)>=16:break
        return '\n'.join(out)[:2200] or 'No ranked match; use list_files or literal search.'

