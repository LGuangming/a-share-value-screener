"""Independent non-root local job worker. No GitHub credentials or API calls."""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import stat
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

# Python -I excludes script directory; installation directory is root-owned.
sys.path.insert(0,str(Path(__file__).resolve().parent))
import bridge

def config(path,lane):
    d=bridge.strict_json(bridge.trusted_file(path).read_text())
    fields={"repository_id","profiles","operation_targets"} if lane=="operations" else {"repository_id","profiles"}
    if set(d)!=fields or type(d["repository_id"]) is not int or d["repository_id"]<=0:
        raise ValueError("Invalid local worker config")
    if not isinstance(d["profiles"],dict) or len(d["profiles"])>16:raise ValueError("Invalid profiles")
    if lane=="operations":
        if d["profiles"]:raise ValueError("Operations lane forbids fixed executable profiles")
        bridge.validate_operation_targets(d["operation_targets"])
    for k,v in d["profiles"].items():
        if not bridge.PROFILE.fullmatch(k) or set(v)!={"script","timeout_seconds"} or type(v["timeout_seconds"]) is not int or not 1<=v["timeout_seconds"]<=7200:
            raise ValueError("Invalid local worker profile")
        allowed=Path("/opt/ashare-control/profiles")
        script=bridge.trusted_file(v["script"],True)
        if not script.is_relative_to(allowed):raise ValueError("Untrusted worker profile")
        if lane=="collection" and (k not in ("collect-reference","collect-dividend","collect-dividend-full") or script!=allowed/k):
            raise ValueError("Collection worker accepts only fixed collection wrappers")
    return d

def read_request(path,lane,repository_id):
    d=bridge.bounded_json(path)
    fields={"schema","repository_id","issue_id","profile","request_sha256","lane"}
    if lane=="operations":fields.add("operation_request")
    if (set(d)!=fields or d["schema"]!="ashare-local-job-v1" or d["repository_id"]!=repository_id
        or d["lane"]!=lane or type(d["issue_id"]) is not int or d["issue_id"]<=0
        or path.name!=f"issue-{d['issue_id']}.json" or not isinstance(d["profile"],str)
        or not bridge.PROFILE.fullmatch(d["profile"]) or not isinstance(d["request_sha256"],str)
        or not re.fullmatch(r"[0-9a-f]{64}",d["request_sha256"])):
        raise ValueError("Invalid job request")
    if lane=="operations":
        if d["profile"]!="typed-operation":raise ValueError("Invalid operation profile")
        bridge.validate_operation(d["operation_request"])
        if hashlib.sha256(bridge.dump(d["operation_request"]).encode()).hexdigest()!=d["request_sha256"]:
            raise ValueError("Operation request hash mismatch")
    return d

def execute_operation(doc,cfg):
    bridge.validate_operation(doc)
    if not bridge.operation_allowed(doc,cfg):
        return {"status":"rejected","reason":"not_enabled"}
    spec=cfg["operation_targets"][doc["target"]]
    root=bridge.local_path(spec["root"])
    parts=bridge.inspect_relative(doc["relative"])
    requested=bridge.OPERATION_MODES[doc["mode"]]
    started=time.monotonic()
    parent=None;child=None
    try:
        # Resolve all parent components without following symlinks.
        # No recursive creation: each parent must already exist.
        parent=bridge.open_local(root.joinpath(*parts[:-1]),True)
        flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_NONBLOCK
        created=False
        if doc["operation"]=="mkdir":
            try:
                os.mkdir(parts[-1],requested,dir_fd=parent)
                created=True
            except FileExistsError:pass
        child=os.open(parts[-1],flags,dir_fd=parent)
        before=os.fstat(child)
        if before.st_uid!=os.geteuid():
            return {"status":"rejected","reason":"not_owner"}
        current=stat.S_IMODE(before.st_mode)
        if doc["operation"]=="mkdir" and not created and current!=requested:
            return {"status":"rejected","reason":"mode_mismatch"}
        if current!=requested:
            os.fchmod(child,requested)
        after=os.fstat(child)
        if stat.S_IMODE(after.st_mode)!=requested:
            return {"status":"failed","reason":"mode_mismatch"}
        # Ensure name still refers to this directory at verification time.
        named=os.stat(parts[-1],dir_fd=parent,follow_symlinks=False)
        if (named.st_dev,named.st_ino)!=(after.st_dev,after.st_ino):
            return {"status":"failed","reason":"unsafe_path"}
        if created:os.fsync(parent)
        os.fsync(child)
        return {"status":"completed","changed":created or current!=requested,
                "elapsed_seconds":round(time.monotonic()-started,3)}
    except FileNotFoundError:return {"status":"failed","reason":"not_found"}
    except PermissionError:return {"status":"failed","reason":"permission_denied"}
    except (OSError,ValueError):return {"status":"failed","reason":"unsafe_path"}
    finally:
        if child is not None:os.close(child)
        if parent is not None:os.close(parent)

def store(path,doc):
    tmp=path.with_suffix(".tmp")
    if tmp.exists():tmp.unlink()
    with tmp.open("x") as f:
        f.write(bridge.dump(doc));f.flush();os.fchmod(f.fileno(),0o640);os.fsync(f.fileno())
    os.replace(tmp,path)
    fd=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)

def execute(profile,spec,lane,credential):
    if spec is None:return {"status":"rejected"}
    script=bridge.trusted_file(spec["script"],True)
    env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"}
    if lane=="research":
        env["ASHARE_RESEARCH_WORK"]="/var/lib/ashare-research-work"
    else:
        if credential is None:raise ValueError("Missing worker credential")
        token=credential.read_text().strip()
        if not token:raise ValueError("Empty collection credential")
        env["TUSHARE_TOKEN"]=token
        env["TUSHARE_API_SOURCE"]="official"
    started=time.monotonic()
    with subprocess.Popen([str(script)],cwd="/",env=env,stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True) as proc:
        try:
            code=proc.wait(timeout=spec["timeout_seconds"])
            result={"status":"completed" if code==0 else "failed","exit_code":code}
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGKILL);proc.wait()
            result={"status":"timeout"}
    result["elapsed_seconds"]=round(time.monotonic()-started,3)
    return result

def run(lane,cfg,credential=None,executor=execute):
    inbox=bridge.SPOOL/lane/"requests";out=bridge.SPOOL/lane/"results"
    with (out/"worker.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        # Files are never deleted automatically. Retain one receipt per request.
        for path in sorted(inbox.glob("issue-*.json")):
            req=read_request(path,lane,cfg["repository_id"])
            dest=out/path.name
            identity={**req,"schema":"ashare-local-result-v1"}
            if dest.exists():
                old=bridge.bounded_json(dest)
                if any(old.get(k)!=v for k,v in identity.items()):raise ValueError("Worker receipt identity changed")
                if old["status"]=="running":
                    store(dest,{**identity,"status":"interrupted_unknown_do_not_retry"})
                    return
                if old["status"] not in ("completed","failed","timeout","rejected","interrupted_unknown_do_not_retry"):
                    raise ValueError("Unknown worker receipt status")
                continue
            store(dest,{**identity,"status":"running"})
            try:
                if lane=="operations":result=execute_operation(req["operation_request"],cfg)
                else:result=executor(req["profile"],cfg["profiles"].get(req["profile"]),lane,credential)
            except Exception:result={"status":"failed"}
            store(dest,{**identity,**result})
            return

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--lane",required=True,choices=sorted(bridge.LANES))
    p.add_argument("--config",required=True,type=Path)
    p.add_argument("--credential",type=Path)
    a=p.parse_args()
    if os.geteuid()==0:p.error("Refuse root worker")
    if a.lane!="collection" and a.credential:p.error("Non-collection worker must not receive collection credential")
    try:run(a.lane,config(a.config,a.lane),a.credential)
    except Exception:
        print("VPS_WORKER_FAILED: check local configuration and queue receipts",file=sys.stderr)
        raise SystemExit(1)
if __name__=="__main__":main()
