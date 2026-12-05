#!/usr/bin/env python3
"""Batch evidence inventory, no releases or changes to source data."""
from collections import Counter,defaultdict
from datetime import date
from bisect import bisect_left
import json,os,sys
from pathlib import Path
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]); OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap
from value_screener import bt05_dividend_reconcile as rec
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def daynum(d):return int(d.strftime("%Y%m%d"))
def main():
    ref=read(WORK/"i4-v1-delisting-stress/run.json")
    p=WORK/"settlement-v5/dividend-candidates.json"
    need(sha256(p)==ref["action_input_sha256"],"candidate identity")
    doc=read(p)
    cfg=read(Path("/etc/ashare-control/h1-v5.json")); cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==cfg["calendar_sha256"]==doc["calendar_sha256"],"calendar identity")
    days=bt04.read_calendar(cal,date.fromisoformat(doc["warmup"]),date.fromisoformat(doc["through"]))
    ix={d:i for i,d in enumerate(days)}
    targets=[x for x in doc["events"] if x["kind"]=="blocked"]
    need(len(targets)==doc["counts"]["blocked"]==259,"blocked count")
    codes=sorted({x["code"] for x in targets})
    db=bt04.connect(OUT)
    bars=defaultdict(dict); susp=defaultdict(dict); resume=Counter()
    try:
        mf,sf,refs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),days)
        need(refs==doc["market_inputs"]==ref["inputs"],"market identity")
        for (rel,ds),mp,h in zip(bt04.expected(days).items(),mf,refs):
            mr=Path(cfg["market"]);m=read(mr/rel/"manifest.json")
            ep=bt04.output_file(mr,mr/rel,m["outputs"]["suspension_events"],"suspension_events")
            need(sha256(ep)==h["events"],"event identity")
            for code,d,c,f,fok,ok,v,n in db.execute('''SELECT ts_code,trade_date,"close",adj_factor,factor_valid,ohlcv_valid,vol,suspend_event_count
                 FROM read_parquet(?) WHERE ts_code IN (SELECT unnest(?::VARCHAR[]))''',[mp,codes]).fetchall():
                need(d not in bars[code],"duplicate bar")
                bars[code][d]=(c,f,fok,ok,v,n)
            for code,d,ns,nr,no in db.execute('''SELECT ts_code,trade_date,
                count(*) FILTER(WHERE suspend_type='S'),count(*) FILTER(WHERE suspend_type='R'),
                count(*) FILTER(WHERE suspend_type IS NULL OR suspend_type NOT IN ('S','R'))
                FROM read_parquet(?) WHERE ts_code IN (SELECT unnest(?::VARCHAR[])) GROUP BY ts_code,trade_date''',[str(ep),codes]).fetchall():
                susp[code][d]=(ns,nr,no)
            row=db.execute('''WITH e AS (SELECT ts_code,trade_date,
                count(*) FILTER(WHERE suspend_type='S') AS suspend_n,count(*) FILTER(WHERE suspend_type='R') AS resume_n,
                count(*) FILTER(WHERE suspend_type IS NULL OR suspend_type NOT IN ('S','R')) AS other_n
                FROM read_parquet(?) GROUP BY ts_code,trade_date)
                SELECT count(*) FILTER(WHERE resume_n>0),count(*) FILTER(WHERE resume_n>0 AND suspend_n=0 AND other_n=0),
                count(*) FILTER(WHERE resume_n>0 AND suspend_n=0 AND other_n=0 AND m.vol>0 AND m.ohlcv_valid AND m.limits_valid),
                count(*) FILTER(WHERE resume_n>0 AND suspend_n=0 AND other_n=0 AND m.vol>0 AND m.ohlcv_valid AND m.limits_valid AND m.suspend_event_count>0)
                FROM e LEFT JOIN read_parquet(?) m USING(ts_code,trade_date) WHERE regexp_full_match(e.ts_code,?)''',[str(ep),mp,bt04.MAIN_SQL]).fetchone()
            for k,v in zip(("resume_keys","resume_only_keys","resume_only_valid_bars","resume_only_valid_bars_currently_blocked"),row):resume[k]+=v
    finally:db.close()
    raw=Path("/var/lib/ashare-collection-work/dividend")
    divrefs={x["day"]:x for x in doc["dividend_inputs"]}
    archive={}; valid_days={c:sorted(d for d,r in b.items() if r[2] and r[3] and r[4]>0 and r[1] is not None and r[1]>0) for c,b in bars.items()}
    reasons=Counter(); classes=Counter(); byyear=defaultdict(Counter); detail={}
    focus={}
    for e in targets:
        c=e["code"];d=date.fromisoformat(e["ex"]); i=ix[d]
        if d not in archive:
            m,rows=cap.receipt(raw,d); h=divrefs[d.isoformat()]
            need(m["sha256"]==h["data"] and sha256(cap.folder(raw,d)/"manifest.json")==h["receipt"],"dividend identity")
            archive[d]=rows
        rawrows=[r for r in archive[d] if r["ts_code"]==c]
        impl=[r for r in rawrows if r["div_proc"]=="实施"]
        equivalent,hashes=rec.equivalent_implementation(rawrows)
        vd=valid_days.get(c,[]);j=bisect_left(vd,d);prev=vd[j-1] if j else None
        before=bars[c].get(prev);after=bars[c].get(d)
        gap=days[ix[prev]+1:i] if prev is not None else []
        factor_ok=bool(before and after and after[2] and after[1] and after[1]>0)
        ratio=after[1]/before[1] if factor_ok else None
        delta=after[1]-before[1] if factor_ok else None
        ss=susp[c].get(d,(0,0,0))
        covered=bool(gap) and all(susp[c].get(t,(0,0,0))[0]>0 and t not in bars[c] for t in gap)
        if not rawrows and factor_ok and not gap and 0<abs(delta)<=.000100000001:
            group="ONE_TICK_FACTOR_NO_DIVIDEND"
        elif covered and ss[0]==0 and ss[1]>0 and ss[2]==0 and not rawrows and factor_ok:
            group="RESUME_GAP_NO_DIVIDEND"
        elif impl and equivalent is None:
            group="CONFLICTING_IMPLEMENTATION"
        elif impl:
            group="IMPLEMENTATION_NEEDS_RECONCILIATION"
        elif not factor_ok:
            group="MISSING_FACTOR_OR_BAR"
        elif not rawrows:
            group="OTHER_FACTOR_CHANGE_NO_DIVIDEND"
        else:
            group="NO_IMPLEMENTED_DIVIDEND"
        reason=e["reason"].upper()
        reasons[reason]+=1;classes[group]+=1;byyear[str(d.year)][group]+=1
        row={"event_date":daynum(d),"candidate_id":e["id"],"original_reason":reason,"classification":group,
             "last_trade_date":daynum(prev) if prev else None,"gap_sessions":len(gap),"all_gap_sessions_suspended":covered,
             "before_factor":before[1] if before else None,"after_factor":after[1] if after else None,
             "factor_ratio":ratio,"factor_delta":delta,"prior_close":before[0] if before else None,
             "raw_rows":len(rawrows),"implemented_rows":len(impl),"implementation_versions":len(hashes),
             "event_suspend_count":ss[0],"event_resume_count":ss[1],"event_other_count":ss[2]}
        k=c+"_"+str(daynum(d));detail[k]=row
        if c in {"000088.SZ","601015.SH","000717.SZ","603990.SH"}:focus[k]=row
    need(len(detail)==259 and sum(classes.values())==259,"inventory coverage")
    need(sha256(p)==ref["action_input_sha256"],"candidate changed")
    full=OUT/"action-inventory.json";write_new(full,detail)
    write_new(OUT/"report.json",{"status":"BATCH_ACTION_INVENTORY_NOT_CERTIFIED","formal_backtest_ready":False,
        "blocked_events":259,"distinct_securities":len(codes),"verified_dividend_dates":len(archive),
        "source_partitions":len(refs),"original_reasons":dict(reasons),"classification":dict(classes),
        "by_year":{k:dict(v) for k,v in byyear.items()},"resume_audit":dict(resume),
        "detail_sha256":sha256(full),"focus_events":focus})
if __name__=="__main__":main()
