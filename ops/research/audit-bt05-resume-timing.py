#!/usr/bin/env python3
"""Inventory resume event timing without authorizing trades."""
from collections import Counter
from datetime import date
from pathlib import Path
import json,os,sys,re
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]); OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def timing_bucket(value):
    if value is None or not str(value).strip():return "MISSING_TIMING"
    s=str(value).strip().replace("：",":")
    times=re.findall(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)",s)
    if not times:return "NONCLOCK_TEXT"
    mins=[int(h)*60+int(m) for h,m in times]
    if any(t<0 or t>=1440 for t in mins):return "INVALID_CLOCK"
    if min(mins)==570 and max(mins)==570:return "OPEN_CLOCK_ONLY"
    if min(mins)>=570 and max(mins)>570:return "INTRADAY_OR_RANGE"
    return "OTHER_CLOCK"
def main():
    ref=read(WORK/"i4-v1-delisting-stress/run.json");cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==cfg["calendar_sha256"],"calendar identity")
    sc=read(WORK/"settlement-v5/signals/run.json")
    days=bt04.read_calendar(cal,date.fromisoformat(sc["warmup"]),date.fromisoformat(sc["end"]))
    db=bt04.connect(OUT); counts=Counter();details={}
    try:
        mf,sf,refs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),days)
        need(refs==ref["inputs"],"market identity")
        for (rel,_),mp,h in zip(bt04.expected(days).items(),mf,refs):
            mr=Path(cfg["market"]);m=read(mr/rel/"manifest.json")
            ep=bt04.output_file(mr,mr/rel,m["outputs"]["suspension_events"],"suspension_events")
            need(sha256(ep)==h["events"],"event identity")
            cols={r[0] for r in db.execute("DESCRIBE SELECT * FROM read_parquet(?)",[str(ep)]).fetchall()}
            timing="CAST(suspend_timing AS VARCHAR)" if "suspend_timing" in cols else "CAST(NULL AS VARCHAR)"
            counts["timing_column_partitions"]+=int("suspend_timing" in cols)
            rows=db.execute(f'''WITH e AS (SELECT ts_code,trade_date,
                count(*) FILTER(WHERE suspend_type='S') AS suspend_n,
                count(*) FILTER(WHERE suspend_type='R') AS resume_n,
                count(*) FILTER(WHERE suspend_type IS NULL OR suspend_type NOT IN ('S','R')) AS other_n,
                min({timing}) FILTER(WHERE suspend_type='R') AS timing_first,
                max({timing}) FILTER(WHERE suspend_type='R') AS timing_last,
                count({timing}) FILTER(WHERE suspend_type='R') AS timing_n
                FROM read_parquet(?) GROUP BY ts_code,trade_date)
                SELECT e.ts_code,e.trade_date,e.resume_n,e.timing_first,e.timing_last,e.timing_n
                FROM e JOIN read_parquet(?) m USING(ts_code,trade_date)
                WHERE regexp_full_match(e.ts_code,?) AND resume_n>0 AND suspend_n=0 AND other_n=0
                AND m.vol>0 AND m.ohlcv_valid AND m.limits_valid AND m.suspend_event_count>0''',[str(ep),mp,bt04.MAIN_SQL]).fetchall()
            for code,d,n,first,last,timing_n in rows:
                bucket="CONFLICTING_OR_PARTIAL_TIMING" if first!=last or (timing_n not in (0,n)) else timing_bucket(first)
                counts[bucket]+=1;key=code+"_"+d.strftime("%Y%m%d")
                need(key not in details,"duplicate resume key")
                details[key]={"bucket":bucket,"timing_raw":first,"timing_last":last,"event_count":n}
        need(len(details)==2086,"resume coverage")
        _,_,checked=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),days)
        need(checked==refs,"source changed")
    finally:db.close()
    out=OUT/"resume-timing-detail.json";write_new(out,details)
    write_new(OUT/"report.json",{"status":"RESUME_TIMING_AUDIT_NOT_CERTIFIED","formal_backtest_ready":False,
        "resume_keys":len(details),"timing_classification":dict(counts),"detail_sha256":sha256(out),
        "opening_execution_authorized":False,"source_data_modified":False})
if __name__=="__main__":main()
