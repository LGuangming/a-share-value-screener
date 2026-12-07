#!/usr/bin/env python3
"""Audit 2026 listing snapshot and factor transitions with the 2025 final market partition.
Listing evidence is descriptive, not a historical ST decision or corporate-action ledger.
"""
from collections import Counter
from datetime import date
from pathlib import Path
from math import isfinite,isclose
import os,sys,json
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener.technical_research import sha256,write_new
WORK=Path("/var/lib/ashare-generic-research-work/issue-6841906624/output")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def parse(v):
    if not v:return None
    s=str(v).replace("-","")
    if len(s)!=8 or not s.isdigit():raise ValueError("invalid snapshot date")
    return date(int(s[:4]),int(s[4:6]),int(s[6:]))
def main():
    ip=WORK/"market-build-receipts.json"
    need(sha256(ip)=="115590a2eb08684dde5fe5a013a98310bd572f824e7bbc5864e181bb8332370a","market build identity")
    idx=read(ip);need(len(idx)==223,"daily scope")
    cal=SRC/"backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json"
    need(sha256(cal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","calendar")
    days=read(cal)["sessions"];need(set(days)==set(idx),"date coverage")
    cfg=read(Path("/etc/ashare-control/maintenance.json"));sp=Path(cfg["archive"])/"a-share-backtest/01_raw_data/stock_basic/stock_basic_snapshot.json"
    sh="e50b8f9fcd0a5d95aa779d6ecf1502c0f880970fd0b0b64aafd992e46ac0be15"
    need(sha256(sp)==sh,"stock snapshot identity")
    doc=read(sp);need(doc["status"]=="current_snapshot_not_historical","snapshot scope")
    stock={r["ts_code"]:r for r in doc["records"]}
    need(len(stock)==len(doc["records"])==5924,"snapshot grain")
    refroot=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
    prior=read(refroot/"i4-v1-delisting-stress/run.json")
    need(prior["run_id"]=="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d","reference run")
    oldcfg=read(Path("/etc/ashare-control/h1-v5.json"));oldroot=Path(oldcfg["market"]);oldrel="year=2025/month=12"
    h=next(r for r in prior["inputs"] if r["partition"]==oldrel)
    marker=oldroot/oldrel/"manifest.json";need(sha256(marker)==h["market_receipt"],"2025 receipt")
    old=read(marker);oldfile=bt04.output_file(oldroot,marker.parent,old["outputs"]["market"],"market")
    need(sha256(oldfile)==h["market"],"2025 market")
    db=bt04.connect(OUT);listing=Counter();events={};event_counts=Counter();codes=set();details={};previous={};prior_session=date(2025,12,31)
    try:
        # Use the last observed bar per code in December, not just the final day.
        for c,d,f in db.execute("""SELECT ts_code,trade_date,adj_factor FROM read_parquet(?,hive_partitioning=false)
              WHERE regexp_full_match(ts_code,?) AND factor_valid
              QUALIFY row_number() OVER(PARTITION BY ts_code ORDER BY trade_date DESC)=1""",[str(oldfile),bt04.MAIN_SQL]).fetchall():
            previous[c]=(d,f)
        nseed=len(previous)
        for ds in days:
            d=date.fromisoformat(ds);root=WORK/"market";mp=root/f"year=2026/month={d.month:02d}/day={d:%Y%m%d}/manifest.json"
            need(sha256(mp)==idx[ds],"2026 receipt")
            m=read(mp);need(m["snapshot_manifest_sha256"]=="41c860434f416b30a1e1a2b8cba55aede887cec539fed7967d3290ecafd0f31b","snapshot provenance")
            f=bt04.output_file(root,mp.parent,m["outputs"]["market"],"market")
            dc=Counter()
            for c,t,adj,ok in db.execute("SELECT ts_code,trade_date,adj_factor,factor_valid FROM read_parquet(?,hive_partitioning=false) WHERE regexp_full_match(ts_code,?)",[str(f),bt04.MAIN_SQL]).fetchall():
                need(t==d and ok and isfinite(adj) and adj>0,"market grain")
                codes.add(c);r=stock.get(c)
                status="SNAPSHOT_MISSING"
                if r:
                    try:
                        lo,hi=parse(r.get("list_date")),parse(r.get("delist_date"))
                        if lo is None or (hi and hi<lo):status="INVALID_LISTING_DATES"
                        elif d<lo:status="BEFORE_LISTING"
                        elif hi and d>=hi:status="AT_OR_AFTER_DELISTING"
                        else:status="WITHIN_SNAPSHOT_LISTING_DATES_NOT_CERTIFIED"
                    except ValueError:status="INVALID_LISTING_DATES"
                dc[status]+=1;listing[status]+=1
                p=previous.get(c)
                if p is None:event_counts["NO_PRIOR_OBSERVATION"]+=1
                elif not isclose(p[1],adj,rel_tol=1e-9):
                    kind="ADJACENT_SESSION_FACTOR_CHANGE" if p[0]==prior_session else "GAP_FACTOR_CHANGE"
                    event_counts[kind]+=1
                    events[c+"_"+d.strftime("%Y%m%d")]={"category":kind,"prior_date":p[0].isoformat(),"before_factor":p[1],"after_factor":adj,"ratio":adj/p[1]}
                previous[c]=(d,adj)
            details[ds]=dict(dc);prior_session=d
        need(sum(listing.values())==710764 and len(codes)==3212,"listing coverage")
        need(sha256(sp)==sh and sha256(ip)=="115590a2eb08684dde5fe5a013a98310bd572f824e7bbc5864e181bb8332370a","inputs unchanged")
    finally:db.close()
    p=OUT/"listing-factor-evidence.json";write_new(p,{"listing_by_day":details,"factor_changes":events})
    write_new(OUT/"report.json",{"status":"OOS_LISTING_AND_FACTOR_EVIDENCE_NOT_CERTIFIED","formal_backtest_ready":False,
        "mainboard_rows":710764,"mainboard_codes":3212,"listing_classification":dict(listing),"factor_transitions":dict(event_counts),
        "factor_change_events":len(events),"factor_change_dates":len({k.split("_")[1] for k in events}),
        "prior_december_seed_codes":nseed,"stock_snapshot_sha256":sh,"detail_sha256":sha256(p),
        "st_certified_rows":0,"dividend_settlement_certified":False,"api_requests":0})
if __name__=="__main__":main()
