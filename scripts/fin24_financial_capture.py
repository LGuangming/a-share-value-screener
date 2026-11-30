"""FIN24-D10D: bounded disclosure-driven official financial capture, staged first.

Live calls are opt-in, serialized with the local archive pipeline lock. No
production DB, no VIP, no secret in output. Publish is separately hash-approved.
"""
import argparse
from contextlib import contextmanager
from datetime import date,datetime,timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from zoneinfo import ZoneInfo
try:
    from . import fin24_daily_capture_contract as c
except ImportError:
    import fin24_daily_capture_contract as c
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from value_screener.tushare_client import TushareClient
from value_screener.financial_schedule import recent_closed_quarters
from value_screener.local_archive import LocalArchive,archive_lock,LOCAL_BUCKET,MissingObject,archive_root
from value_screener.archive_paths import RAW_PREFIX

CN=ZoneInfo("Asia/Shanghai")
def today():return datetime.now(CN).date()
def now():return datetime.now(timezone.utc).isoformat()
def canonical(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def write(path,obj):
    b=canonical(obj)+b"\n"
    # Atomic creation, no replacement of existing accepted evidence.
    fd,tmp=tempfile.mkstemp(prefix=".capture-",dir=path.parent)
    temp=Path(tmp)
    try:
        with os.fdopen(fd,"wb") as f:f.write(b);f.flush();os.fsync(f.fileno())
        os.link(temp,path)
        dfd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(dfd)
        finally:os.close(dfd)
    finally:temp.unlink(missing_ok=True)
    return sha(b)
def pinned(path,digest):
    c.require(c.SHA.fullmatch(digest) and path.is_file() and not path.is_symlink(),"invalid pinned file")
    b=path.read_bytes();c.require(sha(b)==digest,"approval hash mismatch")
    return json.loads(b)
def read(path):return json.loads(path.read_bytes())
def iso(value):
    d=date.fromisoformat(value);c.require(d.isoformat()==value,"invalid date");return d
def workspace(root,work):
    root=archive_root(str(root))
    c.require(work.is_absolute() and work.resolve()==work and not work.is_relative_to(root)
        and not root.is_relative_to(work),"work must be outside managed archive")
    work.mkdir(mode=0o700,parents=True,exist_ok=True)
    c.require(work.stat().st_uid==os.geteuid() and not work.stat().st_mode&0o077,"private workspace required")
    return root,work

def make_plan(config,observations,receipts):
    day=iso(config["asof"]);since=iso(config["since"])
    events={}
    for period,rows in observations.items():
        for row in c.rows_valid("disclosure_date",rows,period):
            code=row["ts_code"]
            if not c.CODE.fullmatch(code):continue
            raw=row.get("actual_date")
            if raw in (None,""):continue
            actual=c.day(raw)
            if c.day(period)<actual<=day and actual>=since:
                key=(code,period)
                events[key]=max(events.get(key,""),raw)
    review={tuple(x.split(":")) for x in config["review"]}
    keys=sorted(set(events)|review)
    tasks=[{"code":code,"period":period,"actual_date":events.get((code,period)),"api":api}
           for code,period in keys for api in c.KINDS if api!="disclosure_date"]
    c.require(len(tasks)<=1600,"queue exceeds 1600 tasks; split explicit report periods or date window")
    return {"schema":"fin24-daily-financial-plan-v1","config":config,"disclosure_receipts":receipts,
            "disclosure_sha256":sha(canonical(observations)),"disclosure_rows":sum(map(len,observations.values())),
            "events":len(events),"review_pairs":len(review),"tasks":tasks}

def disclosure_evidence(work,config):
    observations={};receipts={}
    for period in config["periods"]:
        path=work/("disclosure-"+period+".json")
        record=read(path)
        stamp=datetime.fromisoformat(record["captured_at_utc"])
        c.require(stamp.tzinfo is not None and stamp.astimezone(CN).date()==iso(config["asof"]),"disclosure capture date mismatch")
        observations[period]=c.rows_valid("disclosure_date",record["rows"],period)
        receipts[period]={"captured_at_utc":record["captured_at_utc"],"sha256":sha(path.read_bytes()),"rows":len(observations[period])}
    return observations,receipts

def client():
    obj=TushareClient.from_environment()
    c.require(obj.source=="official","official Tushare HTTPS only")
    return obj

def discover(root,work,asof,since,periods,review,provider=None):
    day=iso(asof);start=iso(since)
    c.require(day==today() and 0<=(day-start).days<=31,"live capture date/window invalid")
    periods=sorted(set(periods or [d.strftime("%Y%m%d") for d in recent_closed_quarters(day)]))
    c.require(1<=len(periods)<=4 and all(c.day(p)<day and p[-4:] in ("0331","0630","0930","1231") for p in periods),"invalid disclosure periods")
    review=sorted(set(review))
    c.require(len(review)<=20,"maximum 20 explicit correction review pairs")
    for pair in review:
        code,period=pair.split(":")
        c.require(c.CODE.fullmatch(code) and c.day(period)<day and period[-4:] in ("0331","0630","0930","1231"),"invalid review pair")
    config={"asof":asof,"since":since,"periods":periods,"review":review,"fields":{k:list(v) for k,v in c.FIELDS.items()}}
    conf=work/"config.json"
    if conf.exists():c.require(read(conf)==config,"workspace configuration differs")
    else:write(conf,config)
    if (work/"plan.json").exists():
        plan=read(work/"plan.json")
        observations,receipts=disclosure_evidence(work,config)
        c.require(plan==make_plan(config,observations,receipts),"stored plan mismatch")
        return plan
    observations={}
    for period in periods:
        path=work/("disclosure-"+period+".json")
        if not path.exists():
            provider=provider or client()
            rows=c.rows_valid("disclosure_date",provider.query("disclosure_date",{"end_date":period},",".join(c.FIELDS["disclosure_date"]),retries=1),period)
            c.require(rows,"empty disclosure response")
            write(path,{"captured_at_utc":now(),"rows":rows})
        observations[period]=c.rows_valid("disclosure_date",read(path)["rows"],period)
    observations,receipts=disclosure_evidence(work,config)
    plan=make_plan(config,observations,receipts)
    write(work/"plan.json",plan)
    return plan

def load_plan(work,approval):
    plan=pinned(work/"plan.json",approval)
    config=read(work/"config.json")
    c.require(config["fields"]=={k:list(v) for k,v in c.FIELDS.items()},"field contract drift")
    observations,receipts=disclosure_evidence(work,config)
    c.require(plan==make_plan(config,observations,receipts),"plan or disclosure evidence mismatch")
    return plan,observations

def complete(task,rows,asof):
    c.rows_valid(task["api"],rows,task["period"],task["code"])
    # A missing confirmed consolidated response is not a successful data task.
    # Explicit correction probes and indicators may return empty: retain evidence.
    if task["actual_date"] is None or task["api"]=="fina_indicator":return True
    for row in rows:
        if str(row.get("report_type"))!="1":continue
        try:
            if c.day(task["period"])<=c.day(task["actual_date"])<=c.day(row["f_ann_date"])<=iso(asof):return True
        except (ValueError,TypeError):pass
    return False

def collect(work,approval,max_calls,provider=None):
    plan,_=load_plan(work,approval)
    asof=plan["config"]["asof"]
    c.require(iso(asof)==today(),"resume live capture on its original Shanghai date only")
    c.require(1<=max_calls<=160,"call budget must be 1..160")
    done=work/"done";done.mkdir(mode=0o700,exist_ok=True)
    attempts=work/"attempts";attempts.mkdir(mode=0o700,exist_ok=True)
    calls=0;blocked=False
    for i,task in enumerate(plan["tasks"]):
        path=done/(str(i)+".json")
        if path.exists():
            checkpoint=read(path)
            c.require(checkpoint["task"]==task and complete(task,checkpoint["rows"],asof),"invalid completed task")
            continue
        if calls>=max_calls:break
        provider=provider or client()
        attempt=attempts/(str(i)+"-"+datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f"))
        write(attempt.with_suffix(".started.json"),{"task":task,"started_at_utc":now()})
        calls+=1
        try:
            rows=provider.query(task["api"],{"ts_code":task["code"],"period":task["period"]},",".join(c.FIELDS[task["api"]]),retries=1)
            c.rows_valid(task["api"],rows,task["period"],task["code"])
            receipt={"task":task,"captured_at_utc":now(),"rows":rows}
            write(attempt.with_suffix(".response.json"),receipt)
            if not complete(task,rows,asof):
                blocked=True;break
            write(path,receipt)
        except Exception as exc:
            write(attempt.with_suffix(".error.json"),{"error_type":type(exc).__name__})
            blocked=True;break
    completed=len(list(done.glob("*.json")))
    return {"status":"COMPLETE" if completed==len(plan["tasks"]) and not blocked else "RETRY_REQUIRED" if blocked else "PENDING",
        "calls_this_run":calls,"completed_tasks":completed,"planned_tasks":len(plan["tasks"]),"coverage_certified":False}

def seal(work,approval):
    plan,observations=load_plan(work,approval)
    asof=plan["config"]["asof"]
    c.require(iso(asof)==today(),"seal must occur on capture day")
    final=work/"sealed";c.require(not final.exists(),"sealed batch already exists")
    grouped={api:[] for api in c.KINDS}
    grouped["disclosure_date"]=[r for p in sorted(observations) for r in observations[p]]
    tasks=[]
    for i,t in enumerate(plan["tasks"]):
        p=work/"done"/(str(i)+".json")
        r=read(p)
        c.require(r["task"]==t and complete(t,r["rows"],asof),"unfinished or wrong task")
        c.require(datetime.fromisoformat(r["captured_at_utc"]).astimezone(CN).date()==iso(asof),"mixed capture day")
        grouped[t["api"]].extend(r["rows"])
        tasks.append({**t,"rows":len(r["rows"]),"response_sha256":sha(p.read_bytes()),"captured_at_utc":r["captured_at_utc"]})
    stage=Path(tempfile.mkdtemp(prefix=".seal-",dir=work))
    files={}
    for api,rows in grouped.items():
        path=stage/(api+".jsonl.gz")
        payload=gzip.compress(b"".join(canonical(r)+b"\n" for r in rows),compresslevel=6,mtime=0)
        with path.open("xb") as f:f.write(payload);f.flush();os.fsync(f.fileno())
        files[api]={"file":path.name,"bytes":len(payload),"sha256":sha(payload),"rows":len(rows),"fields":list(c.FIELDS[api])}
    doc={"schema":c.SCHEMA,"status":"complete_requested_tasks_not_coverage_certified",
        "provider":"Tushare official per-symbol","currency":"CNY","financial_amount_unit":"RMB yuan",
        "capture_date":asof,"captured_at_utc":now(),"plan_sha256":approval,"plan":plan,"tasks":tasks,"files":files,
        "coverage_certified":False,"pit_certified":False,"production_published":False}
    c.identity(doc)
    digest=write(stage/"commit.json",doc)
    stage.rename(final)
    return {"status":"SEALED_REVIEW_REQUIRED" if any(files[k]["rows"] for k in c.KINDS[:-1]) else "DISCLOSURE_ONLY_NO_FINANCE_CHANGE",
        "commit_sha256":digest,"files":{k:v["rows"] for k,v in files.items()},"tasks":len(tasks)}

def publish(root,work,approval):
    stage=work/"sealed";doc=pinned(stage/"commit.json",approval)
    relative=c.identity(doc)
    c.require(any(doc["files"][k]["rows"] for k in c.KINDS[:-1]),"disclosure-only evidence stays staged; no finance rebuild")
    plan,observations=load_plan(work,doc["plan_sha256"])
    c.require(plan==doc["plan"] and len(doc["tasks"])==len(plan["tasks"]),"plan mismatch")
    groups={k:[] for k in c.KINDS}
    groups["disclosure_date"]=[r for p in sorted(observations) for r in observations[p]]
    for i,t in enumerate(plan["tasks"]):
        receipt=work/"done"/(str(i)+".json");r=read(receipt)
        item=doc["tasks"][i]
        c.require(r["task"]==t and complete(t,r["rows"],plan["config"]["asof"])
            and item=={**t,"rows":len(r["rows"]),"response_sha256":sha(receipt.read_bytes()),"captured_at_utc":r["captured_at_utc"]},"task receipt mismatch")
        groups[t["api"]].extend(r["rows"])
    objects=[]
    for api,info in doc["files"].items():
        p=stage/info["file"];b=p.read_bytes()
        c.require(not p.is_symlink() and len(b)==info["bytes"] and sha(b)==info["sha256"],"payload mismatch")
        c.require(gzip.decompress(b)==b"".join(canonical(r)+b"\n" for r in groups[api])
            and info["rows"]==len(groups[api]),"payload evidence mismatch")
        objects.append((info["file"],b,"application/gzip"))
    objects.append(("commit.json",(stage/"commit.json").read_bytes(),"application/json"))
    store=LocalArchive(str(root))
    for name,data,mime in objects:
        key=RAW_PREFIX+"/"+relative.as_posix()+"/"+name
        try:
            head=store.head_object(LOCAL_BUCKET,key)
        except MissingObject:pass
        else:c.require(head["Metadata"]["sha256"]==sha(data),"immutable published object differs")
        store.put_object(LOCAL_BUCKET,key,data,Metadata={"sha256":sha(data)},ContentType=mime)
        c.require(store.head_object(LOCAL_BUCKET,key)["Metadata"]["sha256"]==sha(data),"archive rehash failed")
    return {"status":"RAW_BATCH_COMMITTED","commit_sha256":approval,"relative":relative.as_posix(),"production_published":False}

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive-root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    sub=p.add_subparsers(dest="action",required=True)
    d=sub.add_parser("discover");d.add_argument("--asof",required=True);d.add_argument("--since",required=True)
    d.add_argument("--period",action="append",default=[]);d.add_argument("--review",action="append",default=[])
    d.add_argument("--execute",action="store_true",required=True)
    for cmd in ("collect","seal","publish"):
        q=sub.add_parser(cmd);q.add_argument("--approve",required=True)
        if cmd!="seal":q.add_argument("--execute",action="store_true",required=True)
        if cmd=="collect":q.add_argument("--max-calls",type=int,default=80)
    a=p.parse_args();root,work=workspace(a.archive_root,a.work)
    with archive_lock(root,"pipeline"):
        if a.action=="discover":
            plan=discover(root,work,a.asof,a.since,a.period,a.review)
            result={"status":"PLAN_READY","plan_sha256":sha((work/"plan.json").read_bytes()),
                    "events":plan["events"],"review_pairs":plan["review_pairs"],"tasks":len(plan["tasks"])}
        elif a.action=="collect":result=collect(work,a.approve,a.max_calls)
        elif a.action=="seal":result=seal(work,a.approve)
        else:result=publish(root,work,a.approve)
    print(json.dumps(result,indent=2))
    if result["status"]=="RETRY_REQUIRED":raise SystemExit(2)
if __name__=="__main__":main()
