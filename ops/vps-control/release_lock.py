"""Lock file must reside in the trusted root-owned release store."""
import fcntl
import os
import stat
from contextlib import contextmanager
from release_pointer import trusted_dir

@contextmanager
def dispatcher_lock(root):
    root=trusted_dir(root)
    fd=os.open(root/".dispatcher.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode & 0o077 or info.st_nlink!=1:
            raise ValueError("Untrusted dispatcher lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)
