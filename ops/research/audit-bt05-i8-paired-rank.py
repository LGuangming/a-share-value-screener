#!/usr/bin/env python3
"""I8: frozen-signal rank/forward-open diagnostic, NOT a portfolio backtest."""
import json,os,sys
from datetime import date
from pathlib import Path
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]); OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04,bt05_research as bt05
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def main():
    import duckdb
    ref=read(WORK/"i4-v1-delisting-stress/run.json")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    sig=WORK/"settlement-v5/signals"; sc=read(sig/"run.json")
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sc["run_id"]==ref["bt04_run_id"] and bt05.identity({k:v for k,v in sc.items() if k!="run_id"})==sc["run_id"],"signal identity")
    need(sha256(cal)==cfg["calendar_sha256"]==sc["calendar_sha256"],"calendar identity")
    days=bt04.read_calendar(cal,date.fromisoformat(sc["warmup"]),date.fromisoformat(sc["end"]))
    temp=OUT/"temp";temp.mkdir()
    db=duckdb.connect(str(OUT/"diagnostic.duckdb"),config={"threads":"1","memory_limit":"384MB","temp_directory":str(temp),"preserve_insertion_order":"false"})
    results={}
    try:
        mf,sf,refs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),days)
        need(refs==sc["inputs"]==ref["inputs"],"source identity")
        hashes=bt05.signal_store(db,sig,sc,days)
        need(hashes==ref["signals"],"signal shard identity")
        db.execute("CREATE TEMP TABLE calendar AS SELECT unnest(?::DATE[]) d,unnest(?::INTEGER[]) ix",[days,list(range(len(days)))])
        db.execute('''CREATE TABLE bars AS SELECT ts_code code,ix,open price,adj_factor factor,
           (vol>0 AND suspend_event_count=0 AND limits_valid AND up_limit IS NOT NULL AND open<up_limit-1e-7) buyok,
           (vol>0 AND suspend_event_count=0 AND limits_valid AND down_limit IS NOT NULL AND open>down_limit+1e-7) sellok
           FROM read_parquet(?,hive_partitioning=false) JOIN calendar ON trade_date=d
           WHERE regexp_full_match(ts_code,?) AND factor_valid AND ohlcv_valid AND adj_factor>0
           AND open>0 AND isfinite(open) AND isfinite(adj_factor)''',[mf,bt04.MAIN_SQL])
        db.execute('''CREATE TEMP TABLE ranked AS SELECT strategy,code,ix,year(day) yr,r,n,
             CASE WHEN r<=5 THEN 'TOP' WHEN r>n-5 THEN 'BOTTOM' ELSE 'MID' END cohort
             FROM (SELECT *,row_number() OVER(PARTITION BY strategy,day ORDER BY score DESC,code) r,
             count(*) OVER(PARTITION BY strategy,day) n FROM signals)
             JOIN calendar ON day=d''')
        counts=dict(db.execute("SELECT strategy,count(*) FROM ranked GROUP BY strategy").fetchall())
        need(counts==read(sig/"summary.json")["signal_counts"],"signal count")
        for h in (5,10,20):
            # Same dates, both baskets fixed before forward availability is known.
            # Report full 5+5 matched cases separately from incomplete outcomes.
            query=f'''WITH w AS (
                SELECT code,ix,lead(ix,1) OVER z eix,lead(ix,{h+1}) OVER z xix,
                lead(price,1) OVER z ep,lead(price,{h+1}) OVER z xp,
                lead(buyok,1) OVER z eb,lead(sellok,{h+1}) OVER z xs,
                min(factor) OVER (PARTITION BY code ORDER BY ix ROWS BETWEEN CURRENT ROW AND {h+1} FOLLOWING) fmin,
                max(factor) OVER (PARTITION BY code ORDER BY ix ROWS BETWEEN CURRENT ROW AND {h+1} FOLLOWING) fmax
                FROM bars WINDOW z AS(PARTITION BY code ORDER BY ix)
            ), obs AS (
                SELECT r.strategy,r.ix,r.yr,r.n,r.cohort,
                    CASE WHEN eix=r.ix+1 AND xix=r.ix+{h+1} AND eb AND xs AND fmin=fmax
                    THEN xp/ep-1 ELSE NULL END ret
                FROM ranked r LEFT JOIN w USING(code,ix)
                WHERE n>=10 AND cohort IN ('TOP','BOTTOM')
            ), daily AS (
                SELECT strategy,ix,yr,n,count(ret) FILTER(WHERE cohort='TOP') top_valid,
                    count(ret) FILTER(WHERE cohort='BOTTOM') bottom_valid,
                    avg(ret) FILTER(WHERE cohort='TOP') top_ret,
                    avg(ret) FILTER(WHERE cohort='BOTTOM') bottom_ret
                FROM obs GROUP BY strategy,ix,yr,n
            ), paired AS (
                SELECT *,top_valid=5 AND bottom_valid=5 AS pair_complete,
                    bottom_ret-top_ret spread FROM daily
            )
            SELECT strategy,CASE WHEN GROUPING(yr)=1 THEN 'ALL' ELSE CAST(yr AS VARCHAR) END AS year_bucket,
                count(*),count(*) FILTER(WHERE pair_complete),
                avg(top_ret) FILTER(WHERE pair_complete),avg(bottom_ret) FILTER(WHERE pair_complete),
                avg(spread) FILTER(WHERE pair_complete),median(spread) FILTER(WHERE pair_complete),
                count(*) FILTER(WHERE pair_complete AND spread>0),
                sum(top_valid),sum(bottom_valid)
            FROM paired GROUP BY GROUPING SETS ((strategy),(strategy,yr))
            ORDER BY strategy,year_bucket'''
            out={}
            for strategy,period,eligible,matched,top,bottom,spread,median,wins,tvalid,bvalid in db.execute(query).fetchall():
                out.setdefault(strategy,{})[period]={"eligible_days":eligible,"complete_pair_days":matched,
                    "excluded_days":eligible-matched,"top5_mean":top,"bottom5_mean":bottom,
                    "bottom_minus_top_mean":spread,"bottom_minus_top_median":median,
                    "bottom_outperform_fraction":wins/matched if matched else None,
                    "top_valid_signals":int(tvalid),"bottom_valid_signals":int(bvalid)}
            results[str(h)]=out
            print("I8_PAIRED_HORIZON_DONE",h,flush=True)
        _,_,checked=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),days)
        need(checked==refs and sha256(cal)==sc["calendar_sha256"],"source changed")
        for sh in hashes:
            n=sh["shard"]
            need(sha256(sig/f"shard-{n:03d}.json")==sh["receipt"] and sha256(sig/f"shard-{n:03d}.jsonl")==sh["data"],"signal changed")
        write_new(OUT/"report.json",{"status":"I8_PAIRED_RANK_DIAGNOSTIC_NOT_CERTIFIED","formal_backtest_ready":False,
            "bt04_run_id":sc["run_id"],"signal_counts":counts,"results":results,
            "same_day_disjoint_top_bottom_five":True,"complete_baskets_only":True,"gross_price_only":True,"execution_portfolio_simulated":False,"fees_included":False,
            "factor_changes_excluded":True,"missing_sessions_excluded":True,"overlapping_observations":True})
    finally:db.close()
if __name__=="__main__":main()
