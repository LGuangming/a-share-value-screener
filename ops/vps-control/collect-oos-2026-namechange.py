#!/usr/bin/env python3
"""One-shot operator-approved namechange collection; no bridge/worker upgrade.

Run only as ashare-collection with an explicitly installed, immutable plan and
a systemd-loaded credential. Share the existing collection lock and daily
reservation ledger. Never automatically retry an ambiguous request.
"""
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
import argparse, fcntl, hashlib, json, os, pwd, re, sys

PLAN = Path("/etc/ashare-control/oos-2026-namechange-requests.json")
PLAN_SHA = "9ea815d1ef7dda3f826ff0deef1e66836d3b4f5c9e96e96b3a15c1aa129ea833"
BASE = Path("/var/lib/ashare-collection-work")
ROOT = BASE / "oos-2026-namechange-refresh-v1"
FIELDS = "ts_code,name,start_date,end_date,ann_date,change_reason"
CODE = re.compile(r"(?:600|601|603|605)[0-9]{3}\.SH|(?:000|001|002|003)[0-9]{3}\.SZ")
ALL_CODE = re.compile(r"[0-9]{6}\.(SH|SZ|BJ)")
HASH = re.compile(r"[0-9a-f]{64}")
CN = timezone(timedelta(hours=8))

def require(ok, msg):
    if not ok: raise ValueError(msg)

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()

def identity(obj): return hashlib.sha256(canonical(obj)).hexdigest()
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def load_json(p): return json.loads(p.read_text())

def parse_day(v):
    if v is None or v=="": return None
    require(isinstance(v,str) and re.fullmatch(r"[0-9]{8}",v),"invalid date")
    return date(int(v[:4]),int(v[4:6]),int(v[6:]))

def validate_plan(p):
    require(p["schema"]=="oos-namechange-bounded-requests-v1" and p["fields"]==FIELDS
        and p["source_plan_sha256"]=="dd1aa011cc0c22e79b6669bc437ff1510bb451f00f43239e9693439afb8ff63d"
        and p["source_snapshot_sha256"]=="45e5166003991ee5e134297430b9a1d248154c28f1f7f56af55a5c657a5fd52d"
        and p["provider_complete"] is False and p["formal_backtest_ready"] is False,"plan scope")
    req=p["requests"]
    require(p["request_count"]==len(req)==42,"request count")
    require(req[:2]==[
        {"id":"ann-202611","params":{"start_date":"20261101","end_date":"20261130"},"purpose":"OVERLAP_PREFLIGHT"},
        {"id":"ann-202612","params":{"start_date":"20261201","end_date":"20261204"},"purpose":"RECENT_ANNOUNCEMENTS"}],"window scope")
    codes=[]
    for r in req[2:]:
        c=r["id"]
        require(CODE.fullmatch(c) and r=={"id":c,"params":{"ts_code":c},"purpose":"TARGET_HISTORY"},"target scope")
        codes.append(c)
    require(len(set(codes))==40 and codes==sorted(codes) and "600182.SH" in codes,"target uniqueness")
    anchors=p["overlap_anchor_sha256s"]
    require(len(anchors)==len(set(anchors))==p["overlap_anchor_rows"]==12 and all(HASH.fullmatch(h) for h in anchors),"anchor scope")
    return req,set(anchors)

def validate_rows(rows,req):
    # Conservative cap from the existing historical collector, not a claim
    # that smaller responses prove completeness.
    require(isinstance(rows,list) and len(rows)<1000,"response cap or shape")
    fields=set(FIELDS.split(","))
    for r in rows:
        require(isinstance(r,dict) and set(r)==fields and isinstance(r["ts_code"],str)
                and ALL_CODE.fullmatch(r["ts_code"]) and isinstance(r["name"],str) and r["name"].strip(),"row schema")
        start,end,ann=(parse_day(r[k]) for k in ("start_date","end_date","ann_date"))
        # Retain missing/inconsistent intervals as provider evidence. No imputation.
        if "ts_code" in req["params"]:
            require(r["ts_code"]==req["params"]["ts_code"],"code mismatch")
        else:
            require(ann is not None and parse_day(req["params"]["start_date"])<=ann<=parse_day(req["params"]["end_date"]),"announcement window mismatch")
    canonical(rows)

def write_once(p,doc):
    require(not p.exists() and not p.is_symlink() and p.parent.resolve()==p.parent,"immutable output")
    payload=canonical(doc)+b"\n"
    with p.open("xb") as f:
        f.write(payload);f.flush();os.fsync(f.fileno())
    fd=os.open(p.parent,os.O_DIRECTORY|os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)

def read_receipt(root,req):
    dest=root/req["id"]
    require(dest.resolve()==dest,"receipt path")
    marker=dest/"receipt.json"
    if not marker.exists():
        require(not marker.is_symlink(),"receipt symlink")
        require(not dest.exists(),"ambiguous unfinished request; operator review required")
        return None
    require(marker.resolve()==marker,"receipt symlink")
    doc=load_json(marker)
    require(doc["schema"]=="oos-namechange-request-receipt-v1" and doc["plan_sha256"]==PLAN_SHA and doc["request"]==req and doc["source"]=="Tushare official namechange" and doc["formal_backtest_ready"] is False,"receipt identity")
    path=dest/"rows.json";require(path.resolve()==path and digest(path)==doc["data_sha256"],"payload hash")
    rows=load_json(path);validate_rows(rows,req)
    require(len(rows)==doc["rows"] and identity(rows)==doc["rows_sha256"],"receipt row count/hash")
    ts=datetime.fromisoformat(doc["captured_at_utc"])
    require(ts.tzinfo is not None and ts.astimezone(CN).date().isoformat()==doc["capture_day"],"timestamp")
    return doc,rows

def overlap(rows,anchors):
    found={identity(r) for r in rows}
    return len(found&anchors)

def collect(cfg,reqs,anchors,client,reserve):
    require(BASE.resolve()==BASE and ROOT.resolve()==ROOT,"work path")
    ROOT.mkdir(mode=0o700,exist_ok=True)
    verified=used=total=empty=0
    matched=None
    with (BASE/"collection.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for req in reqs:
            got=read_receipt(ROOT,req)
            if got is None:
                now=datetime.now(timezone.utc)
                today=now.astimezone(CN).date().isoformat()
                bp=BASE/"budget.json"
                previous=load_json(bp) if bp.exists() else {"day":today,"reserved":0}
                require(previous["day"]<=today and type(previous["reserved"]) is int and previous["reserved"]>=0,"budget checkpoint")
                if previous["day"]==today and previous["reserved"]>=cfg["daily_budget"]:break
                reserve(BASE,1,cfg["daily_budget"],now)
                dest=ROOT/req["id"];dest.mkdir(mode=0o700)
                write_once(dest/"attempt.json",{"plan_sha256":PLAN_SHA,"request":req,"reserved_at_utc":now.isoformat()})
                # No retries, no raw exception or credential in stdout/stderr.
                rows=client.query("namechange",req["params"],FIELDS,retries=1)
                validate_rows(rows,req)
                stamp=datetime.now(timezone.utc)
                write_once(dest/"rows.json",rows)
                doc={"schema":"oos-namechange-request-receipt-v1","plan_sha256":PLAN_SHA,"request":req,
                    "source":"Tushare official namechange","captured_at_utc":stamp.isoformat(),
                    "capture_day":stamp.astimezone(CN).date().isoformat(),"rows":len(rows),
                    "rows_sha256":identity(rows),"data_sha256":digest(dest/"rows.json"),"formal_backtest_ready":False}
                write_once(dest/"receipt.json",doc)
                got=read_receipt(ROOT,req);used+=1
            doc,rows=got;verified+=1;total+=len(rows);empty+=int(not rows)
            if req["id"]=="ann-202611":
                matched=overlap(rows,anchors)
                if matched!=len(anchors):
                    print(json.dumps({"status":"OVERLAP_PREFLIGHT_BLOCKED","matched":matched,"expected":len(anchors),"verified_requests":verified,"new_requests":used}))
                    return 3
        print(json.dumps({"status":"CAPTURE_COMPLETE_NOT_CERTIFIED" if verified==42 else "BUDGET_EXHAUSTED_OR_PARTIAL",
            "verified_requests":verified,"new_requests":used,"rows":total,"empty_responses":empty,
            "overlap_matches":matched,"provider_complete":False,"formal_backtest_ready":False}))
    return 0

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("check","capture"))
    parser.add_argument("--approve",required=True)
    a=parser.parse_args()
    require(a.approve==PLAN_SHA,"explicit plan approval required")
    require(os.geteuid()==pwd.getpwnam("ashare-collection").pw_uid,"collection account required")
    os.umask(0o077)
    sys.path.insert(0,"/opt/ashare-control")
    from collection_runner import load,reserve
    from research_runner import trusted
    require(digest(trusted(PLAN))==PLAN_SHA,"plan checksum")
    req,anchors=validate_plan(load_json(PLAN))
    cfg=load()
    require(cfg["daily_budget"]==100,"daily budget")
    if a.mode=="check":
        print("NAMECHANGE_PLAN_CHECK: PASS")
        return 0
    require(os.environ.get("CREDENTIALS_DIRECTORY"),"systemd credential directory required")
    cred=Path(os.environ["CREDENTIALS_DIRECTORY"])/"tushare-token"
    token=cred.read_text().strip();require(bool(token),"credential required")
    sys.path.insert(0,cfg["backend"])
    from value_screener.tushare_client import TushareClient
    return collect(cfg,req,anchors,TushareClient(token,api_source="official"),reserve)

if __name__=="__main__":
    try:sys.exit(main())
    except Exception as exc:
        print("NAMECHANGE_COLLECTION_BLOCKED:",type(exc).__name__,file=sys.stderr)
        sys.exit(2)
