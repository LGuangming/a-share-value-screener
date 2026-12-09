#!/usr/bin/env python3
"""Local, read-only FIN20 -> OOS financial event handoff. No provider or DB writes.
Pass the already-reviewed FIN20 snapshot and its exact manifest SHA256.
Only the versions/calendar tables are read; no latest-only finance substitution.
"""
import argparse,json,os,pwd,sys,tempfile,shutil,re,stat
from datetime import date
from pathlib import Path
from collections import Counter,defaultdict
SRC=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(SRC/"backend"))
from value_screener import fundamental_backtest_signals as fs,backtest_financial_daily as fd
from value_screener.technical_research import sha256,write_new
from value_screener import bt04_research as bt04
DEST=Path("/var/lib/ashare-research-work/oos-2026-financial-events-v1")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def trusted(p):
    need(p.resolve(strict=True)==p,"noncanonical trusted path")
    for x in (p,*p.parents):
        s=x.stat();need(s.st_uid==0 and not s.st_mode&0o022,"untrusted administrative path")
def export(root,expected,stage):
    mp=root/"manifest.json";need(sha256(mp)==expected,"manifest identity")
    m=read(mp);need(m["state"]=="financial_snapshot_staged_not_pit_certified" and m["pit_certified"] is False,"FIN20 schema")
    cutoff=date.fromisoformat(m["asof"]);need(cutoff>=date(2026,10,31),"financial source too old")
    layer=m["layers"]["ledger"];files={};seen={}
    for table in ("versions","calendar"):
        t=layer["tables"][table];ps=[]
        for part in t["partitions"]:
            for item in part["files"]:
                q=root/item["path"]
                need(q.is_relative_to(root) and q.resolve()==q and q.is_file() and q.stat().st_size==item["bytes"] and sha256(q)==item["sha256"],"FIN20 source file")
                need(q not in seen,"duplicate file");seen[q]=item["sha256"];ps.append(str(q))
        need(ps,"missing ledger table");files[table]=ps
    db=bt04.connect(stage)
    try:
        for t in files:
            n=db.execute("SELECT count(*) FROM read_parquet(?,hive_partitioning=false)",[files[t]]).fetchone()[0]
            need(n==layer["tables"][t]["rows"],"ledger row count")
        cal=defaultdict(set)
        for c,period,actual in db.execute("SELECT code,period,actual_date FROM read_parquet(?,hive_partitioning=false) WHERE period >= '20240930'",[files["calendar"]]).fetchall():
            d=fd.parsed(actual)
            if d is not None and d<=cutoff:cal[(c,period)].add(d)
        coverage={};exports={}
        for kind in fs.FIELDS:
            cur=db.execute("SELECT code,payload FROM read_parquet(?,hive_partitioning=false) WHERE api=? AND period >= '20240930' AND period <= '20260930' AND regexp_full_match(code,?) ORDER BY code,period,candidate_date,row_hash",[files["versions"],kind,bt04.MAIN_SQL])
            counts=Counter();codes=defaultdict(set);last=None;rows=[];target=stage/(kind+"-events.jsonl")
            with target.open("x") as f:
                def flush(c,rs):
                    if not rs:return
                    for available,period,disclosed,version,status,*metrics in fs.enriched_events(rs,kind,cal):
                        if available>date(2026,12,4) or available>cutoff:continue
                        record={"ts_code":c,"available":available.isoformat(),"period":period.isoformat() if period else None,"disclosed":disclosed.isoformat() if disclosed else None,"version":version,"status":status,**dict(zip(fs.FIELDS[kind],metrics))}
                        f.write(json.dumps(record,allow_nan=False,separators=(",",":"))+"\n")
                        counts[status]+=1
                        if status==fs.VALID and period:codes[period.strftime("%Y%m%d")].add(c)
                while batch:=cur.fetchmany(2048):
                    for c,payload in batch:
                        if last is not None and c!=last:flush(last,rows);rows=[]
                        last=c;row=json.loads(payload);need(row["ts_code"]==c,"payload code");rows.append(row)
                if last is not None:flush(last,rows)
            coverage[kind]={"statuses":dict(counts),"codes_by_period":{p:len(v) for p,v in sorted(codes.items())}}
            exports[kind]={"path":target.name,"sha256":sha256(target),"rows":sum(counts.values())}
        need(sha256(mp)==expected and all(sha256(q)==h for q,h in seen.items()),"input drift")
        report={"schema":"oos-fin20-financial-events-v1","formal_backtest_ready":False,"pit_certified":False,"source_manifest_sha256":expected,"source_cutoff":cutoff.isoformat(),"holdout_end":"2026-12-04","full_holdout_cutoff":cutoff>=date(2026,12,4),"coverage":coverage,"files":exports}
        write_new(stage/"snapshot-manifest.json",report)
    finally:db.close()
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("snapshot",type=Path);p.add_argument("manifest_sha256");p.add_argument("--publish",action="store_true");a=p.parse_args()
    need(os.geteuid()==0 and re.fullmatch("[0-9a-f]{64}",a.manifest_sha256),"local administrator and pinned manifest")
    root=a.snapshot;trusted(root);trusted(root/"manifest.json");trusted(SRC)
    need(root.is_relative_to(Path("/opt/ashare/archive/a-share-backtest/financial_snapshots")),"only managed FIN20 snapshots")
    need(not DEST.exists() and not DEST.is_symlink(),"existing immutable snapshot; inspect instead of overwrite")
    stage=Path(tempfile.mkdtemp(prefix=".oos-financial-",dir=DEST.parent))
    try:
        report=export(root,a.manifest_sha256,stage)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        required=("20250930","20251231","20260331","20260630","20260930")
        need(all(report["coverage"][k]["codes_by_period"].get(p,0)>0 for k in fs.FIELDS for p in required),"missing required report periods")
        if not a.publish:
            print("PREFLIGHT ONLY; no research snapshot installed");return
        install(stage)
    finally:
        if stage.exists():shutil.rmtree(stage)

def install(stage):
    need(not DEST.exists() and not DEST.is_symlink(),"existing immutable snapshot; inspect instead of overwrite")
    gid=pwd.getpwnam("ashare-research").pw_gid
    for item in stage.iterdir():
        need(item.is_file() and not item.is_symlink(),"unexpected staging file")
        os.chown(item,0,gid);item.chmod(0o440)
    os.chown(stage,0,gid);stage.chmod(0o550);stage.rename(DEST)
    print("FIN20 EVENTS INSTALLED")
if __name__=="__main__":main()
