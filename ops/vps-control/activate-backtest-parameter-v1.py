#!/usr/bin/python3
"""Explicit root-local activation/rollback of P1 mounts using the existing Compose pair."""
import argparse
import copy
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

APP=Path("/opt/ashare/app")
CONFIG=Path("/opt/ashare/config/.env")
LOCAL=APP/"compose.loopback.yaml"
STAGE=Path("/opt/ashare-backtest-parameter-v1")
QUEUE=Path("/var/lib/ashare-backtest-parameter-v1")
BACKUP=STAGE/"activation"
LOCK=Path("/run/lock/ashare-production-pipeline.lock")
TIMER="ashare-backtest-parameter.timer"
SERVICE="ashare-backtest-parameter.service"
DC=["/usr/bin/docker","compose","-p","ashare","--env-file",str(CONFIG),"-f","compose.yaml","-f","compose.loopback.yaml","--profile","worker"]
BASE="# Host-network OpenResty: no external proxy network.\nservices:\n  web:\n    ports:\n      - \"127.0.0.1:${ASHARE_LOOPBACK_PORT:-3000}:3000\"\n    networks:\n      web_loopback:\nnetworks:\n  web_loopback:\n    driver: bridge\n"
ADDITION="    environment:\n      BACKTEST_PARAMETER_QUEUE_ENABLED: \"1\"\n      BACKTEST_PARAMETER_QUEUE_ROOT: /data/backtest-queue\n    volumes:\n      - type: bind\n        source: /var/lib/ashare-backtest-parameter-v1/requests\n        target: /data/backtest-queue/requests\n        read_only: false\n        bind:\n          create_host_path: false\n      - type: bind\n        source: /var/lib/ashare-backtest-parameter-v1/statuses\n        target: /data/backtest-queue/statuses\n        read_only: true\n        bind:\n          create_host_path: false\n      - type: bind\n        source: /var/lib/ashare-backtest-parameter-v1/results\n        target: /data/backtest-queue/results\n        read_only: true\n        bind:\n          create_host_path: false\n"
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","HOME":"/root"}
MOUNTS={str(QUEUE/k):("/data/backtest-queue/"+k,k!="requests") for k in ("requests","statuses","results")}
SETTINGS={"BACKTEST_PARAMETER_QUEUE_ENABLED":"1","BACKTEST_PARAMETER_QUEUE_ROOT":"/data/backtest-queue"}

def need(ok,msg):
    if not ok:raise ValueError(msg)
def trusted(p):
    need(p.resolve(strict=True)==p,"noncanonical administrative path")
    for x in (p,*p.parents):
        s=x.stat();need(s.st_uid==0 and not s.st_mode&0o022,"untrusted administrative path")
def transform(s):
    need(s==BASE,"local loopback Compose differs from reviewed baseline")
    return s.replace("  web:\n","  web:\n"+ADDITION,1)
def run(args,capture=False,allow=False,input=None):
    r=subprocess.run(args,cwd=APP,env=ENV,input=input,stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,text=True,timeout=120)
    if not allow:need(r.returncode==0,"local command failed: "+Path(args[0]).name)
    return r
def cfg():
    return json.loads(run(DC+["config","--format","json"],True).stdout)
def atomic(path,s,mode=0o644):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".p1-")
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            f.write(s);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
        os.replace(tmp,path)
        d=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(d)
        finally:os.close(d)
    finally:Path(tmp).unlink(missing_ok=True)

def check_delta(before,after):
    a=copy.deepcopy(after);b=copy.deepcopy(before)
    web=a["services"]["web"];old=b["services"]["web"]
    for key,value in SETTINGS.items():
        need(key not in old.get("environment",{}) and web["environment"].pop(key,None)==value,"unexpected queue environment")
    existing=web.get("volumes",[]); extra=[]
    keep=[]
    for row in existing:
        source=row.get("source")
        if source in MOUNTS:
            target,ro=MOUNTS[source]
            need(row.get("type")=="bind" and row.get("target")==target and bool(row.get("read_only",False))==ro and row.get("bind",{}).get("create_host_path") is False,"unsafe queue mount")
            extra.append(source)
        else:keep.append(row)
    need(len(extra)==3 and set(extra)==set(MOUNTS),"missing or duplicate queue mount")
    web["volumes"]=keep
    need(a==b,"unrelated Compose configuration changed")

def check_active(unit):
    r=run(["/usr/bin/systemctl","show","-p","ActiveState","--value",unit],True)
    return r.stdout.strip() not in ("inactive","failed")
def idle():
    for u in ("ashare-research-worker.service","ashare-collection-worker.service","ashare-authorized-release.service","ashare-authorized-technical.service","ashare-fin24-daily.service",SERVICE):
        need(not check_active(u),"active task: "+u)
def inspect():
    d=json.loads(run(["/usr/bin/docker","inspect","ashare-web-1"],True).stdout)
    need(len(d)==1,"Web container identity")
    return d[0]
def current(rev):
    d=inspect()
    need(d["Config"]["Labels"].get("org.opencontainers.image.revision")==rev,"production revision mismatch")
    need(d["State"]["Status"]=="running" and d["State"].get("Health",{}).get("Status")=="healthy","production unhealthy")
    need(d["Config"]["User"]=="10001:10010","unexpected Web UID")
    return d
def match_image(config,d):
    image=config["services"]["web"]["image"]
    need(re.search(r"@sha256:[0-9a-f]{64}$",image) is not None,"unpinned Web image")
    data=json.loads(run(["/usr/bin/docker","image","inspect",image],True).stdout)
    need(len(data)==1 and data[0]["Id"]==d["Image"],"Compose image differs from running verified image")
def recreate(rev,expected_image):
    run(DC+["up","-d","--no-deps","--force-recreate","--pull","never","web"])
    for _ in range(45):
        d=inspect()
        if d["State"].get("Health",{}).get("Status")=="healthy":break
        time.sleep(2)
    d=current(rev);need(d["Image"]==expected_image,"unexpected image after recreate")
    return d
def check_mounts(d,enabled):
    rows={x["Destination"]:x for x in d["Mounts"]}
    for source,(dest,ro) in MOUNTS.items():
        if enabled:
            need(dest in rows and rows[dest]["Source"]==source and rows[dest]["RW"]== (not ro),"container mount mismatch")
        else:need(dest not in rows,"queue mount not removed")
def http(enabled):
    # Existing password is only consumed inside container; neither it nor
    # the session cookie nor page body is printed or passed in host arguments.
    script=r'''
const assert=require("node:assert/strict");
(async()=>{
  const base="http://127.0.0.1:3000";
  const req=(p,o={})=>fetch(base+p,{redirect:"manual",signal:AbortSignal.timeout(15000),...o});
  const login=await req("/login",{method:"POST",headers:{"content-type":"application/x-www-form-urlencoded",origin:base,"sec-fetch-site":"same-origin"},body:new URLSearchParams({password:process.env.SITE_ACCESS_PASSWORD,next:"/backtest"})});
  assert.equal(login.status,303);
  const cookie=login.headers.get("set-cookie").split(";")[0],headers={cookie};
  assert.equal((await req("/api/health",{headers})).status,200);
  assert.equal((await req("/api/backtest/jobs")).status,401);
  const list=await req("/api/backtest/jobs",{headers});
  assert.equal(list.status,process.argv[2]==="on"?200:503);
  if(process.argv[2]==="on")assert(Array.isArray((await list.json()).jobs));
  const p=await req("/backtest?strategy=oversold_reversion_v0",{headers});
  assert.equal(p.status,200);
  const html=await p.text();assert(html.includes("34.33%")&&html.includes("-17.26%"));
  if(process.argv[2]==="on")assert(html.includes("自定义组合参数"));
})().catch(()=>{process.exitCode=1;});
'''
    run(["/usr/bin/docker","exec","-i","ashare-web-1","/nodejs/bin/node","-", "on" if enabled else "off"],True,input=script)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("mode",choices=("check","activate","rollback"));p.add_argument("revision");a=p.parse_args()
    need(os.geteuid()==0 and re.fullmatch(r"[0-9a-f]{40}",a.revision),"explicit local root and exact revision required")
    for path in (APP,CONFIG,LOCAL,APP/"compose.yaml",STAGE,STAGE/"revisions",Path("/etc/systemd/system")/SERVICE,Path("/etc/systemd/system")/TIMER):
        trusted(path)
    for k in ("requests","statuses","results","work"):
        d=QUEUE/k;need(d.resolve(strict=True)==d and d.is_dir(),"queue path")
    with os.fdopen(os.open(LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"r+") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        d=current(a.revision);before=cfg();match_image(before,d);idle()
        s=LOCAL.read_text()
        if a.mode in ("check","activate"):
            new=transform(s);need(not check_active(TIMER),"parameter timer already active")
            need(not BACKUP.exists(),"activation backup already exists; inspect previous attempt")
            check_mounts(d,False)
            if a.mode=="check":
                # Deliberately no production write or recreate during preflight.
                print("P1 ACTIVATION PREFLIGHT PASS");return
            BACKUP.mkdir(mode=0o700)
            atomic(BACKUP/"compose.original",s,0o600);atomic(BACKUP/"compose.enabled",new,0o600)
            atomic(BACKUP/"activation-revision",a.revision+"\n",0o600)
            changed=False
            try:
                atomic(LOCAL,new);changed=True
                after=cfg();check_delta(before,after);match_image(after,d)
                live=recreate(a.revision,d["Image"]);check_mounts(live,True);http(True)
                run(["/usr/bin/systemctl","enable","--now",TIMER])
                need(check_active(TIMER),"timer activation failed")
                print("P1 ACTIVATED; authenticated readiness PASS; real job acceptance still required")
            except Exception:
                run(["/usr/bin/systemctl","disable","--now",TIMER],allow=True)
                if changed:
                    atomic(LOCAL,s)
                    match_image(cfg(),d)
                    live=recreate(a.revision,d["Image"]);check_mounts(live,False);http(False)
                raise
        else:
            for x in (BACKUP,BACKUP/"compose.original",BACKUP/"compose.enabled"):trusted(x)
            original=(BACKUP/"compose.original").read_text()
            need(transform(original)==s==(BACKUP/"compose.enabled").read_text(),"local Compose drift; manual review required")
            # Never stop a live worker; stop timer activation then check again.
            was=check_active(TIMER)
            run(["/usr/bin/systemctl","disable","--now",TIMER])
            try:need(not check_active(SERVICE),"worker still active")
            except Exception:
                if was:run(["/usr/bin/systemctl","enable","--now",TIMER])
                raise
            try:
                atomic(LOCAL,original);after=cfg();check_delta(after,before);match_image(after,d)
                live=recreate(a.revision,d["Image"]);check_mounts(live,False);http(False)
                print("P1 DISABLED; queue history and staged files retained")
            except Exception:
                atomic(LOCAL,s);match_image(cfg(),d)
                live=recreate(a.revision,d["Image"]);check_mounts(live,True);http(True)
                if was:run(["/usr/bin/systemctl","enable","--now",TIMER])
                raise

if __name__=="__main__":
    try:main()
    except Exception as e:
        # Do not leak subprocess output or expanded Compose secrets.
        print("BLOCK: "+(str(e) if isinstance(e,ValueError) and not isinstance(e,json.JSONDecodeError) else type(e).__name__))
        raise SystemExit(1)
