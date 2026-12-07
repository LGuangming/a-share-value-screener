#!/usr/bin/env python3
"""Identify reusable security and dividend evidence using only known configured data roots."""
from pathlib import Path
from datetime import date
from collections import Counter
import os,json,sys,re
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
ROOT=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-raw-v1"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04,bt05_dividend_capture as cap
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def main():
    mp=ROOT/"snapshot-manifest.json";need(sha256(mp)=="41c860434f416b30a1e1a2b8cba55aede887cec539fed7967d3290ecafd0f31b","snapshot")
    manifest=read(mp)
    cal=SRC/"backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json"
    need(sha256(cal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","calendar")
    days=[date.fromisoformat(x) for x in read(cal)["sessions"]]
    files=[]
    for e in manifest["files"]:
        if e["dataset"]=="daily_prices":
            p=ROOT/e["path"];need(sha256(p)==e["sha256"],"market identity");files.append(str(p))
    need(len(files)==223,"price coverage")
    db=bt04.connect(OUT)
    try:
        codes={r[0] for r in db.execute("SELECT DISTINCT ts_code FROM read_parquet(?,hive_partitioning=false) WHERE regexp_full_match(ts_code,?)",[files,bt04.MAIN_SQL]).fetchall()}
    finally:db.close()
    stats={"mainboard_codes":len(codes),"maintenance_config_readable":False,"stock_snapshot_status":"NOT_CHECKED","namechange_capture_status":"NOT_CHECKED"}
    details={"mainboard_codes":sorted(codes),"capture_groups":{}}
    try:
        cfg=read(Path("/etc/ashare-control/maintenance.json"))
        stats["maintenance_config_readable"]=True
    except (PermissionError,FileNotFoundError):
        cfg=None
    if cfg is not None:
        # The trusted local maintenance config identifies these existing research inputs.
        stock=Path(cfg["archive"])/"a-share-backtest/01_raw_data/stock_basic/stock_basic_snapshot.json"
        try:
            d=read(stock);need(d["status"]=="current_snapshot_not_historical","stock snapshot schema")
            seen={r["ts_code"] for r in d["records"]};need(len(seen)==len(d["records"]),"stock snapshot grain")
            stats.update(stock_snapshot_status="READABLE_NOT_CERTIFIED",stock_snapshot_sha256=sha256(stock),stock_snapshot_codes=len(seen),stock_snapshot_mainboard_matches=len(codes&seen))
        except (PermissionError,FileNotFoundError,ValueError,KeyError) as e:stats["stock_snapshot_status"]=type(e).__name__.upper()
        evidence=Path(cfg["evidence"])
        try:
            groups=[p for p in evidence.iterdir() if not p.is_symlink() and p.is_dir() and re.fullmatch(r"capture=20\d{6}",p.name)]
            stats["namechange_capture_status"]="INVENTORIED_NOT_VALIDATED"
            stats["namechange_capture_groups"]=len(groups)
            best=0;union=set()
            for p in sorted(groups):
                matches={x.stem for x in p.iterdir() if x.suffix==".json" and not x.is_symlink() and x.is_file()}&codes
                union|=matches;best=max(best,len(matches))
                details["capture_groups"][p.name]={"matched_codes":len(matches),"codes":sorted(matches)}
            stats["namechange_best_single_capture_matches"]=best
            stats["namechange_union_matches"]=len(union)
        except (PermissionError,FileNotFoundError) as e:stats["namechange_capture_status"]=type(e).__name__.upper()
    raw=Path("/var/lib/ashare-collection-work/dividend")
    dividend=Counter();div_days=[]
    for d in days:
        try:
            r=cap.receipt(raw,d)
            if r is None:dividend["MISSING"]+=1
            else:dividend["VALIDATED"]+=1;div_days.append(d.isoformat())
        except (PermissionError,FileNotFoundError,ValueError,KeyError,TypeError) as e:dividend[type(e).__name__.upper()]+=1
    details["validated_dividend_days"]=div_days
    path=OUT/"security-dividend-inventory.json";write_new(path,details)
    write_new(OUT/"report.json",{"status":"OOS_SECURITY_DIVIDEND_INPUT_INVENTORY_NOT_CERTIFIED","formal_backtest_ready":False,
        "scheduled_sessions":len(days),"security_inventory":stats,"dividend_receipts":dict(dividend),"detail_sha256":sha256(path),
        "namechange_content_validated":False,"api_requests":0})
if __name__=="__main__":main()
