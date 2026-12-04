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
import selectors
import uuid
import subprocess
import sys
import time

# Python -I excludes script directory; installation directory is root-owned.
sys.path.insert(0,str(Path(__file__).resolve().parent))
import bridge

def config(path,lane):
    d=bridge.strict_json(bridge.trusted_file(path).read_text())
    fields={"repository_id","profiles","operation_targets"} if lane=="operations" else {"repository_id","profiles"}
    optional={"plans"} if lane=="operations" else set()
    if not fields<=set(d) or set(d)-fields-optional or type(d["repository_id"]) is not int or d["repository_id"]<=0:
        raise ValueError("Invalid local worker config")
    if not isinstance(d["profiles"],dict) or len(d["profiles"])>16:raise ValueError("Invalid profiles")
    if lane=="operations":
        bridge.validate_operation_targets(d["operation_targets"])
        if any(name not in d["profiles"] for target in d["operation_targets"].values() for name in target.get("commands",[])):
            raise ValueError("Unregistered command alias")
    for k,v in d["profiles"].items():
        fields={"script","timeout_seconds"}
        if lane=="operations":
            if not fields<=set(v) or set(v)-fields-{"retry_exit_codes","max_attempts"}:raise ValueError("Invalid command profile")
            attempts=v.get("max_attempts",1);codes=v.get("retry_exit_codes",[])
            if type(attempts) is not int or not 1<=attempts<=3 or not isinstance(codes,list) or len(codes)>8 or any(type(code) is not int or not 1<=code<=125 for code in codes) or (attempts>1 and not codes):
                raise ValueError("Invalid retry policy")
        elif set(v)!=fields:raise ValueError("Invalid local worker profile")
        # Preserve the explicitly approved BT05 V5 twelve-hour research run.
        # No other profile or lane gains a longer execution budget.
        max_timeout=43200 if lane=="research" and k=="bt05-h1-v5-baseline" and v.get("script")=="/opt/ashare-control/profiles/bt05-h1-v5-baseline" else 7200
        if not bridge.PROFILE.fullmatch(k) or type(v["timeout_seconds"]) is not int or not 1<=v["timeout_seconds"]<=max_timeout:
            raise ValueError("Invalid local worker profile")
        allowed=Path("/opt/ashare-control/profiles")
        script=bridge.trusted_file(v["script"],True)
        if not script.is_relative_to(allowed):raise ValueError("Untrusted worker profile")
        if k=="bt05-h1-v5-baseline" and (lane!="research" or script!=allowed/k):
            raise ValueError("V5 requires fixed research wrapper")
        if lane=="collection" and (k not in ("collect-reference","collect-dividend","collect-dividend-full") or script!=allowed/k):
            raise ValueError("Collection worker accepts only fixed collection wrappers")
    if lane=="operations":validate_plans(d)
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
    if doc["operation"]=="plan_status":return plan_status(doc,cfg)
    if doc["operation"]=="run_plan":return {"status":"rejected","reason":"plan_not_enabled"}  # needs checkpoint context
    if doc["operation"]=="run_command":return run_command(doc,cfg,root)
    if doc["operation"]=="verify_directory":
        try:
            fd=bridge.open_local(root.joinpath(*bridge.inspect_relative(doc["relative"])),True)
            try:
                st=os.fstat(fd)
                if stat.S_IMODE(st.st_mode)!=bridge.OPERATION_MODES[doc["mode"]]:return {"status":"failed","reason":"mode_mismatch"}
                return {"status":"completed","verified_steps":1}
            finally:os.close(fd)
        except FileNotFoundError:return {"status":"failed","reason":"not_found"}
        except PermissionError:return {"status":"failed","reason":"permission_denied"}
        except (ValueError,OSError):return {"status":"failed","reason":"unsafe_path"}
    if doc["operation"]=="repair_directories":
        changed=0
        for index,item in enumerate(doc["directories"]):
            result=execute_operation({**item,"schema":bridge.SCHEMA,"task":"operate","target":doc["target"],"operation":"ensure_directory"},cfg)
            if result["status"]!="completed":
                return {**result,"directories_checked":index+1,"directories_changed":changed}
            changed+=int(result["changed"])
        return {"status":"completed","directories_checked":len(doc["directories"]),"directories_changed":changed,"changed":bool(changed)}
    if doc["operation"] in ("stat","list") or doc["task"]=="inspect":
        result=bridge.inspect_request(doc,{"inspect_targets":{doc["target"]:{"root":str(root),"operations":[doc["operation"]]}}})
        if result["status"]=="unavailable":
            return {"status":"failed","reason":result["reason"] if result["reason"] in ("not_found","permission_denied") else "unsafe_path"}
        if result["status"]=="rejected":return {"status":"rejected","reason":"unsafe_path"}
        return result
    parts=bridge.inspect_relative(doc["relative"])
    if doc["operation"] not in bridge.DIR_OPERATIONS:return file_operation(doc,root,parts)
    requested=bridge.OPERATION_MODES[doc["mode"]]
    started=time.monotonic()
    parent=None;child=None
    try:
        # Resolve all parent components without following symlinks.
        # No recursive creation: each parent must already exist.
        parent=bridge.open_local(root.joinpath(*parts[:-1]),True)
        flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_NONBLOCK
        created=False
        if doc["operation"] in ("mkdir","ensure_directory"):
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

def log_evidence(raw):
    counts={}
    last=None
    for line in raw.decode("utf-8",errors="replace").splitlines():
        for name,pattern in bridge.INSPECT_SIGNATURES.items():
            if re.search(pattern,line,re.IGNORECASE):
                counts[name]=counts.get(name,0)+1;last=name
    return {"bytes_examined":len(raw),"signatures":counts,"last_signature":last}

def file_operation(doc,root,parts):
    parent=None;fd=None;tmp=None
    try:
        op=doc["operation"]
        if op=="write_note":
            parent=bridge.open_local(root.joinpath(*parts[:-1]),True)
            name=parts[-1];raw=doc["text"].encode()
            # Publish a new immutable-by-protocol note; never overwrite an existing file.
            tmp=".br04-"+uuid.uuid4().hex
            fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=parent)
            with os.fdopen(fd,"wb") as handle:
                fd=None;handle.write(raw);handle.flush();os.fsync(handle.fileno())
            try:
                os.link(tmp,name,src_dir_fd=parent,dst_dir_fd=parent,follow_symlinks=False)
                os.fsync(parent)
                return {"status":"completed","changed":True,"size_bytes":len(raw)}
            except FileExistsError:
                fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
                st=os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_nlink!=1:
                    return {"status":"rejected","reason":"unsafe_path"}
                if os.read(fd,513)!=raw:return {"status":"rejected","reason":"content_mismatch"}
                return {"status":"completed","changed":False,"size_bytes":len(raw)}
        if op not in ("hash_file","log_summary"):return {"status":"rejected","reason":"not_enabled"}
        path=root.joinpath(*parts)
        if op=="log_summary" and path.suffix.lower() not in (".log",".txt",".err",".out"):
            return {"status":"rejected","reason":"unsafe_path"}
        fd=bridge.open_local(path)
        with os.fdopen(fd,"rb") as handle:
            fd=None;st=os.fstat(handle.fileno())
            if st.st_nlink!=1:return {"status":"rejected","reason":"unsafe_path"}
            if op=="log_summary":
                handle.seek(max(0,st.st_size-65536))
                return {"status":"completed",**log_evidence(handle.read(65536))}
            if st.st_size>64*1024*1024:return {"status":"rejected","reason":"oversized"}
            h=hashlib.sha256();size=0
            while True:
                chunk=handle.read(1024*1024)
                if not chunk:break
                size+=len(chunk)
                if size>64*1024*1024:return {"status":"rejected","reason":"oversized"}
                h.update(chunk)
            after=os.fstat(handle.fileno())
            if (st.st_size,st.st_mtime_ns,st.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
                return {"status":"failed","reason":"unsafe_path"}
            return {"status":"completed","sha256":h.hexdigest(),"size_bytes":size}
    except FileNotFoundError:return {"status":"failed","reason":"not_found"}
    except PermissionError:return {"status":"failed","reason":"permission_denied"}
    except (ValueError,OSError):return {"status":"failed","reason":"unsafe_path"}
    finally:
        if fd is not None:os.close(fd)
        if parent is not None:
            if tmp is not None:
                try:os.unlink(tmp,dir_fd=parent)
                except FileNotFoundError:pass
            os.close(parent)

def command_once(spec,root):
    script=bridge.trusted_file(spec["script"],True)
    # Root-owned allowlisted wrapper only; no remote args, shell or inherited environment.
    rootfd=bridge.open_local(root,True)
    os.close(rootfd)
    start=time.monotonic();deadline=start+spec["timeout_seconds"]
    tail=bytearray()
    proc=subprocess.Popen([str(script)],cwd=str(root),env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","ASHARE_RESEARCH_WORK":str(root)},
                          stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
    timed_out=False
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout,selectors.EVENT_READ)
            while sel.get_map():
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    timed_out=True;break
                for key,_ in sel.select(min(remaining,0.25)):
                    chunk=os.read(key.fd,16384)
                    if not chunk:sel.unregister(key.fileobj);continue
                    tail.extend(chunk)
                    if len(tail)>65536:del tail[:-65536]
        if not timed_out:
            try:proc.wait(timeout=max(0,deadline-time.monotonic()))
            except subprocess.TimeoutExpired:timed_out=True
    finally:
        # Kill lingering descendants as well as the leader on timeout/exception.
        try:os.killpg(proc.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        proc.wait()
        proc.stdout.close()
    return {"status":"timeout" if timed_out else "completed" if proc.returncode==0 else "failed",
            **({} if timed_out else {"exit_code":proc.returncode}),**log_evidence(tail)}

def run_command(doc,cfg,root):
    spec=cfg["profiles"].get(doc["command"])
    if spec is None:return {"status":"rejected","reason":"command_not_enabled"}
    started=time.monotonic()
    attempts=spec.get("max_attempts",1)
    for n in range(1,attempts+1):
        result=command_once(spec,root)
        # Explicit exit-code allowlist only; never retry an unknown result or timeout.
        if result["status"]!="failed" or result.get("exit_code") not in spec.get("retry_exit_codes",[]) or n==attempts:break
        time.sleep(min(2**(n-1),4))
    return {**result,"attempts":n,"elapsed_seconds":round(time.monotonic()-started,3)}

def plan_step(target,step):
    return {**step,"schema":bridge.SCHEMA,"task":"operate","target":target}

def validate_plans(cfg):
    plans=cfg.get("plans",{})
    if not isinstance(plans,dict) or len(plans)>16:raise ValueError("Invalid local plans")
    aliases={name:target for target,spec in cfg["operation_targets"].items() for name in spec.get("plans",[])}
    if len(aliases)!=sum(len(spec.get("plans",[])) for spec in cfg["operation_targets"].values()) or set(aliases)!=set(plans):
        raise ValueError("Plan aliases must be unique and registered")
    for name,p in plans.items():
        if not isinstance(p,dict) or not {"target","steps"}<=set(p) or set(p)-{"target","steps","interval_seconds"} or p["target"]!=aliases[name]:
            raise ValueError("Invalid plan configuration")
        steps=p["steps"]
        if not isinstance(steps,list) or not 1<=len(steps)<=8:raise ValueError("Invalid plan length")
        periodic="interval_seconds" in p
        if periodic and (type(p["interval_seconds"]) is not int or not 900<=p["interval_seconds"]<=86400):
            raise ValueError("Invalid maintenance interval")
        if "run_plan" not in cfg["operation_targets"][p["target"]]["operations"]:raise ValueError("Plan execution not enabled")
        budget=0
        for step in steps:
            if not isinstance(step,dict) or set(step)&{"schema","task","target"} or step.get("operation") not in (bridge.PERIODIC_PLAN_OPS if periodic else bridge.PLAN_OPS):
                raise ValueError("Invalid plan step")
            if not bridge.operation_allowed(plan_step(p["target"],step),cfg):raise ValueError("Plan step not authorized")
            if step["operation"]=="run_command":
                spec=cfg["profiles"][step["command"]]
                budget+=spec["timeout_seconds"]*spec.get("max_attempts",1)+6
        if budget>300:raise ValueError("Plan command budget exceeds worker allowance")

def plan_digest(plan,cfg):
    # Bind authorized root/operations and command specifications as well as steps.
    commands={step["command"]:cfg["profiles"][step["command"]] for step in plan["steps"] if step["operation"]=="run_command"}
    return hashlib.sha256(bridge.dump({"plan":plan,"target":cfg["operation_targets"][plan["target"]],"commands":commands}).encode()).hexdigest()

def plan_receipt(name):
    return bridge.SPOOL/"operations"/"results"/("plan-"+name+".json")

def plan_status(doc,cfg):
    plan=cfg.get("plans",{}).get(doc["plan"])
    if plan is None or plan["target"]!=doc["target"]:return {"status":"rejected","reason":"plan_not_enabled"}
    try:r=bridge.bounded_json(plan_receipt(doc["plan"]))
    except FileNotFoundError:return {"status":"failed","reason":"plan_not_run"}
    if r.get("plan_sha256")!=plan_digest(plan,cfg) or r.get("plan")!=doc["plan"] or r.get("target")!=doc["target"]:
        return {"status":"rejected","reason":"plan_changed"}
    fields=("steps_completed","steps_total","verified_steps","repair_steps","started_unix","finished_unix","next_due_unix","failed_operation","plan_sha256","reason")
    return {"status":"completed","plan_state":r["status"],**{k:r[k] for k in fields if k in r}}

def execute_plan(doc,cfg,dest,identity,old=None):
    plan=cfg.get("plans",{}).get(doc["plan"])
    if not bridge.operation_allowed(doc,cfg) or plan is None or plan["target"]!=doc["target"]:
        return {"status":"rejected","reason":"plan_not_enabled"}
    digest=plan_digest(plan,cfg)
    if old and old.get("plan_sha256",digest)!=digest:
        return {"status":"rejected","reason":"plan_changed"}
    steps=plan["steps"]
    completed=0 if old is None else old.get("steps_completed",0)
    inflight=None if old is None else old.get("step_inflight")
    verified=0 if old is None else old.get("verified_steps",0)
    repairs=0 if old is None else old.get("repair_steps",0)
    started=int(time.time()) if old is None else old.get("started_unix",int(time.time()))
    if (any(type(x) is not int for x in (completed,verified,repairs,started)) or not 0<=completed<=len(steps) or not 0<=verified<=completed or not 0<=repairs<=completed
        or (inflight is not None and (type(inflight) is not int or inflight!=completed or completed>=len(steps)))):
        return {"status":"failed","reason":"invalid_checkpoint"}
    def evidence():
        return {"plan_sha256":digest,"steps_completed":completed,"steps_total":len(steps),"verified_steps":verified,"repair_steps":repairs,"started_unix":started}
    if inflight is not None and steps[inflight]["operation"]=="run_command":
        return {**evidence(),"status":"interrupted_unknown_do_not_retry","reason":"interrupted_command","failed_operation":"run_command","finished_unix":int(time.time())}
    # Re-evaluate the plan authorization on every invocation, then persist
    # each step before execution. No command is replayed after uncertain exit.
    for index in range(completed,len(steps)):
        step=plan_step(doc["target"],steps[index])
        store(dest,{**identity,**evidence(),"status":"running","step_inflight":index})
        try:result=execute_operation(step,cfg)
        except Exception:result={"status":"failed","reason":"local_execution_error"}
        if result["status"]!="completed":
            return {**evidence(),**{k:result[k] for k in ("status","reason","exit_code") if k in result},"failed_operation":step["operation"],"finished_unix":int(time.time())}
        if step["operation"]=="verify_directory":verified+=1
        # Count successfully executed repair steps (not the number of changed paths).
        if step["operation"] in ("ensure_directory","repair_directories"):repairs+=1
        completed=index+1
        store(dest,{**identity,**evidence(),"status":"running","step_inflight":None})
    return {**evidence(),"status":"completed","finished_unix":int(time.time())}

def run_due_plan(cfg,now=None):
    now=int(time.time()) if now is None else now
    due=[]
    for name,plan in sorted(cfg.get("plans",{}).items()):
        interval=plan.get("interval_seconds")
        if interval is None:continue
        dest=plan_receipt(name)
        old=bridge.bounded_json(dest) if dest.exists() else None
        identity={"schema":"ashare-periodic-plan-v1","plan":name,"target":plan["target"]}
        if old and (any(old.get(k)!=v for k,v in identity.items()) or old.get("plan_sha256")!=plan_digest(plan,cfg)):
            continue  # configuration drift: do not start/replay changed plan
        if old and old.get("status") not in ("running","completed","failed","timeout","rejected","interrupted_unknown_do_not_retry"):
            continue
        if old and old.get("status")!="running" and type(old.get("next_due_unix")) is not int:continue
        ready=0 if old is None or old["status"]=="running" else old["next_due_unix"]
        if ready<=now:due.append((ready,name,plan,dest,identity,old))
    if not due:return False
    _,name,plan,dest,identity,old=min(due,key=lambda x:(x[0],x[1]))
    doc={"schema":bridge.SCHEMA,"task":"operate","target":plan["target"],"operation":"run_plan","plan":name}
    resume=old if old and old["status"]=="running" else None
    result=execute_plan(doc,cfg,dest,identity,resume)
    finished=int(time.time())
    store(dest,{**identity,"plan_sha256":plan_digest(plan,cfg),**result,"next_due_unix":finished+plan["interval_seconds"]})
    return True

def workflow(req,cfg,dest,identity,old=None):
    doc=req["operation_request"]
    steps=doc["steps"]
    if not bridge.operation_allowed(doc,cfg):
        return {"status":"rejected","reason":"not_enabled"}
    completed=0 if old is None else old.get("steps_completed",0)
    inflight=None if old is None else old.get("step_inflight")
    if type(completed) is not int or not 0<=completed<=len(steps) or (inflight is not None and (type(inflight) is not int or inflight!=completed or completed>=len(steps))):
        raise ValueError("Invalid workflow checkpoint")
    if inflight is not None and steps[inflight]["operation"]=="run_command":
        return {"status":"interrupted_unknown_do_not_retry","reason":"interrupted_command","steps_completed":completed,"steps_total":len(steps)}
    # Replay only bounded, idempotent filesystem steps. Persist before and after each step.
    for index in range(completed,len(steps)):
        store(dest,{**identity,"status":"running","steps_completed":index,"steps_total":len(steps),"step_inflight":index})
        step={**steps[index],"schema":bridge.SCHEMA,"task":"operate","target":doc["target"]}
        result=execute_operation(step,cfg)
        if result["status"]!="completed":
            return {**result,"steps_completed":index,"steps_total":len(steps)}
        store(dest,{**identity,"status":"running","steps_completed":index+1,"steps_total":len(steps),"step_inflight":None})
    return {"status":"completed","steps_completed":len(steps),"steps_total":len(steps)}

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
                    if lane=="operations" and req["operation_request"]["operation"]=="workflow":
                        result=workflow(req,cfg,dest,identity,old)
                        store(dest,{**identity,**result})
                    elif lane=="operations" and req["operation_request"]["operation"]=="run_plan":
                        result=execute_plan(req["operation_request"],cfg,dest,identity,old)
                        store(dest,{**identity,**result})
                    else:store(dest,{**identity,"status":"interrupted_unknown_do_not_retry"})
                    return
                if old["status"] not in ("completed","failed","timeout","rejected","interrupted_unknown_do_not_retry"):
                    raise ValueError("Unknown worker receipt status")
                continue
            store(dest,{**identity,"status":"running"})
            try:
                if lane=="operations" and req["operation_request"]["operation"]=="workflow":result=workflow(req,cfg,dest,identity)
                elif lane=="operations" and req["operation_request"]["operation"]=="run_plan":result=execute_plan(req["operation_request"],cfg,dest,identity)
                elif lane=="operations":result=execute_operation(req["operation_request"],cfg)
                else:result=executor(req["profile"],cfg["profiles"].get(req["profile"]),lane,credential)
            except Exception:result={"status":"failed"}
            store(dest,{**identity,**result})
            return
        if lane=="operations":run_due_plan(cfg)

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
