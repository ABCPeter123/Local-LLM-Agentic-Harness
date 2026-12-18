"""Small source windows for the live workspace view."""
from difflib import SequenceMatcher
import hashlib
from jarvis_monitor import file_view


class SourceViews:
    def __init__(self):
        self.previous={}
    def update(self,root,path):
        data=file_view(root,path)
        lines=data['text'].splitlines()[:2000]
        old=self.previous.get(data['path'])
        changed=set()
        if old is not None:
            for tag,_,_,start,end in SequenceMatcher(None,old,lines,autojunk=True).get_opcodes():
                if tag in ('replace','insert'):
                    changed.update(range(start,end))
        self.previous[data['path']]=lines
        if len(self.previous)>24:self.previous.pop(next(iter(self.previous)))
        center=min(changed) if changed else 0
        start=max(0,min(center-25,len(lines)-120))
        return {'path':data['path'],'start':start+1,'revision':hashlib.sha256(data['text'].encode('utf8')).hexdigest()[:12],
                'lines':[{'text':line[:300],'changed':i in changed}
                         for i,line in enumerate(lines[start:start+120],start)],
                'truncated':data['truncated'] or len(lines)>start+120}
