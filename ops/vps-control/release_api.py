"""Trusted dispatcher only; never expose credentials to research workers."""
import json
import urllib.request
from release_ci import verify_run

REPOSITORY = "LGuangming/a-share-value-screener"
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected GitHub API redirect")

def fetch_verified_run(run_id, revision, *, workflow_id, branch, token):
    if type(run_id) is not int or run_id <= 0:
        raise ValueError("Invalid run ID")
    if not isinstance(token,str) or not token or any(c.isspace() for c in token):
        raise ValueError("Invalid API credential")
    url = f"https://api.github.com/repos/{REPOSITORY}/actions/runs/{run_id}"
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ashare-release-control"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(req, timeout=20) as response:
        raw = response.read(1048577)
    if len(raw) > 1048576:
        raise ValueError("Oversized CI evidence")
    run = json.loads(raw)
    if run.get("id") != run_id:
        raise ValueError("CI run identity mismatch")
    return verify_run(run, revision, repository=REPOSITORY,
                      workflow_id=workflow_id, branch=branch)
