"""One-shot private GitHub task bridge. No remote shell, Docker or MCP endpoint.

Run as a dedicated non-root Linux user with a locally installed immutable
profile configuration. GitHub issues carry exact JSON requests; only pinned
numeric actor/repository identities are accepted. Results never contain
subprocess output, paths, environment variables, hostnames or credentials.
"""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import math
import time
import subprocess
import sys
import urllib.request
import urllib.error

TITLE="VPS CONTROL v1"
SCHEMA="ashare-vps-control-v1"
PROFILE=re.compile(r"[a-z][a-z0-9_-]{0,39}\Z")
REPO=re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
MAX_RESPONSE=2_000_000
TTL=900
PIPELINE_CHILD_BASE=10**30
PIPELINE_MAX_STEPS=8
VERSION=11  # BR04: durable cross-lane profile pipelines
PROFILE_LANES={"research","collection"}
LANES=PROFILE_LANES|{"operations"}
SPOOL=Path("/var/lib/ashare-control-spool")
READ_TASKS={"inspect","capabilities","data_inventory","backtest_status","task_status","task_logs","docker_status","deployment_status","maintenance_status"}
REPORT_KINDS={"preflight","signals","portfolio","walk","progress","containers","deployment","maintenance","runtime","security_audit","reference_capture","dividend_capture","h1_reconcile","fin24_status"}
INVENTORY_KINDS={"market","security","dividend","reference"}
MAX_REPORT_BYTES=4*1024*1024
MAX_ENTRIES=20000

def dump(doc):
    return json.dumps(doc,sort_keys=True,separators=(",",":"),allow_nan=False)

def strict_json(text):
    def pairs(items):
        d={}
        for k,v in items:
            if k in d:raise ValueError("Duplicate JSON key")
            d[k]=v
        return d
    return json.loads(text,object_pairs_hook=pairs)

def trusted_file(path, executable=False):
    """Require root-owned, non-symlink and non-group/world-writable path chain."""
    p=Path(path)
    if not p.is_absolute() or p.resolve()!=p:raise ValueError("Untrusted local path")
    for x in (p,*p.parents):
        st=x.stat()
        if st.st_uid!=0 or st.st_mode & 0o022:raise ValueError("Local path must be root-owned and immutable to service")
    if not p.is_file() or (executable and not p.stat().st_mode & 0o111):
        raise ValueError("Invalid trusted local file")
    return p

def config(path):
    doc=strict_json(trusted_file(path).read_text())
    required={"repository","repository_id","actor_ids","profiles"}
    if not required<=set(doc) or set(doc)-required-{"inventory","reports","async_profiles","inspect_targets","operation_targets","pipelines"}:
        raise ValueError("Invalid config fields")
    if (not REPO.fullmatch(doc["repository"]) or type(doc["repository_id"]) is not int or doc["repository_id"]<=0
        or not isinstance(doc["actor_ids"],list) or not doc["actor_ids"]
        or any(type(x) is not int or x<=0 for x in doc["actor_ids"])):
        raise ValueError("Invalid pinned identities")
    for name,p in doc["profiles"].items():
        if (not PROFILE.fullmatch(name) or set(p)!={"script","timeout_seconds"} or
            type(p["timeout_seconds"]) is not int or not 1<=p["timeout_seconds"]<=7200):
            raise ValueError("Invalid local profile")
        script=trusted_file(p["script"],True)
        if not script.is_relative_to(Path("/opt/ashare-control/profiles")):
            raise ValueError("Profile outside trusted directory")
    async_profiles=doc.get("async_profiles",{})
    if not isinstance(async_profiles,dict) or len(async_profiles)>16 or any(not PROFILE.fullmatch(k) or v not in PROFILE_LANES or k in doc["profiles"] for k,v in async_profiles.items()):
        raise ValueError("Invalid asynchronous profile mapping")
    for name,root in doc.get("inventory",{}).items():
        if name not in INVENTORY_KINDS:raise ValueError("Invalid inventory alias")
        local_path(root)
    for name,spec in doc.get("reports",{}).items():
        if not PROFILE.fullmatch(name) or set(spec)!={"kind","file"} or spec["kind"] not in REPORT_KINDS:
            raise ValueError("Invalid report alias")
        local_path(spec["file"])
    if len(doc.get("reports",{}))>32:raise ValueError("Too many report aliases")
    validate_inspect_targets(doc.get("inspect_targets",{}))
    validate_operation_targets(doc.get("operation_targets",{}))
    validate_pipelines(doc)
    return doc

def validate_pipelines(cfg):
    plans=cfg.get("pipelines",{})
    if not isinstance(plans,dict) or len(plans)>8:raise ValueError("Invalid pipeline config")
    for name,steps in plans.items():
        if not isinstance(name,str) or not PROFILE.fullmatch(name) or not isinstance(steps,list) or not 1<=len(steps)<=PIPELINE_MAX_STEPS:
            raise ValueError("Invalid pipeline definition")
        if any(not isinstance(p,str) or p not in cfg.get("async_profiles",{}) for p in steps):
            raise ValueError("Pipeline requires locally approved asynchronous profiles")
        if len(set(steps))!=len(steps):raise ValueError("Duplicate pipeline profile")

def pipeline_spec(cfg,name):
    steps=cfg.get("pipelines",{}).get(name)
    if steps is None:return None
    validate_pipelines(cfg)
    return [{"profile":p,"lane":cfg["async_profiles"][p]} for p in steps]

def pipeline_digest(spec):
    return hashlib.sha256(dump(spec).encode()).hexdigest()

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError("GitHub redirect refused")

class GitHub:
    def __init__(self,token,repo):
        if not token or not REPO.fullmatch(repo):raise ValueError("Invalid credentials/repo")
        self.token=token;self.repo=repo
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def call(self,path,method="GET",body=None):
        url="https://api.github.com/repos/"+self.repo+path
        req=urllib.request.Request(url,method=method,
            data=dump(body).encode() if body is not None else None,
            headers={"Authorization":"Bearer "+self.token,"Accept":"application/vnd.github+json",
                     "X-GitHub-Api-Version":"2022-11-28","User-Agent":"ashare-vps-control-v1",
                     "Content-Type":"application/json"})
        with self.opener.open(req,timeout=20) as r:
            data=r.read(MAX_RESPONSE+1)
            if len(data)>MAX_RESPONSE:raise ValueError("GitHub response too large")
            return strict_json(data)
    def verify_repo(self,expected):
        r=self.call("")
        if r.get("private") is not True or r.get("visibility")!="private" or r.get("id")!=expected:
            raise ValueError("Dedicated private repository identity required")
        if r.get("archived") or not r.get("has_issues"):raise ValueError("Repository unavailable")
    def issues(self):
        return self.call("/issues?state=open&sort=created&direction=desc&per_page=100")
    def report(self,n,doc):
        return self.call(f"/issues/{n}/comments","POST",{"body":"VPS RESULT v1\n\n"+dump(doc)})
    def close(self,n):
        self.call(f"/issues/{n}","PATCH",{"state":"closed"})

def parse_request(issue,actors,now):
    if (issue.get("title")!=TITLE or issue.get("state")!="open" or "pull_request" in issue
        or issue.get("user",{}).get("id") not in actors or issue.get("user",{}).get("type")!="User"):
        return None
    n=issue.get("number");iid=issue.get("id")
    if type(n) is not int or n<=0 or type(iid) is not int or not 0<iid<PIPELINE_CHILD_BASE:return None
    try:
        created=datetime.fromisoformat(issue["created_at"].replace("Z","+00:00"))
        age=(now-created).total_seconds()
        if not 0<=age<=TTL:return None
        body=issue["body"]
        if not isinstance(body,str) or len(body)>1000:return None
        doc=strict_json(body)
        if not isinstance(doc,dict) or doc.get("schema")!=SCHEMA:return None
        if doc.get("task")=="status" and set(doc)=={"schema","task"}:pass
        elif doc.get("task") in ("capabilities","data_inventory","task_status") and set(doc)=={"schema","task"}:pass
        elif doc.get("task") in ("backtest_status","task_logs","docker_status","deployment_status","maintenance_status") and set(doc)=={"schema","task","report"}:
            if not isinstance(doc["report"],str) or not PROFILE.fullmatch(doc["report"]):return None
        elif doc.get("task")=="operate":
            validate_operation(doc)
        elif doc.get("task")=="inspect" and set(doc)=={"schema","task","target","operation","relative"}:
            if not isinstance(doc["target"],str) or not PROFILE.fullmatch(doc["target"]):return None
            if doc["operation"] not in ("stat","list","log_summary"):return None
            inspect_relative(doc["relative"])
            if doc["operation"]=="log_summary" and not doc["relative"]:return None
        elif doc.get("task")=="run_pipeline" and set(doc)=={"schema","task","pipeline"}:
            if not isinstance(doc["pipeline"],str) or not PROFILE.fullmatch(doc["pipeline"]):return None
        elif doc.get("task")=="run_profile" and set(doc)=={"schema","task","profile"}:
            if not isinstance(doc["profile"],str) or not PROFILE.fullmatch(doc["profile"]):return None
        else:return None
        return n,iid,doc,hashlib.sha256(dump(doc).encode()).hexdigest()
    except (ValueError,TypeError,KeyError,AttributeError):
        return None

def status():
    info={}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key,_,value=line.partition(":")
        if key in ("MemTotal","MemAvailable"):info[key]=int(value.split()[0])
    disk=shutil.disk_usage("/opt/ashare") if Path("/opt/ashare").is_dir() else shutil.disk_usage("/")
    return {"cpu_count":os.cpu_count(),"load_average_1m":round(os.getloadavg()[0],2),
            "memory_total_mib":info["MemTotal"]//1024,"memory_available_mib":info["MemAvailable"]//1024,
            "disk_total_gib":round(disk.total/2**30,2),"disk_free_gib":round(disk.free/2**30,2)}

def local_path(value):
    p=Path(value)
    if not p.is_absolute() or ".." in p.parts:
        raise ValueError("Invalid configured absolute path")
    # Paths are chosen only by local admin, not a remote request.
    return p

def open_local(path,directory=False):
    """Open every path component without following symlinks; no FIFO/device reads."""
    p=local_path(path)
    fd=os.open("/",os.O_RDONLY|os.O_DIRECTORY)
    try:
        for i,name in enumerate(p.parts[1:]):
            last=i==len(p.parts)-2
            # Ancestors require traversal (x), not directory-listing (r).
            # O_PATH + O_DIRECTORY + O_NOFOLLOW preserves symlink refusal.
            flags=(os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW) if not last else (os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            if last and directory:flags|=os.O_DIRECTORY
            child=os.open(name,flags,dir_fd=fd)
            os.close(fd);fd=child
        st=os.fstat(fd)
        if directory and not stat.S_ISDIR(st.st_mode):raise ValueError("Not directory")
        if not directory and not stat.S_ISREG(st.st_mode):raise ValueError("Not regular file")
        return fd
    except BaseException:
        os.close(fd);raise

# BR04-A1: structured equivalents of stat, ls and bounded log triage.
# No shell, arbitrary subprocess, raw file content, credentials or mutation.
INSPECT_ROOTS=(Path("/var/lib/ashare-research-work"),Path("/opt/ashare/backtest"))
INSPECT_OPS={"stat","list","log_summary"}
INSPECT_COMPONENT=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
INSPECT_SIGNATURES={
    "permission_denied":r"permission denied|permissionerror",
    "missing_file":r"no such file or directory|filenotfounderror",
    "missing_dependency":r"modulenotfounderror|importerror",
    "out_of_memory":r"out of memory|memoryerror|oom.kill",
    "timeout":r"timed out|timeouterror|timeout expired",
    "rate_limit":r"rate limit|too many requests|http 429",
    "disk_full":r"no space left on device|disk full",
    "database_locked":r"database is locked|deadlock detected",
    "traceback":r"traceback \(most recent call last\)",
    "assertion":r"assertionerror",
    "validation":r"valueerror|validationerror",
    "subprocess_failed":r"calledprocesserror|non.zero exit status",
}

def inspect_relative(value):
    if not isinstance(value,str) or len(value)>512:raise ValueError("Invalid relative path")
    if value=="":return ()
    parts=value.split("/")
    if len(parts)>8 or any(not INSPECT_COMPONENT.fullmatch(x) for x in parts):
        raise ValueError("Invalid relative path")
    return tuple(parts)

def validate_inspect_targets(targets):
    if not isinstance(targets,dict) or len(targets)>16:raise ValueError("Invalid inspect targets")
    for alias,spec in targets.items():
        if not isinstance(alias,str) or not PROFILE.fullmatch(alias) or not isinstance(spec,dict) or set(spec)!={"root","operations"}:
            raise ValueError("Invalid inspect target")
        root=local_path(spec["root"])
        if not any(root.is_relative_to(base) for base in INSPECT_ROOTS):
            raise ValueError("Inspect root outside permitted research directories")
        ops=spec["operations"]
        if not isinstance(ops,list) or not ops or any(not isinstance(x,str) or x not in INSPECT_OPS for x in ops) or len(set(ops))!=len(ops):
            raise ValueError("Invalid inspect operations")

def inspect_request(doc,cfg):
    spec=cfg.get("inspect_targets",{}).get(doc["target"])
    op=doc["operation"]
    if not spec or op not in spec["operations"]:
        return {"status":"rejected","reason":"inspect_not_locally_enabled"}
    path=local_path(spec["root"]).joinpath(*inspect_relative(doc["relative"]))
    try:
        if op=="stat":
            try:fd=open_local(path,True);kind="directory"
            except NotADirectoryError:fd=open_local(path);kind="file"
            try:
                st=os.fstat(fd)
                data={"type":kind,"size_bytes":st.st_size,"mode":format(stat.S_IMODE(st.st_mode),"04o"),
                      "modified_unix":int(st.st_mtime)}
            finally:os.close(fd)
        elif op=="list":
            fd=open_local(path,True)
            try:
                names=[];scanned=0;truncated=False
                with os.scandir(fd) as scan:
                    for e in scan:
                        scanned+=1
                        if scanned>100:truncated=True;break
                        if not INSPECT_COMPONENT.fullmatch(e.name):continue
                        if e.is_dir(follow_symlinks=False):kind="directory"
                        elif e.is_file(follow_symlinks=False):kind="file"
                        else:continue
                        names.append({"name":e.name,"type":kind})
                data={"entries":sorted(names,key=lambda e:e["name"]),"truncated":truncated}
            finally:os.close(fd)
        elif op=="log_summary":
            if path.suffix.lower() not in (".log",".txt",".err",".out"):
                return {"status":"rejected","reason":"unsupported_log_suffix"}
            fd=open_local(path)
            with os.fdopen(fd,"rb") as log:
                size=os.fstat(log.fileno()).st_size
                log.seek(max(0,size-65536))
                raw=log.read(65536)
            counts={k:0 for k in INSPECT_SIGNATURES}
            last=None
            for line in raw.decode("utf-8",errors="replace").splitlines():
                for k,pattern in INSPECT_SIGNATURES.items():
                    if re.search(pattern,line,re.IGNORECASE):
                        counts[k]+=1;last=k
            data={"bytes_examined":len(raw),"tail_only":size>65536,
                  "signatures":{k:v for k,v in counts.items() if v},"last_signature":last,
                  "raw_content_returned":False}
        else:return {"status":"rejected","reason":"unsupported_operation"}
        return {"status":"completed","operation":op,"target":doc["target"],"inspection":data}
    except FileNotFoundError:return {"status":"unavailable","reason":"not_found"}
    except PermissionError:return {"status":"unavailable","reason":"permission_denied"}
    except (OSError,ValueError):return {"status":"unavailable","reason":"unsafe_or_unreadable_path"}

OPERATION_NAMES={"mkdir","ensure_directory_mode","ensure_directory","hash_file","log_summary","write_note","run_command","workflow","stat","list","repair_directories","verify_directory","run_plan","plan_status"}
PLAN_OPS={"stat","list","log_summary","hash_file","ensure_directory","repair_directories","verify_directory","run_command"}
PERIODIC_PLAN_OPS=PLAN_OPS-{"run_command"}
DIR_OPERATIONS={"mkdir","ensure_directory_mode","ensure_directory"}
OPERATION_ROOT=Path("/var/lib/ashare-research-work")
OPERATION_MODES={"0700":0o700,"0750":0o750}

def validate_operation(doc, nested=False):
    base={"schema","task","target","operation"}
    if not isinstance(doc,dict) or not base<=set(doc):
        raise ValueError("Invalid operation request fields")
    if doc["schema"]!=SCHEMA or doc["task"] not in ("operate","inspect"):
        raise ValueError("Invalid operation protocol")
    if not isinstance(doc["target"],str) or not PROFILE.fullmatch(doc["target"]):
        raise ValueError("Invalid target")
    op=doc["operation"]
    if not isinstance(op,str) or op not in OPERATION_NAMES:
        raise ValueError("Invalid operation")
    if doc["task"]=="inspect" and op not in INSPECT_OPS:raise ValueError("Invalid inspect operation")
    if op in ("run_plan","plan_status"):
        if nested or set(doc)!=base|{"plan"} or not isinstance(doc["plan"],str) or not PROFILE.fullmatch(doc["plan"]):raise ValueError("Invalid plan alias")
        return
    if op=="repair_directories":
        if set(doc)!=base|{"directories"} or not isinstance(doc["directories"],list) or not 1<=len(doc["directories"])<=8:
            raise ValueError("Invalid repair directory plan")
        seen=set()
        for item in doc["directories"]:
            if not isinstance(item,dict) or set(item)!={"relative","mode"}:raise ValueError("Invalid repair directory")
            validate_operation({**item,"schema":SCHEMA,"task":"operate","target":doc["target"],"operation":"ensure_directory"},True)
            if item["relative"] in seen:raise ValueError("Duplicate repair path")
            seen.add(item["relative"])
        return
    if op=="workflow":
        if nested or set(doc)!=base|{"steps"} or not isinstance(doc["steps"],list) or not 1<=len(doc["steps"])<=5:
            raise ValueError("Invalid workflow")
        for step in doc["steps"]:
            if not isinstance(step,dict) or set(step)&{"schema","task","target"}:
                raise ValueError("Invalid workflow step")
            validate_operation({**step,"schema":SCHEMA,"task":"operate","target":doc["target"]},True)
        return
    extras={"relative","mode"} if op in DIR_OPERATIONS|{"verify_directory"} else {"command"} if op=="run_command" else {"relative","text"} if op=="write_note" else {"relative"}
    if set(doc)!=base|extras:raise ValueError("Invalid operation fields")
    if op=="run_command":
        if not isinstance(doc["command"],str) or not PROFILE.fullmatch(doc["command"]):
            raise ValueError("Invalid command alias")
        return
    if not inspect_relative(doc["relative"]) and op not in ("stat","list"):
        raise ValueError("Operation must not change target root")
    if op in DIR_OPERATIONS|{"verify_directory"} and (not isinstance(doc["mode"],str) or doc["mode"] not in OPERATION_MODES):
        raise ValueError("Invalid mode")
    if op=="write_note":
        if not doc["relative"].endswith(".note.txt") or not isinstance(doc["text"],str) or len(doc["text"].encode())>512 or any(ord(c)<32 and c not in "\n\t" for c in doc["text"]):
            raise ValueError("Only small plain-text notes allowed")

def validate_operation_targets(targets):
    if not isinstance(targets,dict) or len(targets)>16:
        raise ValueError("Invalid operation targets")
    for alias,spec in targets.items():
        if not isinstance(alias,str) or not PROFILE.fullmatch(alias) or not isinstance(spec,dict) or not {"root","operations"}<=set(spec) or set(spec)-{"root","operations","commands","plans"}:
            raise ValueError("Invalid operation target")
        root=local_path(spec["root"])
        if root==OPERATION_ROOT or not root.is_relative_to(OPERATION_ROOT):
            raise ValueError("Operation requires explicit research subtree")
        ops=spec["operations"]
        if not isinstance(ops,list) or not ops or any(not isinstance(x,str) or x not in OPERATION_NAMES for x in ops) or len(set(ops))!=len(ops):
            raise ValueError("Invalid target operations")
        commands=spec.get("commands",[])
        if not isinstance(commands,list) or len(commands)>16 or any(not isinstance(x,str) or not PROFILE.fullmatch(x) for x in commands) or len(set(commands))!=len(commands):
            raise ValueError("Invalid command aliases")
        if ("run_command" in ops)!=bool(commands):raise ValueError("Commands require explicit aliases")
        plans=spec.get("plans",[])
        if not isinstance(plans,list) or len(plans)>16 or any(not isinstance(x,str) or not PROFILE.fullmatch(x) for x in plans) or len(set(plans))!=len(plans):raise ValueError("Invalid plan aliases")
        if bool({"run_plan","plan_status"}&set(ops))!=bool(plans):raise ValueError("Plans require explicit aliases")

def operation_allowed(doc,cfg):
    validate_operation(doc)
    spec=cfg.get("operation_targets",{}).get(doc["target"])
    if not spec or doc["operation"] not in spec["operations"]:return False
    if doc["operation"] in ("run_plan","plan_status"):return doc["plan"] in spec.get("plans",[])
    if doc["operation"]=="repair_directories":return "ensure_directory" in spec["operations"]
    if doc["operation"]=="workflow":
        return all(operation_allowed({**step,"schema":SCHEMA,"task":"operate","target":doc["target"]},cfg) for step in doc["steps"])
    if doc["operation"]=="run_command":return doc["command"] in spec.get("commands",[])
    return True

def owner_inspection(doc,cfg):
    if doc["task"]!="inspect":return False
    spec=cfg.get("inspect_targets",{}).get(doc["target"])
    owner=cfg.get("operation_targets",{}).get(doc["target"])
    return bool(spec and owner and spec["root"]==owner["root"] and doc["operation"] in spec["operations"] and operation_allowed(doc,cfg))

def bounded_json(path):
    fd=open_local(path)
    with os.fdopen(fd,"rb") as f:
        if os.fstat(f.fileno()).st_size>MAX_REPORT_BYTES:raise ValueError("Report too large")
        data=f.read(MAX_REPORT_BYTES+1)
    if len(data)>MAX_REPORT_BYTES:raise ValueError("Report too large")
    doc=strict_json(data)
    if not isinstance(doc,dict):raise ValueError("Report must be object")
    return doc

def entries(path):
    fd=open_local(path,True)
    try:
        with os.scandir(fd) as scan:
            for i,e in enumerate(scan):
                if i>=MAX_ENTRIES:raise ValueError("Inventory directory cap")
                yield e.name,e.is_dir(follow_symlinks=False),e.is_file(follow_symlinks=False)
    finally:os.close(fd)

def inventory(kind,root):
    root=local_path(root);months=set();days=set();years=set();seen=0
    if kind=="reference":
        count=0
        for name,is_dir,is_file in entries(root):
            if is_file and re.fullmatch(r"(calendar-(SSE|SZSE)|index-000(300|905|852)\.SH)-\d{4}-\d{2}-\d{2}-\d{4}-\d{2}-\d{2}\.manifest\.json",name):
                count+=1
        return {"receipt_files":count,"verification":"presence_only"}
    for y,is_dir,_ in entries(root):
        if not is_dir or not re.fullmatch(r"year=20\d{2}",y):continue
        for m,is_dir,_ in entries(root/y):
            if not is_dir or not re.fullmatch(r"month=(0[1-9]|1[0-2])",m):continue
            for n,is_dir,is_file in entries(root/y/m):
                seen+=1
                if seen>MAX_ENTRIES:raise ValueError("Inventory entry cap")
                if is_file and n=="manifest.json":
                    months.add(y[-4:]+"-"+m[-2:]);years.add(y[-4:])
                elif is_dir and re.fullmatch(r"day=20\d{6}",n) and n[4:10]==y[-4:]+m[-2:]:
                    try:
                        d=datetime.strptime(n[4:],"%Y%m%d").date()
                    except ValueError:continue
                    if any(name=="manifest.json" and file for name,_,file in entries(root/y/m/n)):
                        days.add(d.isoformat());years.add(y[-4:])
    return {"monthly_receipts":len(months),"daily_receipts":len(days),
            "by_year":{y:{"monthly_receipts":sum(m.startswith(y+"-") for m in months),
                          "daily_receipts":sum(d.startswith(y+"-") for d in days)} for y in sorted(years)},
            "years":sorted(years),"first_month":min(months) if months else None,
            "last_month":max(months) if months else None,
            "first_day":min(days) if days else None,"last_day":max(days) if days else None,
            "verification":"presence_only"}

def number(v):
    return v if type(v) in (int,float) and math.isfinite(v) and abs(v)<=1e16 else None

def numeric(doc,fields):
    return {k:number(doc[k]) for k in fields if k in doc and number(doc[k]) is not None}

def clean_report(kind,doc):
    # Strict field allowlist: never copy messages, paths, source metadata,
    # environment variables, securities, trades, logs or arbitrary strings.
    out={"kind":kind,"formal_backtest_ready":False}
    if kind=="preflight":
        if doc.get("status")!="BT05_PREFLIGHT_RESEARCH_ONLY":raise ValueError("Unexpected preflight status")
        out["research_preflight_pass"]=doc.get("research_preflight_pass") is True
        names=("calendar","market_security","dividend_capture","actions","benchmark")
        allowed=("sessions","execution_sessions","partitions","mainboard_rows","provisional_evidence_rows",
                 "missing_factors","verified_sessions","raw_rows","empty_responses","supported","blocked")
        checks=doc.get("checks",{})
        out["checks"]={k:{"ok":checks[k].get("ok") is True,**numeric(checks[k],allowed)}
                       for k in names if isinstance(checks.get(k),dict)}
        out["blockers"]=[k for k in names if k in doc.get("blockers",[])]
        out["resources"]=numeric(doc.get("resource_observation",{}),("elapsed_seconds","process_peak_rss_kib","scratch_free_bytes"))
    elif kind=="signals":
        if doc.get("status")!="BT04_RESEARCH_ONLY_NOT_CERTIFIED":raise ValueError("Unexpected signal status")
        out.update(numeric(doc,("rows","shards_completed")))
        out["signal_counts"]=numeric(doc.get("signal_counts",{}),("ma_trend_research_v0","oversold_reversion_v0"))
    elif kind=="portfolio":
        if doc.get("status")!="BT05_ENGINEERING_ONLY_NOT_CERTIFIED":raise ValueError("Unexpected portfolio status")
        out.update(numeric(doc,("sessions","rows_seen_including_warmup")))
        out["results"]={}
        fields=("total_return","annualized_return","max_drawdown","closed_trades","win_rate","profit_factor",
                "sharpe_zero_rf","completed_sessions","fees_paid","traded_notional","open_positions","stale_mark_count",
                "blocked_buys","blocked_sell_attempts","dividend_receivable","corporate_actions","net_dividends_recognized","net_dividends_paid","benchmark_return","excess_return_difference","benchmark_max_drawdown")
        for name in ("ma_trend_research_v0","oversold_reversion_v0"):
            x=doc.get("results",{}).get(name)
            if isinstance(x,dict):out["results"][name]=numeric(x.get("metrics",{}),fields)
    elif kind=="walk":
        if doc.get("status")!="BT05_WALK_FORWARD_ENGINEERING_ONLY":raise ValueError("Unexpected walk status")
        out["aggregate"]={k:numeric(v,("total_folds","selected_folds","unselected_folds","positive_excess_folds","mean_fold_excess_return"))
            for k,v in doc.get("aggregate",{}).items() if k in ("ma_trend_research_v0","oversold_reversion_v0") and isinstance(v,dict)}
    elif kind=="h1_reconcile":
        if doc.get("status")!="BT05_H1_RECONCILE_V1":raise ValueError("Invalid H1 reconcile report")
        out.update(numeric(doc,("factor_changes","implemented_rows","candidate","blocked","cash_only","cash_bonus_same_day","other")))
    elif kind=="progress":
        if doc.get("status") not in ("running","completed","failed","blocked","timeout"):raise ValueError("Unknown progress")
        out["state"]=doc["status"]
        if doc.get("stage") in ("reference","dividend","preflight","signals","portfolio","walk","reconcile"):out["stage"]=doc["stage"]
        out.update(numeric(doc,("completed","total","elapsed_seconds","exit_code","peak_rss_kib")))
    elif kind=="dividend_capture":
        if doc.get("status")!="BT05_DIVIDEND_CAPTURE_V1" or doc.get("state") not in ("running","partial","failed","capture_complete","budget_exhausted"):
            raise ValueError("Invalid dividend capture")
        out["state"]=doc["state"]
        out.update(numeric(doc,("expected_sessions","verified_sessions","rows","empty_responses","new_requests")))
    elif kind=="reference_capture":
        if doc.get("status")!="BT05_REFERENCE_CAPTURE_V1" or doc.get("state") not in ("running","partial","failed","candidate_ready"):
            raise ValueError("Invalid reference capture")
        out["state"]=doc["state"]
        out.update(numeric(doc,("expected_slices","verified_slices","new_requests")))
    elif kind=="security_audit":
        if doc.get("status")!="BT03_SECURITY_AUDIT_V1" or doc.get("state") not in ("running","completed","failed"):
            raise ValueError("Invalid security audit")
        counts=("checked_partitions","verified_partitions","failed_partitions","missing_partitions")
        out["state"]=doc["state"]
        out.update(numeric(doc,counts+("expected_partitions","elapsed_seconds")))
        fields=counts+("market_rows","security_rows","mainboard_rows","provisional_eligible_rows",
                 "st_unresolved_rows","st_unknown_rows","listing_anomaly_rows","invalid_factor_rows",
                 "invalid_limit_rows","duplicate_keys","key_mismatch_rows","invalid_evidence_rows")
        out["years"]={str(y):numeric(doc["years"][str(y)],fields) for y in range(2020,2026)}
    elif kind=="maintenance":
        if doc.get("status")!="BT03_LOCAL_MAINTENANCE_V1":raise ValueError("Unexpected maintenance report")
        if doc.get("state") not in ("running","completed","failed","no_pending_batch"):raise ValueError("Invalid maintenance state")
        out["state"]=doc["state"];out.update(numeric(doc,("completed_batches","total_batches","exit_code","elapsed_seconds","year","month")))
        if doc.get("stage") in ("market","security","incremental"):out["stage"]=doc["stage"]
    elif kind=="runtime":
        if doc.get("status")!="LOCAL_RESEARCH_RUNTIME_V1":raise ValueError("Unexpected runtime report")
        if doc.get("slot") not in ("baseline","candidate"):raise ValueError("Invalid runtime slot")
        out["slot"]=doc["slot"]
        rev=doc.get("revision")
        if isinstance(rev,str) and re.fullmatch(r"[0-9a-f]{40}",rev):out["revision"]=rev
    elif kind=="containers":
        if doc.get("status")!="LOCAL_DOCKER_SNAPSHOT_V1":raise ValueError("Unexpected docker snapshot")
        out["containers"]={}
        for k,v in doc.get("containers",{}).items():
            if k in ("web","worker","postgres","redis","backtest") and v in ("running","exited","created","restarting","paused","dead","not_found","unknown"):
                out["containers"][k]=v
        out.update(numeric(doc,("captured_unix",)))
    elif kind=="fin24_status":
        if doc.get("status")!="LOCAL_FIN24_STATUS_V1":raise ValueError("Unexpected FIN24 status")
        if doc.get("state") not in ("observed","unavailable"):raise ValueError("Invalid FIN24 state")
        out["state"]=doc["state"]
        for k in ("timer_active","review_block","apply_requested"):
            if type(doc.get(k)) is bool:out[k]=doc[k]
        for k in ("active_day","scan_day","active_asof"):
            v=doc.get(k)
            if isinstance(v,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}",v):
                if datetime.fromisoformat(v).date().isoformat()==v:out[k]=v
        v=doc.get("snapshot_id")
        if isinstance(v,str) and re.fullmatch(r"[a-f0-9]{64}",v):out["snapshot_id"]=v
        for k,allowed in {
            "last_status":("ALREADY_CURRENT","APPLIED","REHEARSAL_ROLLED_BACK","FINANCIAL_REVIEW_REQUIRED","unknown"),
            "service_state":("inactive","active","activating","deactivating","failed","unknown"),
            "service_result":("success","exit-code","timeout","signal","resources","unknown"),
        }.items():
            if doc.get(k) in allowed:out[k]=doc[k]
        out.update(numeric(doc,("captured_unix","last_result_unix","service_exit_code")))
    elif kind=="deployment":
        if doc.get("status")!="LOCAL_DEPLOYMENT_SNAPSHOT_V1":raise ValueError("Unexpected deployment snapshot")
        if doc.get("state") not in ("unknown","healthy","unhealthy","pending"):raise ValueError("Invalid deployment state")
        out["state"]=doc["state"];out.update(numeric(doc,("captured_unix",)))
        rev=doc.get("revision")
        if isinstance(rev,str) and re.fullmatch(r"[0-9a-f]{40}",rev):out["revision"]=rev
    else:raise ValueError("Unknown report kind")
    return out

def diagnostics(doc,cfg,state):
    task=doc["task"]
    if task=="inspect":return inspect_request(doc,cfg)
    if task=="capabilities":
        return {**({"pipelines":sorted(cfg["pipelines"])} if cfg.get("pipelines") else {}),**({"plan_targets":{k:v["plans"] for k,v in cfg.get("operation_targets",{}).items() if v.get("plans")}}),**({"operation_targets":{k:v["operations"] for k,v in cfg["operation_targets"].items()}} if cfg.get("operation_targets") else {}),**({"inspect_targets":{k:v["operations"] for k,v in cfg["inspect_targets"].items()}} if cfg.get("inspect_targets") else {}),"status":"completed","bridge_version":VERSION,"inventory":sorted(cfg.get("inventory",{})),
                "reports":{k:v["kind"] for k,v in cfg.get("reports",{}).items()},
                "profiles":sorted(cfg["profiles"]),"async_profiles":cfg.get("async_profiles",{}),"async_execution":bool(cfg.get("async_profiles")),"raw_logs":False,"remote_shell":False}
    if task=="data_inventory":
        result={}
        for kind,root in sorted(cfg.get("inventory",{}).items()):
            try:result[kind]={"state":"readable",**inventory(kind,root)}
            except FileNotFoundError:result[kind]={"state":"missing"}
            except PermissionError:result[kind]={"state":"permission_denied"}
            except (OSError,ValueError):result[kind]={"state":"invalid_or_capped"}
        return {"status":"completed","inventory":result,"verification":"presence_only_not_data_audit"}
    if task=="task_status":
        result=[]
        for p in sorted(state.glob("issue-*.json"),key=lambda p:p.stat().st_mtime,reverse=True)[:20]:
            item=bounded_json(p)
            if item.get("repository_id")!=cfg["repository_id"]:continue
            previous=item.get("result") or {}
            value=previous.get("status")
            if item.get("delivery")=="running":continue
            if item.get("delivery")=="queued":
                value=queue_status(item)
            if item.get("delivery")=="pipeline":value="running"
            if value not in ("completed","failed","timeout","rejected","unavailable","interrupted_unknown_do_not_retry","queued","running"):value="unknown"
            result.append({"issue_number":item["issue_number"],"status":value,
                           **numeric(previous,("exit_code","elapsed_seconds"))})
        return {"status":"completed","recent_tasks":result,"running_jobs_observable_while_busy":bool(cfg.get("async_profiles"))}
    spec=cfg.get("reports",{}).get(doc["report"])
    allowed={"backtest_status":{"preflight","signals","portfolio","walk","h1_reconcile"},"task_logs":{"progress"},
             "docker_status":{"containers"},"deployment_status":{"deployment"},
             "maintenance_status":{"maintenance","runtime","security_audit","reference_capture","dividend_capture","fin24_status"}}[task]
    if not spec or spec["kind"] not in allowed:return {"status":"rejected","reason":"report_not_locally_enabled"}
    try:
        snapshot=clean_report(spec["kind"],bounded_json(spec["file"]))
        return {"status":"completed","report":doc["report"],"snapshot":snapshot}
    except FileNotFoundError:return {"status":"unavailable","reason":"report_not_created"}
    except PermissionError:return {"status":"unavailable","reason":"report_not_readable"}
    except (ValueError,TypeError,KeyError,AttributeError,OSError):return {"status":"unavailable","reason":"invalid_or_oversized_report"}

def execute(doc,profiles):
    if doc["task"]=="status":return {"status":"completed","metrics":status()}
    p=profiles.get(doc["profile"])
    if p is None:return {"status":"rejected","reason":"profile_not_locally_enabled"}
    script=trusted_file(p["script"],True)
    # No user-supplied arguments, shell, inherited token, environment, or stdin.
    # Local profile can maintain its own private log. Never post its output.
    started=time.monotonic()
    with subprocess.Popen([str(script)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,cwd="/",env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"},
        start_new_session=True) as proc:
        try:
            code=proc.wait(timeout=p["timeout_seconds"])
            return {"status":"completed" if code==0 else "failed","exit_code":code,"profile":doc["profile"],"elapsed_seconds":round(time.monotonic()-started,3)}
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGKILL);proc.wait()
            return {"status":"timeout","profile":doc["profile"],"elapsed_seconds":round(time.monotonic()-started,3)}

def save(path,doc):
    temp=path.with_suffix(".tmp")
    # State directory is exclusively owned by service. Never trust remote paths.
    if temp.exists() or temp.is_symlink():temp.unlink()
    with temp.open("x",encoding="utf-8") as f:
        f.write(dump(doc));f.flush();os.fsync(f.fileno())
    os.replace(temp,path)
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def spool_path(lane,kind,iid):
    if lane not in LANES or kind not in ("requests","results") or type(iid) is not int or iid<=0:
        raise ValueError("Invalid spool identity")
    return SPOOL/lane/kind/f"issue-{iid}.json"

def publish_queue(old):
    path=spool_path(old["lane"],"requests",old["issue_id"])
    doc={"schema":"ashare-local-job-v1","repository_id":old["repository_id"],"issue_id":old["issue_id"],
         "profile":old["profile"],"request_sha256":old["request_sha256"],"lane":old["lane"]}
    if old["lane"]=="operations":doc["operation_request"]=old["operation_request"]
    if path.exists():
        if bounded_json(path)!=doc:raise ValueError("Queue identity changed")
        return
    # Setgid inbox gives worker read-only group access. Publish last; never
    # overwrite an existing request or recycle an issue identity.
    tmp=path.with_suffix(".tmp")
    if tmp.exists():tmp.unlink()
    with tmp.open("x") as f:
        f.write(dump(doc));f.flush();os.fchmod(f.fileno(),0o640);os.fsync(f.fileno())
    os.link(tmp,path);tmp.unlink()
    fd=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)

def clean_inspection(op,raw):
    if not isinstance(raw,dict):raise ValueError("Invalid inspection evidence")
    if op=="stat":
        if raw.get("type") not in ("directory","file") or not isinstance(raw.get("mode"),str) or not re.fullmatch(r"[0-7]{4}",raw["mode"]):
            raise ValueError("Invalid stat evidence")
        return {"type":raw["type"],"mode":raw["mode"],**numeric(raw,("size_bytes","modified_unix"))}
    if op=="list":
        entries=raw.get("entries")
        if not isinstance(entries,list) or len(entries)>100:raise ValueError("Invalid list evidence")
        out=[]
        for e in entries:
            if not isinstance(e,dict) or not isinstance(e.get("name"),str) or not INSPECT_COMPONENT.fullmatch(e["name"]) or e.get("type") not in ("file","directory"):
                raise ValueError("Invalid list entry")
            out.append({"name":e["name"],"type":e["type"]})
        return {"entries":out,"truncated":raw.get("truncated") is True}
    if op=="log_summary":
        sig=raw.get("signatures",{})
        if not isinstance(sig,dict):raise ValueError("Invalid log evidence")
        last=raw.get("last_signature")
        return {**numeric(raw,("bytes_examined",)),"signatures":numeric(sig,INSPECT_SIGNATURES),"last_signature":last if isinstance(last,str) and last in INSPECT_SIGNATURES else None,"tail_only":raw.get("tail_only") is True,"raw_content_returned":False}
    raise ValueError("Unsupported inspection evidence")

def queue_result(old):
    path=spool_path(old["lane"],"results",old["issue_id"])
    try:doc=bounded_json(path)
    except FileNotFoundError:return None
    for k in ("repository_id","issue_id","profile","request_sha256","lane"):
        if doc.get(k)!=old[k]:raise ValueError("Worker result identity mismatch")
    if old["lane"]=="operations" and doc.get("operation_request")!=old["operation_request"]:raise ValueError("Operation receipt mismatch")
    if doc.get("schema")!="ashare-local-result-v1":raise ValueError("Worker result schema mismatch")
    state=doc.get("status")
    if state not in ("running","completed","failed","timeout","rejected","interrupted_unknown_do_not_retry"):
        raise ValueError("Invalid worker status")
    # Never transfer arbitrary worker output, errors, metadata, paths or secrets.
    result={"status":state,"profile":old["profile"],**numeric(doc,("exit_code","elapsed_seconds"))}
    if old["lane"]=="operations":
        reason=doc.get("reason")
        if reason in ("not_enabled","not_found","permission_denied","unsafe_path","mode_mismatch","not_owner","already_exists","local_execution_error","content_mismatch","oversized","command_not_enabled","interrupted_command","step_failed","plan_not_enabled","plan_changed","plan_not_run","invalid_checkpoint"):result["reason"]=reason
        if state=="completed" and doc.get("changed") in (True,False) and type(doc.get("changed")) is bool:
            result["changed"]=doc["changed"]
        result.update(numeric(doc,("steps_completed","steps_total","attempts","bytes_examined","size_bytes")))
        if isinstance(doc.get("sha256"),str) and re.fullmatch(r"[a-f0-9]{64}",doc["sha256"]):result["sha256"]=doc["sha256"]
        if isinstance(doc.get("signatures"),dict):result["signatures"]=numeric(doc["signatures"],INSPECT_SIGNATURES)
        if isinstance(doc.get("last_signature"),str) and doc["last_signature"] in INSPECT_SIGNATURES:result["last_signature"]=doc["last_signature"]
        if state=="completed" and "inspection" in doc:
            result["inspection"]=clean_inspection(old["operation_request"]["operation"],doc["inspection"])
        result.update(numeric(doc,("directories_checked","directories_changed","verified_steps","repair_steps","started_unix","finished_unix","next_due_unix")))
        if old["operation_request"]["operation"] in ("run_plan","plan_status"):
            result["plan"]=old["operation_request"]["plan"]
            if doc.get("plan_state") in ("running","completed","failed","timeout","rejected","interrupted_unknown_do_not_retry"):result["plan_state"]=doc["plan_state"]
            if doc.get("failed_operation") in PLAN_OPS:result["failed_operation"]=doc["failed_operation"]
            if isinstance(doc.get("plan_sha256"),str) and re.fullmatch(r"[a-f0-9]{64}",doc["plan_sha256"]):result["plan_sha256"]=doc["plan_sha256"]
        result["operation"]=old["operation_request"]["operation"]
        result["target"]=old["operation_request"]["target"]
    if state=="running":return result
    return result

def queue_status(old):
    try:
        result=queue_result(old)
        return result["status"] if result else "queued"
    except (OSError,ValueError,TypeError,KeyError):return "unknown"

def pipeline_child(old,index,step):
    # Reserved numeric namespace, never accepted as a real remote issue ID.
    iid=PIPELINE_CHILD_BASE+old["issue_id"]*16+index
    identity={"parent_issue_id":old["issue_id"],"pipeline_sha256":old["pipeline_sha256"],"index":index,**step}
    return {"repository_id":old["repository_id"],"issue_id":iid,"profile":step["profile"],"lane":step["lane"],"request_sha256":hashlib.sha256(dump(identity).encode()).hexdigest()}

def pipeline_finish(path,old,status,reason=None):
    result={"status":status,"pipeline":old["pipeline"],"pipeline_sha256":old["pipeline_sha256"],"steps_completed":old["pipeline_index"],"steps_total":len(old["pipeline_steps"]),"stages":old["pipeline_history"]}
    if reason:result["reason"]=reason
    old.update(delivery="pending",result=result);save(path,old)

def advance_pipeline(path,old,cfg):
    # The parent checkpoint is committed before publishing any child. Re-poll
    # the same child identity after a crash; never create a replacement job.
    spec=old["pipeline_steps"];idx=old["pipeline_index"];history=old["pipeline_history"]
    if pipeline_digest(spec)!=old["pipeline_sha256"] or type(idx) is not int or not 0<=idx<=len(spec) or len(history)!=idx:
        raise ValueError("Invalid pipeline checkpoint")
    current=pipeline_spec(cfg,old["pipeline"])
    if current!=spec:
        # Keep the lane reserved until any previously published child reaches
        # a terminal receipt. Never publish a new job after authorization drift.
        child=old.get("pipeline_child")
        if child is not None:
            if idx>=len(spec) or child!=pipeline_child(old,idx,spec[idx]):raise ValueError("Pipeline child identity changed")
            request=spool_path(child["lane"],"requests",child["issue_id"])
            if request.exists():
                result=queue_result(child)
                if result is None or result["status"]=="running":return False
        pipeline_finish(path,old,"rejected","pipeline_changed");return True
    if idx==len(spec):
        pipeline_finish(path,old,"completed");return True
    child=pipeline_child(old,idx,spec[idx])
    if old.get("pipeline_child") is None:
        old["pipeline_child"]=child;save(path,old)
        publish_queue(child);return True
    if old["pipeline_child"]!=child:raise ValueError("Pipeline child identity changed")
    publish_queue(child)
    result=queue_result(child)
    if result is None or result["status"]=="running":return False
    stage={"profile":child["profile"],"lane":child["lane"],"status":result["status"],**numeric(result,("exit_code","elapsed_seconds"))}
    if result["status"]!="completed":
        old["pipeline_history"]=history+[stage]
        pipeline_finish(path,old,result["status"],"pipeline_stage_failed");return True
    old.update(pipeline_index=idx+1,pipeline_history=history+[stage],pipeline_child=None)
    save(path,old)
    if idx+1==len(spec):pipeline_finish(path,old,"completed")
    return True

def run(cfg,gh,state,now,executor=execute):
    gh.verify_repo(cfg["repository_id"])
    lock=state/"poll.lock"
    with lock.open("a") as handle:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        active=set()
        # Recover report delivery separately from execution. A crash after
        # starting a task is uncertain, never automatically rerun the task.
        for p in sorted(state.glob("issue-*.json")):
            old=strict_json(p.read_text())
            if old["repository_id"]!=cfg["repository_id"]:raise ValueError("State repository mismatch")
            if old["delivery"]=="closed":continue
            if old["delivery"]=="pipeline":
                if advance_pipeline(p,old,cfg):
                    if old["delivery"]=="pending":deliver(gh,p,old)
                    return
                active.update(LANES);continue
            if old["delivery"]=="queued":
                publish_queue(old)
                result=queue_result(old)
                if result is None or result["status"]=="running":
                    active.add(old['lane']);continue
                old["result"]=result;old["delivery"]="pending";save(p,old)
            if old["delivery"]=="running":
                old["result"]={"status":"interrupted_unknown_do_not_retry"};old["delivery"]="pending";save(p,old)
            deliver(gh,p,old)
            return
        for issue in gh.issues():
            req=parse_request(issue,set(cfg["actor_ids"]),now)
            if req is None:continue
            n,iid,doc,h=req;p=state/f"issue-{iid}.json"
            if p.exists():continue
            if active and doc["task"]=="run_pipeline":continue
            if active and doc["task"]=="run_profile":
                lane=cfg.get("async_profiles",{}).get(doc["profile"])
                if lane is None or lane in active:continue
            if (doc["task"]=="operate" or owner_inspection(doc,cfg)) and "operations" in active:continue
            # Fetch current issue and require exact request match before execution.
            latest=gh.call(f"/issues/{n}")
            if parse_request(latest,set(cfg["actor_ids"]),now)!=req:continue
            old={"repository_id":cfg["repository_id"],"issue_number":n,"issue_id":iid,
                 "request_sha256":h,"delivery":"running","result":None}
            if doc["task"]=="run_pipeline":
                spec=pipeline_spec(cfg,doc["pipeline"])
                if spec is None:
                    old.update(delivery="pending",result={"status":"rejected","reason":"pipeline_not_enabled"});save(p,old);deliver(gh,p,old);return
                old.update(delivery="pipeline",pipeline=doc["pipeline"],pipeline_steps=spec,pipeline_sha256=pipeline_digest(spec),pipeline_index=0,pipeline_history=[],pipeline_child=None)
                save(p,old);advance_pipeline(p,old,cfg);return
            if doc["task"]=="operate" or owner_inspection(doc,cfg):
                if not operation_allowed(doc,cfg):
                    old.update(delivery="pending",result={"status":"rejected","reason":"not_enabled"})
                    save(p,old);deliver(gh,p,old);return
                old.update(delivery="queued",profile="typed-operation",lane="operations",operation_request=doc)
                save(p,old);publish_queue(old);return
            if doc["task"]=="run_profile" and doc["profile"] in cfg.get("async_profiles",{}):
                old.update(delivery="queued",profile=doc["profile"],lane=cfg["async_profiles"][doc["profile"]])
                save(p,old)
                publish_queue(old)
                return
            save(p,old)
            try:
                result=diagnostics(doc,cfg,state) if doc["task"] in READ_TASKS else executor(doc,cfg["profiles"])
            except Exception:result={"status":"failed","reason":"local_execution_error"}
            old["result"]=result;old["delivery"]="pending";save(p,old)
            deliver(gh,p,old)
            return

def deliver(gh,path,old):
    if old["delivery"]=="pending":
        gh.verify_repo(old["repository_id"])
        result={"schema":SCHEMA,"issue_id":old["issue_id"],"request_sha256":old["request_sha256"],**old["result"]}
        gh.report(old["issue_number"],result)
        old["delivery"]="reported";save(path,old)
    if old["delivery"]=="reported":
        gh.verify_repo(old["repository_id"])
        gh.close(old["issue_number"]);old["delivery"]="closed";save(path,old)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",type=Path,required=True);p.add_argument("--state",type=Path,required=True)
    p.add_argument("--credential",type=Path,required=True)
    a=p.parse_args()
    if os.geteuid()==0:p.error("Refuse root execution")
    cfg=config(a.config)
    state=a.state.resolve(strict=True)
    st=state.stat()
    if not state.is_dir() or st.st_uid!=os.geteuid() or st.st_mode&0o077:p.error("Private state directory required")
    token=a.credential.read_text().strip()
    try:run(cfg,GitHub(token,cfg["repository"]),state,datetime.now(timezone.utc))
    except Exception:
        # Do not leak authorization headers or arbitrary exception details.
        print("VPS_CONTROL_FAILED: check local configuration, connectivity and state",file=sys.stderr)
        raise SystemExit(1)
if __name__=="__main__":main()
