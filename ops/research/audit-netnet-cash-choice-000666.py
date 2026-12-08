#!/usr/bin/env python3
"""Check actual market and security rows and record-date ownership for documented cash choice."""
import json,os,sys
from pathlib import Path
from datetime import date
src=Path(os.environ["ASHARE_SOURCE_ROOT"]);out=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(src/"backend"))
from value_screener import bt04_research as bt04,bt05_research as bt05
from value_screener.technical_research import sha256,write_new
root=Path("/var/lib/ashare-generic-research-work/issue-6863755762/output/netnet_v1")
run=bt04.json_file(root/"run.json");summary=bt04.json_file(root/"summary.json")
rid="788b6bdc9095d946617a88b26090ba537755f1ae7cb41b011e4a7f269f7eb838"
assert run["run_id"]==summary["run_id"]==rid
code="000666.SZ";lo=date(2023,8,21);hi=date(2023,10,27)
positions=0;entry=None;ownership={};prior=None
for cp in summary["checkpoints"]:
    body,h=bt05.verify_checkpoint(root/cp["file"],rid,prior);assert h==cp["sha256"];prior=h
    for rec in body["records"]["netnet_v1"]:
        day=date.fromisoformat(rec["equity"]["day"])
        for a in rec["corporate_actions"]:
            if a["code"]==code and a["type"]=="ENTITLEMENT":positions=a["new_shares"]
        for f in rec["fills"]:
            if f["ts_code"]!=code:continue
            if f["side"]=="BUY":positions=f["shares"];entry=day
            elif f["side"]=="SELL":positions=0;entry=None
        if day in (date(2023,8,25),date(2023,8,31),date(2023,9,22),date(2023,10,13),date(2023,10,16),date(2023,10,26)):
            ownership["day_"+day.strftime("%Y%m%d")]={"shares":positions,"entry_day":int(entry.strftime("%Y%m%d")) if entry else None}
work=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
cfg=bt04.json_file(Path("/etc/ashare-control/h1-v5.json"))
source=bt04.json_file(work/"settlement-v5/signals/run.json")
cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
assert sha256(cal)==source["calendar_sha256"]==cfg["calendar_sha256"]
sessions=bt04.read_calendar(cal,date.fromisoformat(source["warmup"]),date.fromisoformat(source["end"]))
db=bt04.connect(out);rows={}
try:
    mf,sf,inputs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
    assert inputs==run["inputs"]==source["inputs"]
    for i,(_,ds) in enumerate(bt04.expected(sessions).items()):
        wanted=[d for d in ds if lo<=d<=hi]
        if not wanted:continue
        market={x[0]:x[1:] for x in db.execute('SELECT trade_date,"close",vol,ohlcv_valid,factor_valid,suspend_event_count FROM read_parquet(?,hive_partitioning=false) WHERE ts_code=? AND trade_date BETWEEN ? AND ?',[mf[i],code,wanted[0],wanted[-1]]).fetchall()}
        sec={x[0]:x[1:] for x in db.execute('SELECT trade_date,listing_evidence,historical_st_type FROM read_parquet(?,hive_partitioning=false) WHERE ts_code=? AND trade_date BETWEEN ? AND ?',[sf[i],code,wanted[0],wanted[-1]]).fetchall()}
        for d in wanted:
            m=market.get(d);s=sec.get(d)
            rows["day_"+d.strftime("%Y%m%d")]={"market_row":m is not None,"security_row":s is not None,"close":float(m[0]) if m and m[0] is not None else None,"volume":float(m[1]) if m and m[1] is not None else None,"ohlcv_valid":bool(m[2]) if m else None,"factor_valid":bool(m[3]) if m else None,"suspend_events":m[4] if m else None}
    _,_,after=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions);assert after==inputs
finally:db.close()
write_new(out/"report.json",{"status":"NETNET_CASH_CHOICE_EVIDENCE","formal_backtest_ready":False,"code":666,"ownership":ownership,"daily":rows,"official_exercise_price":9.24,"official_record_day":20230922,"official_exercise_first":20231013,"official_exercise_last":20231019,"official_delist_day":20231026})
