#!/usr/bin/env python3
"""Local administrator: expose only verified OOS source snapshots to research.
No API calls, production writes, credential reads, permission expansion on source,
or removal of an existing snapshot. Partial sources are reported, not promoted.
"""
import os, sys, json, hashlib, shutil, pwd, tempfile
from pathlib import Path
from datetime import date
from collections import Counter
from contextlib import contextmanager
import fcntl
SRC=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_dividend_capture as cap,backtest_financial_daily as fd
from value_screener.backtest_financial_evidence import batch_rows, BATCH, CORE
from value_screener.technical_research import sha256
BASE=Path("/var/lib/ashare-research-work")
COLLECTION=Path("/var/lib/ashare-collection-work")
PLAN=Path("/var/lib/ashare-generic-research-work/issue-6861834178/output/bounded-namechange-requests.json")
CAL=Path("/var/lib/ashare-generic-research-work/issue-6865644336/source/backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json")
ARCHIVE=Path("/opt/ashare/archive/a-share-backtest/01_raw_data")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def immutable(root,dest,files,manifest):
    """Build a separate read-only root-owned snapshot, group-readable only."""
    need(root.resolve()==root and dest.parent.resolve()==dest.parent,"path identity")
    gid=pwd.getpwnam("ashare-research").pw_gid
    if dest.exists():
        need(dest.resolve()==dest and read(dest/"snapshot-manifest.json")==manifest,"existing snapshot differs")
        for rel,h in files.items():need(sha256(dest/rel)==h,"existing snapshot hash")
        return "ALREADY_EXPORTED"
    stage=Path(tempfile.mkdtemp(prefix=".oos-export-",dir=dest.parent))
    try:
        for rel,h in files.items():
            p=root/rel;q=stage/rel
            need(p.is_relative_to(root) and p.resolve()==p and p.is_file() and q.is_relative_to(stage),"file path")
            q.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(p,q)
            need(sha256(q)==h and sha256(p)==h,"source drift")
        (stage/"snapshot-manifest.json").write_text(json.dumps(manifest,sort_keys=True,separators=(",",":"))+"\n")
        for path in stage.rglob("*"):
            os.chown(path,0,gid);path.chmod(0o550 if path.is_dir() else 0o440)
        os.chown(stage,0,gid);stage.chmod(0o550)
        need(not dest.exists(),"destination already exists")
        stage.rename(dest)
        return "EXPORTED"
    except BaseException:
        shutil.rmtree(stage)
        raise
def dividends(days):
    root=COLLECTION/"dividend";files={};rows=empty=verified=0
    for day in days:
        got=cap.receipt(root,day)
        if got is None:continue
        doc,items=got;verified+=1;rows+=len(items);empty+=not items
        for p in (cap.folder(root,day)/"manifest.json",cap.folder(root,day)/doc["file"]):
            files[p.relative_to(root).as_posix()]=sha256(p)
    result={"verified":verified,"expected":len(days),"rows":rows,"empty_sessions":empty,"status":"PARTIAL"}
    if verified==len(days):
        manifest={"schema":"oos-dividend-research-snapshot-v1","sessions":verified,"rows":rows,"empty_sessions":empty,"formal_backtest_ready":False,"files":[{"path":p,"sha256":h} for p,h in sorted(files.items())]}
        result["status"]=immutable(root,BASE/"oos-2026-dividend-223-v1",files,manifest)
    return result
def namechanges():
    need(sha256(PLAN)=="9ea815d1ef7dda3f826ff0deef1e66836d3b4f5c9e96e96b3a15c1aa129ea833","plan identity")
    plan=read(PLAN);need(len(plan["requests"])==42,"plan scope")
    root=COLLECTION/"oos-2026-namechange-refresh-v1";files={};count=rows=0
    for req in plan["requests"]:
        folder=root/req["id"];p=folder/"receipt.json"
        if not p.is_file():continue
        r=read(p);q=folder/"rows.json";items=read(q)
        need(r["schema"]=="oos-namechange-request-receipt-v1" and r["plan_sha256"]==sha256(PLAN) and r["request"]==req and r["source"]=="Tushare official namechange" and r["data_sha256"]==sha256(q) and r["rows"]==len(items),"namechange receipt")
        for f in (p,q):files[f.relative_to(root).as_posix()]=sha256(f)
        count+=1;rows+=len(items)
    result={"verified":count,"expected":42,"rows":rows,"status":"PARTIAL","additional_annual_windows_required":10}
    if count==42:
        manifest={"schema":"oos-namechange-refresh-research-snapshot-v1","requests":42,"rows":rows,"plan_sha256":sha256(PLAN),"formal_backtest_ready":False,"files":[{"path":p,"sha256":h} for p,h in sorted(files.items())]}
        result["status"]=immutable(root,BASE/"oos-2026-namechange-refresh-v1",files,manifest)
    return result
def financial():
    root=ARCHIVE
    required={"20251231","20260331","20260630","20260930"}
    found={p.name.split("=")[1].split(".")[0] for p in (root/"disclosures").glob("period=*.manifest.json")}
    result={"required_disclosures":{p:p in found for p in sorted(required)},"status":"MISSING_PERIODS"}
    if not required<=found:return result
    identity=fd.source_identity(root);fd.disclosure_evidence(root)
    codes=sorted({r["ts_code"] for r in read(root/"stock_basic/stock_basic_snapshot.json")["records"]})
    coverage={}
    for kind in CORE:
        counts=Counter()
        for start in range(0,len(codes),BATCH):
            rows,_=batch_rows(root,kind,codes,start)
            for row in rows:
                p=str(row.get("end_date") or "").replace("-","")
                if p in required:counts[p]+=1
        coverage[kind]={p:counts[p] for p in sorted(required)}
    result["period_rows"]=coverage
    if not all(n>0 for v in coverage.values() for n in v.values()):
        result["status"]="MISSING_FINANCIAL_PERIOD_ROWS";return result
    need(fd.source_identity(root)==identity,"financial drift")
    dest=BASE/"oos-2026-financial-v1"
    manifest={"schema":"oos-financial-research-snapshot-v1","formal_backtest_ready":False,"files":identity,"period_rows":coverage}
    result["status"]=immutable(root,dest,identity,manifest)
    return result
def main():
    need(os.geteuid()==0,"run as local administrator")
    need(sha256(CAL)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","calendar hash")
    days=[date.fromisoformat(d) for d in read(CAL)["sessions"]]
    need(len(days)==223 and days[0]==date(2026,1,5) and days[-1]==date(2026,12,4),"calendar scope")
    results={}
    with (COLLECTION/"collection.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for name,func in (("dividend",lambda:dividends(days)),("namechange",namechanges),("financial",financial)):
            try:results[name]=func()
            except Exception as e:results[name]={"status":"BLOCKED","reason":type(e).__name__.upper()}
    print(json.dumps({"status":"OOS_SOURCE_HANDOFF","formal_backtest_ready":False,"results":results},ensure_ascii=False,indent=2))
if __name__=="__main__":main()
