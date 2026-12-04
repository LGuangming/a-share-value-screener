"""Read-only Git evidence collection. CI verification is a separate trust boundary."""
import subprocess
from pathlib import Path
from release_policy import SHA, validate_release

def git(repo, *args):
    return subprocess.check_output(
        ["/usr/bin/git", "--no-replace-objects", "-C", str(repo), *args],
        env={"PATH":"/usr/bin:/bin","LANG":"C","GIT_CONFIG_NOSYSTEM":"1",
             "GIT_CONFIG_GLOBAL":"/dev/null","GIT_OPTIONAL_LOCKS":"0"},
        stdin=subprocess.DEVNULL, timeout=60)

def changes(repo, base, revision):
    repo = Path(repo)
    if not repo.is_absolute() or repo.resolve() != repo:
        raise ValueError("Invalid repository location")
    for sha in (base, revision):
        if not isinstance(sha,str) or not SHA.fullmatch(sha):
            raise ValueError("Invalid commit")
        if git(repo,"cat-file","-t",sha).strip() != b"commit":
            raise ValueError("Expected commit object")
    git(repo,"merge-base","--is-ancestor",base,revision)
    raw = git(repo,"diff-tree","--no-commit-id","--no-renames","--raw",
              "--no-abbrev","-r","-z",base,revision)
    parts = raw.split(b"\0")
    if parts.pop() != b"" or len(parts)%2:
        raise ValueError("Invalid Git diff")
    result=[]
    for i in range(0,len(parts),2):
        oldmode,newmode,oldsha,newsha,status=parts[i].decode("ascii").split()
        if not oldmode.startswith(":"):
            raise ValueError("Invalid Git diff header")
        result.append((parts[i+1].decode("utf-8"),newmode,status))
    return result

def admit(repo, base, revision, verified_ci_revision, verified_ci_conclusion):
    return validate_release(revision,verified_ci_revision,
                            verified_ci_conclusion,changes(repo,base,revision))
