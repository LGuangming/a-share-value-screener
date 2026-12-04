"""Local root-approved release gate. No remote staging or arbitrary fetches.

Only a root administrator can stage a pinned commit from the existing local
repository. The timer applies that one approved release when all old jobs
have drained; the candidate's own installer performs its migration/rollback.
An interrupted or failed application is never replayed automatically.
"""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

ROOT=Path("/var/lib/ashare-br04-release")
SOURCE=Path("/opt/ashare-br04-v8-source")
DEST=Path("/opt/ashare-control")
STATE=Path("/var/lib/ashare-control")
SPOOL=Path("/var/lib/ashare-control-spool")
UNITS=("ashare-vps-control","ashare-research-worker","ashare-collection-worker","ashare-operations-worker")
SHA=re.compile(r"[a-f0-9]{40}\Z")
TERMINAL={"completed","failed","timeout","rejected","interrupted_unknown_do_not_retry"}

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def trusted(path):
    if not path.is_absolute() or path.resolve()!=path:
        raise ValueError("Unexpected symlink or relative path")
    for p in (path,*path.parents):
        s=p.stat()
        if s.st_uid!=0 or s.st_mode&0o022:
            raise ValueError("Release path must be root-owned and immutable to services")
    return path

def execute(*args,timeout=60,**kw):
    return subprocess.run([str(a) for a in args],check=True,timeout=timeout,**kw)

def git(path,*args):
    return execute("/usr/bin/git","-C",trusted(path),*args,capture_output=True,text=True,
                   env={**os.environ,"GIT_OPTIONAL_LOCKS":"0"}).stdout.strip()

def read_version(path):
    m=re.search(r"^VERSION=([0-9]+)(?:\s|$)",path.read_text(),re.M)
    if not m:raise ValueError("Bridge version missing")
    return int(m.group(1))

def validate_revision(rev,version,current):
    if not isinstance(rev,str) or not SHA.fullmatch(rev):raise ValueError("Expected an exact commit SHA")
    if type(version) is not int or version!=current+1 or version<11 or version>999:
        raise ValueError("Only the next explicitly approved release may be staged")

def state():
    path=ROOT/"state.json"
    if not path.exists():return {"phase":"idle"}
    trusted(path)
    d=json.loads(path.read_text())
    if not isinstance(d,dict) or d.get("phase") not in ("idle","approved","deferred","applying","completed","failed","interrupted"):
        raise ValueError("Invalid release state")
    return d

def save(d):
    tmp=ROOT/"state.tmp"
    if tmp.exists():tmp.unlink()
    with tmp.open("x") as f:
        json.dump(d,f,sort_keys=True,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
    os.replace(tmp,ROOT/"state.json")
    fd=os.open(ROOT,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def candidate(d):
    rev=d["revision"];version=d["version"]
    validate_revision(rev,version,d["previous_version"])
    return ROOT/"candidates"/rev,Path("ops/vps-control")/("upgrade-br04-v"+str(version)+".sh")

def validate_candidate(d):
    checkout,relative=candidate(d)
    trusted(checkout)
    installer=trusted(checkout/relative)
    if git(checkout,"rev-parse","HEAD")!=d["revision"] or git(checkout,"status","--porcelain","--untracked-files=all"):
        raise ValueError("Candidate checkout changed")
    if sha256(installer)!=d["installer_sha256"]:
        raise ValueError("Approved installer changed")
    if read_version(trusted(checkout/"ops/vps-control/bridge.py"))!=d["version"]:
        raise ValueError("Candidate version differs")
    return checkout,installer

def stage(rev,version):
    old=state()
    if old["phase"] in ("approved","deferred","applying","interrupted"):
        raise ValueError("Existing approval or uncertain release must be resolved locally first")
    current=read_version(trusted(DEST/"bridge.py"))
    validate_revision(rev,version,current)
    trusted(SOURCE)
    if git(SOURCE,"cat-file","-t",rev)!="commit":
        raise ValueError("Exact revision is not a local commit")
    checkout=ROOT/"candidates"/rev
    if checkout.exists():raise ValueError("Candidate already staged; preserve evidence and use a new revision")
    execute("/usr/bin/git","-C",SOURCE,"worktree","add","--detach",checkout,rev,timeout=120)
    installer=trusted(checkout/"ops/vps-control"/("upgrade-br04-v"+str(version)+".sh"))
    d={"phase":"approved","revision":rev,"version":version,"previous_version":current,"installer_sha256":sha256(installer),
       "previous_bridge_sha256":sha256(trusted(DEST/"bridge.py")),"approved_unix":int(time.time())}
    validate_candidate(d)
    log=ROOT/("check-"+rev+".log")
    try:
        with log.open("x") as f:
            execute("/bin/bash","-n",installer,stdout=f,stderr=subprocess.STDOUT)
            execute("/bin/bash",installer,"--check",rev,cwd=checkout,timeout=300,stdout=f,stderr=subprocess.STDOUT)
    except Exception:
        save({**d,"phase":"failed","reason":"candidate_preflight_failed","finished_unix":int(time.time())})
        raise
    save(d)
    print("BR04 RELEASE STAGED AND APPROVED",rev,"VERSION",version)

def unit_value(unit,field):
    return execute("/usr/bin/systemctl","show","--value","-p",field,unit,capture_output=True,text=True).stdout.strip()

def idle():
    # The installer repeats the check after stopping timers. Never terminate
    # active jobs here. A busy system defers rather than fails the approval.
    for u in UNITS:
        if unit_value(u+".timer","ActiveState")!="active":return False,"timer_not_active"
        if unit_value(u+".service","ActiveState") not in ("inactive","failed"):return False,"worker_active"
        if unit_value(u+".service","Job") not in ("","0"):return False,"worker_job_pending"
    for p in STATE.glob("issue-*.json"):
        if p.is_symlink() or json.loads(p.read_text()).get("delivery")!="closed":return False,"bridge_receipt_open"
    for lane in ("research","collection","operations"):
        for p in (SPOOL/lane/"requests").glob("issue-*.json"):
            result=SPOOL/lane/"results"/p.name
            if not result.is_file() or result.is_symlink() or json.loads(result.read_text()).get("status") not in TERMINAL:
                return False,"worker_receipt_open"
    return True,None

def apply():
    d=state()
    if d["phase"]=="applying":
        save({**d,"phase":"interrupted","reason":"uncertain_installation_requires_local_review"})
        return
    if d["phase"] not in ("approved","deferred"):return
    try:
        checkout,installer=validate_candidate(d)
        if (read_version(trusted(DEST/"bridge.py"))!=d["previous_version"] or
            sha256(trusted(DEST/"bridge.py"))!=d["previous_bridge_sha256"]):
            raise ValueError("Installed baseline changed")
        ready,reason=idle()
    except Exception:
        save({**d,"phase":"failed","reason":"precondition_or_candidate_integrity_failed","finished_unix":int(time.time())})
        raise
    if not ready:
        save({**d,"phase":"deferred","reason":reason,"last_checked_unix":int(time.time())})
        return
    d={**d,"phase":"applying","started_unix":int(time.time())}
    d.pop("reason",None)
    save(d)
    # Only the exact locally approved installer runs. No remote request can
    # create/modify this approval, set arguments, or change the executable.
    try:
        with (ROOT/("apply-"+d["revision"]+".log")).open("x") as f:
            execute("/bin/bash",installer,"--approve",d["revision"],cwd=checkout,timeout=600,stdout=f,stderr=subprocess.STDOUT)
        if read_version(trusted(DEST/"bridge.py"))!=d["version"]:
            raise ValueError("Installed version mismatch")
        for u in UNITS:
            if unit_value(u+".timer","ActiveState")!="active":raise ValueError("Timer restart failed")
    except Exception:
        # A migration script may already have rolled back. Never blindly
        # repeat a possibly applied root migration or mutate newly queued jobs.
        save({**d,"phase":"failed","reason":"application_or_health_check_failed","finished_unix":int(time.time())})
        raise
    save({**d,"phase":"completed","finished_unix":int(time.time())})
    print("BR04 RELEASE APPLIED",d["revision"],"VERSION",d["version"])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    s=sub.add_parser("stage");s.add_argument("revision");s.add_argument("version",type=int)
    sub.add_parser("apply");sub.add_parser("status")
    a=p.parse_args()
    if os.geteuid()!=0:p.error("Local root administrator only")
    os.umask(0o077)
    trusted(ROOT)
    if stat.S_IMODE(ROOT.stat().st_mode)!=0o700:p.error("Private release directory required")
    trusted(ROOT/"candidates")
    with (ROOT/"release.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if a.cmd=="stage":stage(a.revision,a.version)
        elif a.cmd=="apply":apply()
        else:print(json.dumps(state(),indent=2,sort_keys=True))

if __name__=="__main__":main()
