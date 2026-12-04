"""Dispatcher orchestration primitives; not a public command interface.

Caller must hold the exclusive dispatcher lock, supply trusted configuration,
and provide a health check that runs exclusively as the research UID.
"""
import fcntl
import os
import hashlib
from release_git import admit, git, changes
from release_policy import validate_release
from release_api import fetch_verified_run
from release_bundle import bundle
from release_stage import stage
from release_pointer import current, switch, rollback, trusted_dir

def upgrade(*, root, repo, base, revision, run_id, workflow_id, branch,
            token, verify_workflow, health_check, pinned_workflow_path=None):
    root=trusted_dir(root)
    repo=trusted_dir(repo)
    previous=current(root)
    if previous is None:
        raise ValueError("Initial release must be installed separately")
    if previous!=base:
        raise ValueError("Active release does not match admission base")
    # Trusted callback must compare the workflow definition against an
    # administrator-pinned digest before any CI result is accepted.
    if verify_workflow(repo,revision) is not True:
        raise ValueError("Workflow definition not trusted")
    ci_revision,conclusion=fetch_verified_run(
        run_id,revision,workflow_id=workflow_id,branch=branch,token=token)
    if pinned_workflow_path is None:
        admit(repo,base,revision,ci_revision,conclusion)
    else:
        delta=changes(repo,base,revision)
        research=[]
        for path,mode,status in delta:
            if path==pinned_workflow_path:
                if mode!="100644" or status not in ("A","M"):
                    raise ValueError("Invalid pinned workflow change")
            else:
                research.append((path,mode,status))
        validate_release(revision,ci_revision,conclusion,research)
    files,manifest=bundle(repo,revision)
    dest=stage(root,revision,files,manifest)
    if health_check(dest) is not True:
        raise ValueError("Staged release health check failed")
    switch(root,revision,expected=previous)
    try:
        if health_check(dest) is not True:
            raise ValueError("Activated release health check failed")
    except BaseException:
        rollback(root,revision,previous)
        raise
    return {"previous":previous,"revision":revision,"status":"activated",
            "file_count":len(manifest),"ci_run_id":run_id}

def locked_upgrade(*, root, repo, base, revision, run_id, workflow_id, branch,
                   token, workflow_path, workflow_digest, health_check):
    root=trusted_dir(root)
    def verify_workflow(repo,revision):
        if workflow_path!=".github/workflows/h1-v5-ci.yml":
            raise ValueError("Invalid workflow path")
        return hashlib.sha256(git(repo,"show",revision+":"+workflow_path)).hexdigest()==workflow_digest
    fd=os.open(root/"upgrade.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return upgrade(root=root,repo=repo,base=base,revision=revision,run_id=run_id,
                       workflow_id=workflow_id,branch=branch,token=token,
                       verify_workflow=verify_workflow,health_check=health_check,
                       pinned_workflow_path=workflow_path)
    finally:
        os.close(fd)
