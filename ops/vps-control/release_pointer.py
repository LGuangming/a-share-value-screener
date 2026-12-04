"""Pointer operations for a root-owned release store; caller holds dispatcher lock."""
import os
import stat
import tempfile
from pathlib import Path
from release_policy import SHA

def trusted_dir(path):
    p=Path(path)
    if not p.is_absolute() or p.resolve()!=p:
        raise ValueError("Noncanonical release directory")
    for part in (p,*p.parents):
        s=part.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode & 0o022:
            raise ValueError("Untrusted release directory")
    return p

def target(root, revision):
    if not isinstance(revision,str) or not SHA.fullmatch(revision):
        raise ValueError("Invalid release SHA")
    return trusted_dir(root/"versions"/revision)

def current(root):
    root=trusted_dir(root)
    p=root/"current"
    if not p.is_symlink():
        if p.exists(): raise ValueError("Invalid current pointer")
        return None
    value=os.readlink(p)
    revision=value.removeprefix("versions/")
    if value!="versions/"+revision:
        raise ValueError("Invalid pointer target")
    target(root,revision)
    return revision

def switch(root, revision, *, expected):
    root=trusted_dir(root)
    target(root,revision)
    previous=current(root)
    if previous!=expected:
        raise ValueError("Concurrent or unexpected pointer change")
    with tempfile.TemporaryDirectory(prefix=".switch-",dir=root) as tmp:
        link=Path(tmp)/"current"
        link.symlink_to("versions/"+revision)
        os.replace(link,root/"current")
        fd=os.open(root,os.O_DIRECTORY|os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)
    return previous

def rollback(root, failed, previous):
    if previous is None:
        raise ValueError("No previous release; manual recovery required")
    return switch(root,previous,expected=failed)
