import sys,struct,json,os
from pathlib import Path
assets=sys.argv[1]
import numpy as np
from faster_whisper import WhisperModel
m=WhisperModel(str(Path(assets)/'whisper'),device='cpu',compute_type='int8',local_files_only=True,cpu_threads=min(3,os.cpu_count() or 2))
inp=sys.stdin.buffer;out=sys.stdout
out.write(json.dumps({'ready':True})+'\n');out.flush()
while True:
    h=inp.read(4)
    if len(h)<4:break
    n=struct.unpack('<I',h)[0];raw=inp.read(n)
    a=np.frombuffer(raw,dtype=np.float32)
    try:
        segs,_=m.transcribe(a,language='en',beam_size=1,vad_filter=False)
        text=' '.join(s.text.strip() for s in segs).strip()
    except Exception as e:
        text='';sys.stderr.write(str(e)+'\n')
    out.write(json.dumps({'text':text})+'\n');out.flush()
