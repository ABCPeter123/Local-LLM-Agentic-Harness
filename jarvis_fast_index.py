"""Parallel, disk-backed repository indexing. Cached data is retrieval context only."""
import hashlib
import json
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path


def parse_document(item):
    from repo_index import symbols, terms
    from project_graph import import_refs
    rel,content=item
    return {'symbols':symbols(Path(rel),content),'terms':dict(Counter(terms(content))),
            'imports':import_refs(rel,content)}


def fingerprint(st,raw):
    return '|'.join([*(str(getattr(st,k,0)) for k in ('st_size','st_mtime_ns','st_ctime_ns','st_dev','st_ino')),
                     hashlib.sha256(raw).hexdigest()])


def should_parallelize(inputs,options):
    """Avoid Windows process startup for small batches of changed source files."""
    return (options['cpu_workers']>1 and len(inputs)>=800 and
            sum(len(content) for _,content in inputs)>=1024*1024)


def refresh(index,options,cache_dir):
    from repo_index import EXT,terms
    from project_graph import DependencyGraph
    ws=index.ws
    key=hashlib.sha256(str(ws.root).casefold().encode()).hexdigest()[:24]
    folder=Path(cache_dir);folder.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(folder/('index-v1-'+key+'.sqlite'),timeout=10)
    try:
        db.execute('pragma busy_timeout=10000')
        db.execute('pragma cache_size=-32768')
        try:db.execute('pragma mmap_size=268435456')
        except sqlite3.Error:pass
        db.execute('create table if not exists docs (path text primary key, stamp text, content text, meta text)')
        index.partial=False;index.total=0;index.cache_hits=index.cache_misses=0
        candidates=[];remaining=options['index_bytes']
        for path in ws.files(ws.root):
            index.total+=1
            if index.total>index.limit:index.partial=True;break
            if path.suffix.lower() not in EXT and path.name not in ('Makefile','Dockerfile'):continue
            try:
                rel=path.relative_to(ws.root).as_posix();path=ws.path(rel);st=path.stat()
                if st.st_size>min(remaining,180000):index.partial=True;continue
                remaining-=st.st_size
                candidates.append((rel,path,fingerprint(st,path.read_bytes())))
            except (OSError,ValueError):continue
        cached={p:(stamp,content,meta) for p,stamp,content,meta in
                db.execute('select path,stamp,content,meta from docs')}
        data={};missing=[]
        for rel,path,stamp in candidates:
            row=cached.get(rel)
            if row and row[0]==stamp:
                try:
                    meta=json.loads(row[2])
                    if not isinstance(row[1],str) or not isinstance(meta,dict):raise ValueError()
                    if not isinstance(meta.get('symbols'),list) or not isinstance(meta.get('terms'),dict):raise ValueError()
                    if not isinstance(meta.get('imports'),list):raise ValueError()
                    if any(not isinstance(v,list) or len(v)!=2 or type(v[0]) is not int or not isinstance(v[1],str)
                           for v in meta['symbols']):raise ValueError()
                    if any(not isinstance(v,list) or len(v)!=3 or v[0] not in ('py','js') or
                           not isinstance(v[1],str) or type(v[2]) is not int or v[2]<0 for v in meta['imports']):raise ValueError()
                    if any(type(v) is not int or v<0 for v in meta['terms'].values()):raise ValueError()
                    data[rel]=(row[1],meta);index.cache_hits+=1;continue
                except (ValueError,TypeError):pass
            missing.append((rel,path,stamp))
        def read(item):
            rel,path,stamp=item
            try:
                raw,content=ws.read(path)
                if fingerprint(path.stat(),raw)!=stamp:return None
                return rel,stamp,content
            except (OSError,ValueError,UnicodeError):return None
        if missing:
            with ThreadPoolExecutor(max_workers=options['io_workers']) as pool:
                fresh=[row for row in pool.map(read,missing) if row is not None]
        else:fresh=[]
        inputs=[(rel,content) for rel,_,content in fresh]
        if should_parallelize(inputs,options):
            try:
                with ProcessPoolExecutor(max_workers=options['cpu_workers']) as pool:
                    parsed=list(pool.map(parse_document,inputs,chunksize=12))
            except (OSError,RuntimeError,BrokenProcessPool):
                parsed=list(map(parse_document,inputs))
        else:parsed=list(map(parse_document,inputs))
        updates=[]
        for (rel,stamp,content),meta in zip(fresh,parsed):
            data[rel]=(content,meta);index.cache_misses+=1
            updates.append((rel,stamp,content,json.dumps(meta,ensure_ascii=False,separators=(',',':'))))
        docs={};imports={}
        for rel,(content,meta) in data.items():
            syms=[(int(i),str(n)) for i,n in meta['symbols']]
            words=Counter(meta['terms']);refs=[tuple(r) for r in meta['imports']]
            docs[rel]=(Counter(terms(rel)),Counter(terms(' '.join(n for _,n in syms))),words,syms,content.splitlines())
            imports[rel]=refs
        with db:
            db.executemany('insert or replace into docs values (?,?,?,?)',updates)
            db.executemany('delete from docs where path=?',((p,) for p in cached.keys()-data.keys()))
        index.docs=docs;index.graph=DependencyGraph(imports)
    finally:db.close()
