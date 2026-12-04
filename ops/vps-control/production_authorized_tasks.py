#!/usr/bin/python3
"""Fixed local production tasks. Root-owned, no remote arguments or credentials in receipts."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from datetime import date

APP=Path("/opt/ashare/app")
CONF=Path("/opt/ashare/config/.env")
UPDATER=Path("/opt/ashare/scripts/ashare-update.py")
DEPLOY=Path("/opt/ashare/scripts/ashare-production-deploy.sh")
OUT=Path("/var/lib/ashare-control-snapshots")
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","HOME":"/root"}
DC=["/usr/bin/docker","compose","-p","ashare","--env-file",str(CONF),"-f","compose.yaml","-f","compose.loopback.yaml","--profile","worker"]
STRATEGIES={"ma_trend_research_v0","oversold_reversion_v0"}
def trusted(path):
    if path.resolve()!=path: raise ValueError("symlink in trusted path")
    for p in (path,*path.parents):
        s=p.stat()
        if s.st_uid!=0 or s.st_mode&0o022: raise ValueError("untrusted local file or directory")
    return path
def check():
    if os.geteuid()!=0: raise ValueError("local administrator required")
    for p in (APP,CONF,UPDATER,DEPLOY,APP/"compose.yaml",APP/"compose.loopback.yaml",OUT):
        trusted(p)
    # A later change to either root helper requires a new local review.
    for p, digest in ((UPDATER,"be0c84088409c7e78113003892d1a2e652991a7c09ecc760394c7ece5a51b518"),(DEPLOY,"08a29bf599c1bc693db99d97a2c9007c594b46c98c4bba0976bdca84c8be1f2c")):
        if hashlib.sha256(p.read_bytes()).hexdigest()!=digest: raise ValueError("reviewed production script changed")
def receipt(name,doc):
    trusted(OUT)
    with tempfile.NamedTemporaryFile(mode="w",dir=OUT,delete=False) as f:
        p=Path(f.name)
        json.dump(doc,f,allow_nan=False); f.write("\n"); f.flush()
        os.fchmod(f.fileno(),0o644); os.fsync(f.fileno())
    os.replace(p,OUT/name)
def busy():
    for unit in ("ashare-research-worker.service","ashare-collection-worker.service"):
        result=subprocess.run(["/usr/bin/systemctl","show","-p","ActiveState","--value",unit],
                              capture_output=True,text=True,check=True,env=ENV)
        if result.stdout.strip() not in ("inactive","failed"): return True
    return False
def run(args,capture=False,env=None):
    return subprocess.run(args,cwd=APP,env=ENV if env is None else env,check=True,
                          stdout=subprocess.PIPE if capture else None,text=True)
def web_state():
    cid=run(DC+["ps","-q","web"],True).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{12,64}",cid): return "unknown",None
    row=run(["/usr/bin/docker","inspect","--format",
      '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{index .Config.Labels "org.opencontainers.image.revision"}}',cid],True).stdout.split()
    if len(row)!=3: return "unknown",None
    state="healthy" if row[:2]==["running","healthy"] else "pending" if row[:2]==["running","starting"] else "unhealthy"
    return state,row[2] if re.fullmatch(r"[a-f0-9]{40}",row[2]) else None
def deployment_report(state,revision=None):
    doc={"status":"LOCAL_DEPLOYMENT_SNAPSHOT_V1","state":state,"captured_unix":int(time.time())}
    if revision: doc["revision"]=revision
    receipt("production-deployment.json",doc)
def deploy():
    before,rev=web_state()
    if busy():
        deployment_report("pending",rev); return
    deployment_report("pending",rev)
    try:
        # The existing root-approved updater independently verifies the official
        # successful release receipt, immutable digests, ancestry and rollback.
        run(["/usr/bin/python3",str(UPDATER),"apply","600000.SH","2025"],
            env={**ENV,"ASHARE_DEPLOY_CONFIRM":"APPLY-VERIFIED-PRODUCTION-PAIR"})
        state,current=web_state()
        for _ in range(18):
            if state!="pending": break
            time.sleep(5)
            state,current=web_state()
        deployment_report(state,current)
        if state!="healthy" or not current: raise ValueError("production health not verified")
        if current!=rev:
            subprocess.run(["/usr/bin/systemctl","start","--no-block","ashare-authorized-technical.service"],check=True,env=ENV)
    except Exception:
        # A failed apply may have rolled back to a healthy prior revision.
        try: _,current=web_state()
        except Exception: current=None
        deployment_report("unknown",current); raise
def progress(state,completed=0,code=None):
    d={"status":state,"completed":completed,"total":2}
    if code is not None: d["exit_code"]=code
    receipt("technical-screen-progress.json",d)
def parse_screen(text,status):
    data=json.loads(text.strip().splitlines()[-1])
    if data.get("status")!=status: raise ValueError("technical run status mismatch")
    day=data["trade_date"]
    if date.fromisoformat(day).isoformat()!=day: raise ValueError("invalid market date")
    counts=data["candidate_counts"]; coverage=data["coverage"]
    if set(counts)!=STRATEGIES or any(type(x)!=int or x<0 for x in counts.values()): raise ValueError("invalid candidate counts")
    ready=coverage["ready"]
    if set(ready)!=STRATEGIES or any(type(x)!=int or x<=0 for x in ready.values()): raise ValueError("invalid coverage")
    eligible=coverage["eligible"]; observed=coverage["observed_today"]
    if type(eligible)!=int or type(observed)!=int or not 0<observed<=eligible: raise ValueError("invalid universe")
    if any(counts[k]>ready[k] or ready[k]>observed for k in STRATEGIES): raise ValueError("inconsistent coverage")
    return {"trade_date":day,"candidate_counts":counts,"coverage":coverage}
def screen():
    if busy(): progress("blocked"); return
    # The same host lock as the existing production deployment/data pipeline.
    lock=Path("/run/lock/ashare-production-pipeline.lock")
    fd=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: progress("blocked"); return
        progress("running")
        command=DC+["run","-T","--rm","--no-deps","--pull","never","--entrypoint","/usr/local/bin/python3","worker","-m","value_screener.technical_daily_screen"]
        completed=0
        try:
            dry=parse_screen(run(command,True).stdout,"dry_run"); completed=1
            progress("running",completed)
            # Publish the freshly verified snapshot, rather than trusting a stale receipt.
            published=parse_screen(run(command+["--publish"],True).stdout,"published")
            if published!=dry: raise ValueError("dry run and publication differ; investigate")
            receipt("technical-screen-result.json",published)
            progress("completed",2,0)
        except Exception:
            progress("failed",completed,1); raise
    finally:
        os.close(fd)
if __name__=="__main__":
    check()
    if sys.argv[1:]==["check"]: print("TRUSTED LOCAL PRODUCTION PATHS PASS")
    elif sys.argv[1:]==["deploy"]: deploy()
    elif sys.argv[1:]==["screen"]: screen()
    else: raise SystemExit("fixed local task required")
