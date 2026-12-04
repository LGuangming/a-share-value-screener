"""Trusted Git repository only; caller must admit revision before staging."""
import hashlib
from pathlib import PurePosixPath
from release_git import git
from release_policy import SHA

def bundle(repo, revision):
    if not isinstance(revision,str) or not SHA.fullmatch(revision):
        raise ValueError("Invalid revision")
    if git(repo,"cat-file","-t",revision).strip()!=b"commit":
        raise ValueError("Expected commit")
    entries=git(repo,"ls-tree","-r","-z",revision,"--","backend").split(b"\0")
    if entries.pop()!=b"":
        raise ValueError("Invalid tree")
    files={}
    manifest={}
    total=0
    for entry in entries:
        header,rawpath=entry.split(b"\t",1)
        mode,kind,oid=header.decode("ascii").split()
        name=rawpath.decode("utf-8")
        p=PurePosixPath(name)
        if p.suffix!=".py":
            continue
        if (mode!="100644" or kind!="blob" or not SHA.fullmatch(oid)
            or p.is_absolute() or str(p)!=name or ".." in p.parts
            or p.parts[0]!="backend" or name in files):
            raise ValueError("Invalid Python tree entry")
        size=int(git(repo,"cat-file","-s",oid))
        total+=size
        if size<0 or total>64*1024*1024 or len(files)>=10000:
            raise ValueError("Bundle limit exceeded")
        data=git(repo,"cat-file","blob",oid)
        if len(data)!=size:
            raise ValueError("Blob size mismatch")
        files[name]=data
        manifest[name]=hashlib.sha256(data).hexdigest()
    if not files:
        raise ValueError("Empty Python bundle")
    return files,manifest
