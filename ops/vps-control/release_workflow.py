"""Workflow identity must be pinned by administrator-owned configuration."""
import hashlib
import re
from release_git import git
from release_policy import SHA

def verify_workflow(repo, revision, path, expected_sha256):
    if not isinstance(revision,str) or not SHA.fullmatch(revision):
        raise ValueError("Invalid revision")
    if not isinstance(path,str) or not re.fullmatch(r"\.github/workflows/[A-Za-z0-9_-]+\.ya?ml",path):
        raise ValueError("Invalid workflow path")
    if not isinstance(expected_sha256,str) or not re.fullmatch(r"[0-9a-f]{64}",expected_sha256):
        raise ValueError("Invalid pinned digest")
    entry=git(repo,"ls-tree",revision,"--",path).decode("utf-8").strip()
    if not entry:
        return False
    header,name=entry.split("\t",1)
    mode,kind,oid=header.split()
    if mode!="100644" or kind!="blob" or name!=path or not SHA.fullmatch(oid):
        return False
    if int(git(repo,"cat-file","-s",oid))>262144:
        return False
    return hashlib.sha256(git(repo,"cat-file","blob",oid)).hexdigest()==expected_sha256
