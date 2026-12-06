"""Process-held locks for the supported single-host deployment."""
import os
from contextlib import contextmanager
from pathlib import Path

@contextmanager
def service_lock(root:Path,name:str):
    root.mkdir(parents=True,exist_ok=True)
    handle=(root/(name+'.lock')).open('a+b')
    if handle.tell()==0:
        handle.write(b'0')
        handle.flush()
    handle.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise RuntimeError(f'{name} service is running or storage is locked') from None
    try:yield
    finally:
        handle.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(),fcntl.LOCK_UN)
        handle.close()
