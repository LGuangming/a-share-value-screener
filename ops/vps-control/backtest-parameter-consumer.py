#!/usr/bin/env python3
"""Single-job, unprivileged consumer for the P1 local request spool."""
import argparse
from datetime import date, datetime, timezone
import fcntl
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

SCHEMA="ashare-backtest-parameter-v1"
PROFILE="bt05_fixed_evidence_2020_2025"
REVISION="1ef512f0113f7e8e5cbbc72c0d2b077e827819ea"
ENTRY="ops/research/run-backtest-parameter-v1.py"
FUND_REVISION="13deb654fec8581f26d4fdf84cff0fd450656601"
FUND_PROFILE="fundamental_fixed_evidence_2020_2025_v2"
FUND_ENTRY="ops/research/run-backtest-parameter-v2.py"
NETNET_LONG_REVISION="15ea25de3b1daf6c08c0f5c67fb1d45f00eed9d6"
NETNET_LONG_PROFILE="netnet_long_horizon_2020_2025_v3"
NETNET_DATE_PROFILE="netnet_history_date_range_v4"
NETNET_DATE_REVISION="7eba195cd5f5ef9c8226618fe6c7048158cedf9f"
NETNET_DATE_ENTRY="ops/research/run-netnet-history-date-range.py"
NETNET_OOS_PROFILE="netnet_oos_date_proxy_v5"
NETNET_OOS_REVISION="af8b9996950d314c79612a20dc3ec8b7f830d95b"
NETNET_OOS_ENTRY="ops/research/run-oos-netnet-date-projected.py"
def oos_date(p):return p.get("start_date","")>="2026-01-05"
def long_netnet(p):
    return p["strategy_id"]=="netnet_v1" and (p["holding_sessions"]>20 or p["max_positions"]>10)
FUND={"netnet_v1":"NETNET","quality_momentum_v0":"QUALITY"}
def engine_identity(p):
    if oos_date(p):return (NETNET_OOS_PROFILE,NETNET_OOS_REVISION)
    if "start_date" in p:return (NETNET_DATE_PROFILE,NETNET_DATE_REVISION)
    if long_netnet(p):return (NETNET_LONG_PROFILE,NETNET_LONG_REVISION)
    return (FUND_PROFILE,FUND_REVISION) if p["strategy_id"] in FUND else (PROFILE,REVISION)
TREND="ma_trend_research_v0"
REVERSAL="oversold_reversion_v0"
FIELDS=("strategy_id","initial_cash","holding_sessions","max_positions","exposure_cap_percent","stop_loss_percent","min_reversal_signals")
ID=re.compile(r"[a-f0-9]{64}")
TERMINAL={"completed","failed","interrupted"}
MAX=4096
LIMIT=100

def require(condition,reason):
    if not condition:
        raise ValueError(reason)

def identity(x):
    return hashlib.sha256(json.dumps(x,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def integer(v,lo,hi):
    return type(v) is int and lo<=v<=hi

def validate(p):
    require(type(p) is dict,"FIELDS")
    dated="start_date" in p or "end_date" in p
    require(set(p)==set(FIELDS)|({"start_date","end_date"} if dated else set()),"FIELDS")
    if dated:
        require(p["strategy_id"]=="netnet_v1","DATE_STRATEGY")
        for k in ("start_date","end_date"):
            require(type(p[k]) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}",p[k]) is not None,"DATE_FORMAT")
            require(date.fromisoformat(p[k]).isoformat()==p[k],"DATE_FORMAT")
        require("2020-07-01"<=p["start_date"]<p["end_date"]<="2025-12-31" or "2026-01-05"<=p["start_date"]<p["end_date"]<="2026-11-27","DATE_RANGE")
        if oos_date(p):require([p[k] for k in FIELDS[1:]]==[100000,120,15,100,None,None],"OOS_FROZEN_PARAMETERS")
    require(p["strategy_id"] in (TREND,REVERSAL,*FUND),"STRATEGY")
    require(integer(p["initial_cash"],10000,10000000) and integer(p["holding_sessions"],5,250 if p["strategy_id"]=="netnet_v1" else 20)
            and integer(p["max_positions"],1,20 if p["strategy_id"]=="netnet_v1" else 10),"RANGE")
    cap,stop,density=(p[k] for k in FIELDS[4:])
    require(type(cap) is int and cap in (20,40,60,80,100),"CAP")
    require(stop is None or integer(stop,1,20),"STOP")
    require(density is None or (p["strategy_id"]==REVERSAL and type(density) is int and density in (5,10,15,20)),"DENSITY")
    return {k:p[k] for k in FIELDS+ (("start_date","end_date") if dated else ())}

def arguments(p):
    if oos_date(p):return ["run",p["start_date"],p["end_date"]]
    return ["run",*[str(p[k]) if p[k] is not None else "none" for k in FIELDS],*([p["start_date"],p["end_date"]] if "start_date" in p else [])]

def job_id(p):
    return identity([SCHEMA,*engine_identity(p),p])

def now():
    return datetime.now(timezone.utc).isoformat()

def read_json(path,max_size=MAX):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and 0<s.st_size<=max_size,"UNSAFE_FILE")
        data=f.read(max_size+1)
        require(len(data)==s.st_size,"FILE_CHANGED")
    return json.loads(data)

def request(path):
    d=read_json(path)
    require(type(d) is dict and set(d)=={"schema","profile","engine_revision","job_id","parameters","args","submitted_at","formal_backtest_ready"},"REQUEST_FIELDS")
    p=validate(d["parameters"]);i=job_id(p)
    require(d["schema"]==SCHEMA and (d["profile"],d["engine_revision"])==engine_identity(p)
            and d["job_id"]==i==path.stem and d["args"]==arguments(p) and d["formal_backtest_ready"] is False,"REQUEST_IDENTITY")
    require(type(d["submitted_at"]) is str and len(d["submitted_at"])<=40,"TIMESTAMP")
    require(datetime.fromisoformat(d["submitted_at"].replace("Z","+00:00")).tzinfo is not None,"TIMESTAMP")
    return p

def safe_dir(path):
    require(path.is_absolute() and path.resolve(strict=True)==path and path.is_dir(),"UNSAFE_DIRECTORY")
    return path

def status(path,i):
    try:d=read_json(path)
    except FileNotFoundError:return None
    require(type(d) is dict and d.get("job_id")==i and d.get("state") in TERMINAL|{"running"} and d.get("formal_backtest_ready") is False,"STATUS_IDENTITY")
    if d["state"]=="completed":require(type(d.get("run_id")) is str and ID.fullmatch(d["run_id"]),"RUN_ID")
    return d["state"]

def publish(path,i,state,**fields):
    d={"job_id":i,"state":state,"formal_backtest_ready":False,"updated_at":now(),**fields}
    fd,name=tempfile.mkstemp(prefix=".status-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(d,f,separators=(",",":"),allow_nan=False);f.write("\n")
            f.flush();os.fchmod(f.fileno(),0o640);os.fsync(f.fileno())
        os.replace(name,path)
        dirfd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(dirfd)
        finally:os.close(dirfd)
    finally:
        Path(name).unlink(missing_ok=True)

def expected_params(p):
    return {"strategy":FUND.get(p["strategy_id"],"REVERSAL" if p["strategy_id"]==REVERSAL else "TREND"),"initial_cash":p["initial_cash"],
            "holding_sessions":p["holding_sessions"],"max_positions":p["max_positions"],
            "exposure_cap":p["exposure_cap_percent"]/100,
            "stop_loss_rate":None if p["stop_loss_percent"] is None else p["stop_loss_percent"]/100,
            "min_reversal_signals":p["min_reversal_signals"]}

def verified_oos(out,p):
    d=read_json(out/"report.json")
    require(d["status"]=="OOS_DATE_RUN_AND_PROJECT_PASS" and d["formal_backtest_ready"] is False,"OOS_REPORT_STATE")
    require(d["requested_start"]==int(p["start_date"].replace("-","")) and d["requested_end"]==int(p["end_date"].replace("-","")) and integer(d["sessions"],20,218),"OOS_REPORT_SCOPE")
    for name,key in (("oos-date-result.json","projection_sha256"),("engine-report.json","source_report_sha256"),("proxy-equity.json","source_equity_sha256")):
        f=out/name
        require(f.is_file() and not f.is_symlink(),"OOS_FILE")
        with f.open("rb") as src:require(hashlib.file_digest(src,"sha256").hexdigest()==d[key],"OOS_DIGEST")
    r=read_json(out/"oos-date-result.json",8*1024*1024)
    require(r["schema"]=="ashare-oos-date-proxy-result-v1" and r["strategy_id"]=="netnet_v1" and r["formal_backtest_ready"] is False,"OOS_RESULT_STATE")
    require(r["requested_start"]==p["start_date"] and r["requested_end"]==p["end_date"] and r["sessions"]==d["sessions"] and r["initial_cash"]==100000 and r["holding_sessions"]==120 and r["max_positions"]==15 and r["stop_loss_rate"] is None,"OOS_RESULT_SCOPE")
    require(r["source_report_sha256"]==d["source_report_sha256"] and r["source_equity_sha256"]==d["source_equity_sha256"],"OOS_RESULT_IDENTITY")
    require(all(r["metrics"][k]==d[k] for k in ("total_return","max_drawdown")),"OOS_RESULT_METRICS")
    return d["projection_sha256"],r

def verify_report(out,p):
    if oos_date(p):return verified_oos(out,p)[0]
    d=read_json(out/"report.json")
    if "start_date" in p:
        require(d["status"]=="NETNET_CUSTOM_DATE_RANGE_RESEARCH" and d["formal_backtest_ready"] is False,"DATE_REPORT_STATE")
        require(d["requested_start"]==int(p["start_date"].replace("-","")) and d["requested_end"]==int(p["end_date"].replace("-","")),"REPORT_DATE_RANGE")
        require(d["requested_start"]<=d["actual_start"]<=d["actual_end"]<=d["requested_end"],"ACTUAL_DATE_RANGE")
        expected=expected_params(p);expected.pop("strategy");expected.pop("min_reversal_signals")
        require(d["parameters"]==expected,"REPORT_PARAMETERS")
        require(set(d["results"])=={"netnet_v1"},"REPORT_STRATEGY")
        row=d["results"]["netnet_v1"]
        require(row["status"]=="COMPLETED_NOT_CERTIFIED" and row["formal_backtest_ready"] is False and integer(row["sessions"],20,1338),"REPORT_STATE")
        require(type(row["run_id"]) is str and ID.fullmatch(row["run_id"]),"REPORT_RUN_ID")
        require(type(row["metrics"]) is dict and all(v is None or (type(v) in (int,float) and math.isfinite(v)) for v in row["metrics"].values()),"REPORT_METRICS")
        for name,key in (("projection.json","projection_sha256"),("summary.json","summary_sha256")):
            source=out/"netnet_v1"/name
            require(source.is_file() and not source.is_symlink(),"REPORT_FILE")
            with source.open("rb") as f:require(hashlib.file_digest(f,"sha256").hexdigest()==row[key],"REPORT_DIGEST")
        return row["run_id"]
    require(d["status"]=="PARAMETER_RUN_COMPLETED_NOT_CERTIFIED" and d["formal_backtest_ready"] is False and d["sessions"]==1338,"REPORT_STATE")
    require(d["parameters"]==expected_params(p),"REPORT_PARAMETERS")
    require(type(d["run_id"]) is str and ID.fullmatch(d["run_id"]),"REPORT_RUN_ID")
    require(type(d["metrics"]) is dict and all(v is None or (type(v) in (float,int) and math.isfinite(v)) for v in d["metrics"].values()),"REPORT_METRICS")
    require(set(("total_return","annualized_return","max_drawdown","closed_trades"))<=set(d["metrics"]),"REPORT_METRICS")
    return d["run_id"]

def execute(engine,python,research,out,p,fundamental_engine=None,long_engine=None,date_engine=None,oos_engine=None):
    fundamental=p["strategy_id"] in FUND
    if fundamental:
        selected=long_engine if long_netnet(p) else fundamental_engine
        require(selected is not None,"FUNDAMENTAL_ENGINE_DISABLED")
        engine=selected
    entry=FUND_ENTRY if fundamental else ENTRY
    args=arguments(p)
    if oos_date(p):
        require(oos_engine is not None,"OOS_ENGINE_DISABLED")
        engine=oos_engine;entry=NETNET_OOS_ENTRY;args=args[1:]
    elif "start_date" in p:
        require(date_engine is not None,"DATE_ENGINE_DISABLED")
        engine=date_engine;entry=NETNET_DATE_ENTRY;args=args[1:]
    env={"PATH":"/usr/bin:/bin","ASHARE_SOURCE_ROOT":str(engine),"ASHARE_JOB_OUTPUT":str(out),
         "ASHARE_RESEARCH_INPUT":str(research),"HOME":str(out),"TMPDIR":str(out),"LANG":"C.UTF-8"}
    # No browser-provided executable, environment, path or shell.
    subprocess.run([str(python),"-I","-B",str(engine/entry),*args],
                   cwd=out,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL,timeout=1800,check=True)

def project(out,p,i,rid,target):
    if oos_date(p):
        actual,r=verified_oos(out,p);require(actual==rid,"OOS_RUN_ID")
        return publish_projection(target,i,rid,r)
    # Same reviewed P0 normalizer, applied to one explicitly selected completed run.
    spec=importlib.util.spec_from_file_location("publication",Path(__file__).with_name("export-fundamental-backtest-research.py" if p["strategy_id"] in FUND else "export-backtest-research.py"))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    r=mod.export_run(out/("netnet_v1" if "start_date" in p else "portfolio"))[p["strategy_id"]]
    require(r["run_id"]==rid,"PROJECTION_IDENTITY")
    if "start_date" in p:
        d=read_json(out/"report.json")
        require(r["sessions"]==d["results"]["netnet_v1"]["sessions"] and integer(r["sessions"],20,1338),"PROJECTION_SESSIONS")
        require(r["start"]==p["start_date"] and r["end"]==p["end_date"] and int(r["actual_first_day"].replace("-",""))==d["actual_start"] and int(r["actual_last_day"].replace("-",""))==d["actual_end"],"PROJECTION_DATE_RANGE")
    else:require(r["sessions"]==1338,"PROJECTION_IDENTITY")
    expected=expected_params(p)
    require(r["initial_cash"]==expected["initial_cash"] and all(r["config"][k]==expected[k] for k in ("initial_cash","holding_sessions","max_positions","stop_loss_rate")),"PROJECTION_CONFIG")
    require(r["policy"].get("exposure_cap",1)==expected["exposure_cap"] and r["policy"].get("min_reversal_signals")==expected["min_reversal_signals"],"PROJECTION_POLICY")
    return publish_projection(target,i,rid,r)

def publish_projection(target,i,rid,r):
    payload=json.dumps({"schema":"ashare-backtest-job-result-v1","job_id":i,"run_id":rid,"formal_backtest_ready":False,"result":r},ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
    require(len(payload)<=8*1024*1024,"PROJECTION_SIZE")
    fd,name=tempfile.mkstemp(prefix=".result-",dir=target.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(payload);f.flush();os.fchmod(f.fileno(),0o640);os.fsync(f.fileno())
        os.replace(name,target)
        d=os.open(target.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(d)
        finally:os.close(d)
    finally:Path(name).unlink(missing_ok=True)

def consume(root,engine,python,research,runner=execute,projector=project,storage_guard=False):
    requests,statuses,work,results=(safe_dir(root/k) for k in ("requests","statuses","work","results"))
    # The lock and outputs are worker-only; requests are untrusted.
    fd=os.open(work/".consumer.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"r+") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return "BUSY"
        paths=sorted(x for x in requests.iterdir() if x.suffix==".json" and ID.fullmatch(x.stem))
        require(len(paths)<=LIMIT,"HISTORY_LIMIT")
        pending=[]
        for path in paths:
            i=path.stem;s=statuses/path.name;state=status(s,i)
            if state=="running":
                # An interrupted previous execution is never automatically retried.
                publish(s,i,"interrupted",error_code="WORKER_INTERRUPTED")
            elif state is None:pending.append(path)
        require(len(pending)<=2,"PENDING_LIMIT")
        if not pending:return "IDLE"
        if storage_guard:
            if shutil.disk_usage(work).free<4*1024**3:return "DISK_HEADROOM_LOW"
            used=sum(s.stat().st_size for s in work.rglob("*") if s.is_file() and not s.is_symlink())
            if used>=2*1024**3:return "RETAINED_WORK_LIMIT"
        path=pending[0];i=path.stem;s=statuses/path.name
        try:p=request(path)
        except (ValueError,OSError,KeyError,TypeError):
            publish(s,i,"failed",error_code="INVALID_REQUEST");return "INVALID_REQUEST"
        out=work/i
        if out.exists() or out.is_symlink():
            publish(s,i,"interrupted",error_code="OUTPUT_ALREADY_EXISTS");return "INTERRUPTED"
        out.mkdir(mode=0o700)
        publish(s,i,"running")
        try:
            runner(engine,python,research,out,p)
            rid=verify_report(out,p)
            projector(out,p,i,rid,results/path.name)
        except subprocess.TimeoutExpired:
            publish(s,i,"failed",error_code="TIMEOUT");return "FAILED"
        except subprocess.CalledProcessError:
            publish(s,i,"failed",error_code="ENGINE_EXIT_NONZERO");return "FAILED"
        except Exception:
            publish(s,i,"failed",error_code="ENGINE_OR_REPORT_INVALID");return "FAILED"
        publish(s,i,"completed",run_id=rid)
        return "COMPLETED"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","engine","python","research"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--fundamental-engine",type=Path)
    p.add_argument("--netnet-long-engine",type=Path)
    p.add_argument("--netnet-date-engine",type=Path)
    p.add_argument("--netnet-oos-engine",type=Path)
    a=p.parse_args()
    # Administrative configuration only. Never expose these arguments through HTTP.
    require(os.geteuid()!=0,"RUN_AS_UNPRIVILEGED_USER")
    root=safe_dir(a.root);engine=safe_dir(a.engine);research=safe_dir(a.research)
    require(a.python.is_absolute() and a.python.is_file() and (engine/ENTRY).is_file(),"RUNTIME")
    fund=safe_dir(a.fundamental_engine) if a.fundamental_engine else None
    if fund:require((fund/FUND_ENTRY).is_file(),"FUNDAMENTAL_RUNTIME")
    long_engine=safe_dir(a.netnet_long_engine) if a.netnet_long_engine else None
    if long_engine:require((long_engine/FUND_ENTRY).is_file(),"NETNET_LONG_RUNTIME")
    date_engine=safe_dir(a.netnet_date_engine) if a.netnet_date_engine else None
    if date_engine:require((date_engine/NETNET_DATE_ENTRY).is_file(),"NETNET_DATE_RUNTIME")
    oos_engine=safe_dir(a.netnet_oos_engine) if a.netnet_oos_engine else None
    if oos_engine:require((oos_engine/NETNET_OOS_ENTRY).is_file(),"NETNET_OOS_RUNTIME")
    print(consume(root,engine,a.python,research,runner=lambda e,py,re,o,p:execute(e,py,re,o,p,fund,long_engine,date_engine,oos_engine),storage_guard=True))

if __name__=="__main__":main()
