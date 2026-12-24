"""General-purpose workspace data tools with bounded reads and non-overwriting writes."""
import csv
import json
from agent import digest

def table_preview(ws,path,offset=0,limit=10):
    from jarvis_filesystem import read_path
    p=read_path(ws,path)
    if p.suffix.lower() not in ('.csv','.tsv') or not p.is_file():
        raise ValueError('Select a CSV or TSV file')
    if type(offset) is not int or offset<0 or offset>100000 or type(limit) is not int or not 1<=limit<=30:
        raise ValueError('Invalid row range')
    if p.stat().st_size>32*1024*1024:raise ValueError('Table exceeds 32 MB preview limit')
    rows=[]
    with p.open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.reader(stream,delimiter='\t' if p.suffix.lower()=='.tsv' else ',')
        header=next(reader,[])
        if len(header)>100 or len(json.dumps(header,ensure_ascii=False))>1500:raise ValueError('Table is too wide for preview')
        for index,row in enumerate(reader):
            if index<offset:continue
            if len(rows)>=limit:break
            bounded=[value[:150] for value in row[:len(header)]]
            if len(json.dumps(rows+[bounded],ensure_ascii=False))+len(json.dumps(header))>2000:
                if not rows:raise ValueError('Row too wide for preview; use read_file or a script')
                break
            rows.append(bounded)
        else:index=None
    return json.dumps({'columns':header,'rows':rows,'next_offset':offset+len(rows) if index is not None else None},
                      ensure_ascii=False)

def copy_file(ws,source,destination):
    """Copy an existing workspace file to a new path, with a verified hash receipt."""
    if not ws.allow_write:raise ValueError('Workspace writes are disabled')
    src,dst=ws.path(source),ws.path(destination)
    if not src.is_file():raise ValueError('Source must be a workspace file')
    if not dst.parent.is_dir():raise ValueError('Destination directory does not exist; use workspace_mkdir')
    if src.stat().st_size>64*1024*1024:raise ValueError('Copy exceeds 64 MB; use an authorized command')
    with src.open('rb') as source_stream:
        data=source_stream.read(64*1024*1024+1)
    if len(data)>64*1024*1024:raise ValueError('Copy exceeds 64 MB')
    with dst.open('xb') as stream:stream.write(data)
    revision=digest(data)
    if digest(dst.read_bytes())!=revision:raise OSError('Copy verification failed')
    relative=dst.relative_to(ws.root).as_posix()
    ws.changed[relative]={'before':None,'backup':None,'after':revision}
    ws.read_hash[str(dst)]=revision
    ws.verified=None;ws.index_dirty=True;ws.epoch+=1
    return 'Written '+relative+'; verified copy revision '+revision[:12]

def mkdir(ws,path):
    if not ws.allow_write:raise ValueError('Workspace writes are disabled')
    p=ws.path(path)
    p.mkdir(parents=True,exist_ok=True)
    ws.epoch+=1;ws.index_dirty=True
    return 'Directory exists: '+p.relative_to(ws.root).as_posix()
