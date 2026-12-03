"""Dispatcher orchestration primitives; not a public command interface.

Caller must hold the exclusive dispatcher lock, supply trusted configuration,
and provide a health check that runs exclusively as the research UID.
"""
from release_git import admit
from release_api import fetch_verified_run
from release_bundle import bundle
from release_stage import stage
from release_pointer import current, switch, rollback, trusted_dir

def upgrade(*, root, repo, base, revision, run_id, workflow_id, branch,
            token, verify_workflow, health_check):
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
    admit(repo,base,revision,ci_revision,conclusion)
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
