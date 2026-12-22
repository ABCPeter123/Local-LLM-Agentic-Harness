"""Hold a process-lifetime lock for one integrated JARVIS instance."""
import os
from pathlib import Path


class InstanceLock:
    def __init__(self,state):
        self.path=Path(state)/'jarvis-instance.lock'
        self.file=None

    def __enter__(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        file=self.path.open('a+b')
        try:
            file.seek(0,2)
            if file.tell()==0:file.write(b'\0');file.flush()
            file.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(file.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            file.close();return False
        self.file=file
        return True

    def __exit__(self,*args):
        if self.file:
            self.file.close();self.file=None
