#!/usr/bin/env python3
"""Check frozen calendar against the raw snapshot and isolate invalid price-limit evidence."""
from collections import Counter
from datetime import date
from pathlib import Path
import json,os,sys,math
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
ROOT=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-raw-v1"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener.technical_research import sha256,write_new
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def main():
    mp=ROOT/"snapshot-manifest.json";mh="41c860434f416b30a1e1a2b8cba55aede887cec539fed7967d3290ecafd0f31b"
    need(sha256(mp)==mh,"snapshot identity")
    doc=read(mp);cal=SRC/"backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json";expected=set(read(cal)["sessions"])
    need(len(expected)==223,"calendar count")
    files={(e["dataset"],e["date"]):e for e in doc["files"]}
    need(len(files)==1115,"file grain")
    for ds in ("daily_prices","daily_basic","adj_factor","stk_limit","suspend_d"):
        observed={d for k,d in files if k==ds}
        need(observed==expected,"scheduled calendar mismatch")
    def checked(ds,d):
        e=files[ds,d];p=ROOT/e["path"]
        need(sha256(p)==e["sha256"],"raw identity")
        return str(p)
    db=bt04.connect(OUT);counts=Counter();scope=Counter();details={};affected=set()
    try:
        for d in sorted(expected):
            l,p,s=[checked(ds,d) for ds in ("stk_limit","daily_prices","suspend_d")]
            rows=db.execute("""SELECT l.ts_code,l.up_limit,l.down_limit,
                 p.ts_code IS NOT NULL AS has_bar,p.vol,p.open,p."close",
                 coalesce(s.n,0) AS notices,
                 regexp_full_match(l.ts_code,?) AS mainboard
              FROM read_parquet(?,hive_partitioning=false) l
              LEFT JOIN read_parquet(?,hive_partitioning=false) p USING(ts_code)
              LEFT JOIN (SELECT ts_code,count(*) n FROM read_parquet(?,hive_partitioning=false) GROUP BY ts_code) s USING(ts_code)
              WHERE l.up_limit IS NULL OR l.down_limit IS NULL OR NOT isfinite(l.up_limit) OR NOT isfinite(l.down_limit)
                    OR l.down_limit<=0 OR l.up_limit<l.down_limit""",[bt04.MAIN_SQL,l,p,s]).fetchall()
            for code,up,down,bar,vol,o,c,notices,main in rows:
                category=("NULL_LIMIT" if up is None or down is None else "NONFINITE_LIMIT" if not math.isfinite(up) or not math.isfinite(down) else "NONPOSITIVE_DOWN_LIMIT" if down<=0 else "INVERTED_LIMIT")
                counts[category]+=1;scope["MAINBOARD" if main else "NON_MAINBOARD"]+=1
                if main and bar:scope["MAINBOARD_WITH_BAR"]+=1
                if main and bar and vol is not None and vol>0:scope["MAINBOARD_WITH_POSITIVE_VOLUME"]+=1
                if not bar:scope["WITHOUT_DAILY_BAR"]+=1
                if notices:scope["WITH_SUSPENSION_NOTICE"]+=1
                affected.add(d)
                details[code+"_"+d.replace("-","")]={"category":category,"mainboard":main,"has_daily_bar":bar,"suspension_notices":notices,
                    "up_limit":up if up is not None and math.isfinite(up) else None,"down_limit":down if down is not None and math.isfinite(down) else None}
    finally:db.close()
    need(len(details)==sum(counts.values())==73 and len(affected)==72,"prior anomaly reconciliation")
    p=OUT/"limit-evidence.json";write_new(p,details)
    write_new(OUT/"report.json",{"status":"SCHEDULED_CALENDAR_MATCH_LIMIT_REVIEW_NOT_CERTIFIED","formal_backtest_ready":False,
       "scheduled_sessions":223,"all_five_datasets_match_sse_schedule":True,"calendar_sha256":sha256(cal),
       "unscheduled_closures_independently_verified":False,"invalid_limit_rows":73,"affected_sessions":72,
       "classification":dict(counts),"affected_scope":dict(scope),"detail_sha256":sha256(p),"invalid_limits_released":0})
if __name__=="__main__":main()
