#!/usr/bin/env python3
"""Verify the root-created 2026 research snapshot; date inventory is not a trading calendar."""
from collections import Counter
from datetime import date
from pathlib import Path
import json,os,re,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
ROOT=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-raw-v1"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener.technical_research import sha256,write_new
DATASETS=("daily_prices","daily_basic","adj_factor","stk_limit","suspend_d")
REQUIRED={"daily_prices":("open","high","low","close","vol","amount"),
 "daily_basic":(),"adj_factor":("adj_factor",),"stk_limit":("up_limit","down_limit"),"suspend_d":("suspend_type",)}
def need(ok,msg):
    if not ok:raise ValueError(msg)
def report(**kw):write_new(OUT/"report.json",{"formal_backtest_ready":False,"api_requests":0,"source_modified":False,**kw})
def audit():
    manifest=ROOT/"snapshot-manifest.json"
    try:
        raw=manifest.read_bytes()
    except FileNotFoundError:
        report(status="SNAPSHOT_NOT_PRESENT",snapshot_verified=False);return
    except PermissionError:
        report(status="SNAPSHOT_PERMISSION_DENIED",snapshot_verified=False);return
    h=sha256(manifest);doc=json.loads(raw)
    need(doc["schema"]=="ashare-oos-raw-snapshot-v1" and doc["formal_backtest_ready"] is False,"snapshot schema")
    need(doc["sessions_observed"]==223 and doc["file_count"]==1115 and len(doc["files"])==1115,"manifest coverage")
    need(doc["first_date"]=="2026-01-05" and doc["last_date"]=="2026-12-04","manifest bounds")
    need(not ROOT.is_symlink() and not os.access(ROOT,os.W_OK) and not os.access(manifest,os.W_OK),"snapshot read-only")
    files={};days={k:set() for k in DATASETS};total=0
    for e in doc["files"]:
        ds=e["dataset"];d=date.fromisoformat(e["date"])
        need(ds in DATASETS and d.year==2026 and (ds,d) not in files,"manifest unique keys")
        rel=f"{ds}/year=2026/month={d.month:02d}/day={d:%Y%m%d}.parquet"
        need(e["path"]==rel,"exact partition path")
        p=ROOT/rel
        need(p.resolve()==p.absolute() and p.is_file() and not os.access(p,os.W_OK),"snapshot file read-only")
        need(p.stat().st_size==e["bytes"] and sha256(p)==e["sha256"],"snapshot bytes")
        total+=e["bytes"];files[ds,d]=p;days[ds].add(d)
    need(total==doc["total_bytes"] and all(len(ds)==223 for ds in days.values()) and len(set.intersection(*days.values()))==223,"coverage")
    need({p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.parquet")}=={p.relative_to(ROOT).as_posix() for p in files.values()},"unexpected snapshot parquet")
    stats={ds:Counter() for ds in DATASETS};detail={};issues=Counter();db=bt04.connect(OUT)
    try:
        for d in sorted(days["daily_prices"]):
            key=d.strftime("%Y%m%d");daily={}
            for ds in DATASETS:
                p=files[ds,d];f=str(p)
                cols={r[0]:r[1] for r in db.execute("DESCRIBE SELECT * FROM read_parquet(?,hive_partitioning=false)",[f]).fetchall()}
                required={"ts_code","trade_date",*REQUIRED[ds]}
                if not required<=cols.keys():
                    issues["MISSING_SCHEMA_COLUMNS"]+=1
                    daily[ds]={"missing_columns":sorted(required-cols.keys()),"schema":cols}
                    continue
                # Normalize only YYYYMMDD or ISO date; missing/malformed dates are rejected.
                date_expr="try_strptime(replace(cast(trade_date AS VARCHAR),'-',''),'%Y%m%d')::DATE"
                main=bt04.MAIN_SQL
                n,u,bad,main_n=db.execute(f"""SELECT count(*),count(DISTINCT ts_code),
                   count(*) FILTER(WHERE ts_code IS NULL OR NOT regexp_full_match(cast(ts_code AS VARCHAR),'[0-9]{{6}}[.][A-Z]{{2}}') OR {date_expr} IS DISTINCT FROM ?),
                   count(*) FILTER(WHERE regexp_full_match(ts_code,?))
                   FROM read_parquet(?,hive_partitioning=false)""",[d,main,f]).fetchone()
                # Multiple suspension notices on the same security/day are legitimate; exact duplicate rows are not.
                dup=(n-u if ds!="suspend_d" else n-db.execute("SELECT count(*) FROM (SELECT DISTINCT * FROM read_parquet(?,hive_partitioning=false))",[f]).fetchone()[0])
                checks={
                    "daily_prices":"open IS NULL OR high IS NULL OR low IS NULL OR \"close\" IS NULL OR vol IS NULL OR amount IS NULL OR NOT isfinite(open) OR NOT isfinite(high) OR NOT isfinite(low) OR NOT isfinite(\"close\") OR NOT isfinite(vol) OR NOT isfinite(amount) OR least(open,high,low,\"close\")<=0 OR high<greatest(open,low,\"close\") OR low>least(open,high,\"close\") OR vol<0 OR amount<0",
                    "adj_factor":"adj_factor IS NULL OR NOT isfinite(adj_factor) OR adj_factor<=0",
                    "stk_limit":"up_limit IS NULL OR down_limit IS NULL OR NOT isfinite(up_limit) OR NOT isfinite(down_limit) OR down_limit<=0 OR up_limit<down_limit",
                    "suspend_d":"suspend_type IS NULL OR suspend_type NOT IN ('S','R')",
                    "daily_basic":"FALSE"
                }[ds]
                invalid=db.execute(f"SELECT count(*) FROM read_parquet(?,hive_partitioning=false) WHERE {checks}",[f]).fetchone()[0]
                values={"rows":n,"unique_codes":u,"mainboard_rows":main_n,"invalid_keys":bad,"duplicate_rows_or_codes":dup,"invalid_required_values":invalid}
                if ds in ("daily_basic","adj_factor","stk_limit"):
                    dp=str(files["daily_prices",d])
                    missing,extra=[db.execute("""SELECT count(*) FROM (SELECT DISTINCT ts_code FROM read_parquet(?,hive_partitioning=false) WHERE regexp_full_match(ts_code,?)
                        EXCEPT SELECT DISTINCT ts_code FROM read_parquet(?,hive_partitioning=false))""",[a,main,b]).fetchone()[0] for a,b in ((dp,f),(f,dp))]
                    values.update(mainboard_price_keys_missing=missing,mainboard_extra_keys=extra)
                stats[ds].update(values);daily[ds]=values
                for k in ("invalid_keys","duplicate_rows_or_codes","invalid_required_values","mainboard_price_keys_missing"):
                    if values.get(k,0):issues[ds.upper()+"_"+k.upper()]+=1
                if ds!="suspend_d" and not n:issues[ds.upper()+"_EMPTY"]+=1
            detail[key]=daily
    finally:db.close()
    need(sha256(manifest)==h and all(sha256(files[e["dataset"],date.fromisoformat(e["date"])])==e["sha256"] for e in doc["files"]),"snapshot changed")
    p=OUT/"raw-quality-detail.json";write_new(p,detail)
    report(status="RAW_SNAPSHOT_CONTENT_AUDITED_NOT_CERTIFIED",snapshot_verified=True,files_verified=len(files),
        observed_sessions=223,total_bytes=total,snapshot_manifest_sha256=h,detail_sha256=sha256(p),
        datasets={k:dict(v) for k,v in stats.items()},issues_by_affected_date=dict(issues),
        independent_calendar_validated=False,raw_quality_clean=not bool(issues),security_evidence_ready=False,dividend_evidence_ready=False)
if __name__=="__main__":audit()
