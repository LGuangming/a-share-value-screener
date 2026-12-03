"""Validate GitHub API evidence. Transport and credential ownership are external."""
from release_policy import SHA

def verify_run(run, revision, *, repository, workflow_id, branch):
    if not isinstance(revision,str) or not SHA.fullmatch(revision):
        raise ValueError("Invalid release SHA")
    if (run.get("head_sha") != revision
        or run.get("head_branch") != branch
        or run.get("event") != "push"
        or run.get("workflow_id") != workflow_id
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
        or (run.get("repository") or {}).get("full_name","").lower() != repository.lower()
        or (run.get("head_repository") or {}).get("full_name","").lower() != repository.lower()):
        raise ValueError("Untrusted or unsuccessful CI run")
    if type(run.get("id")) is not int or run["id"] <= 0:
        raise ValueError("Missing CI run identity")
    return revision, "success"
