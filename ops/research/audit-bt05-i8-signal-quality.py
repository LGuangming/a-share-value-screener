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
        db.execute('''CREATE TEMP TABLE ranked AS SELECT strategy,code,ix,year(day) yr,
             CASE WHEN r<=5 THEN 'TOP5' WHEN r<=20 THEN 'RANK6_20' ELSE 'RANK21_PLUS' END cohort
             FROM (SELECT *,row_number() OVER(PARTITION BY strategy,day ORDER BY score DESC,code) r FROM signals)
             JOIN calendar ON day=d''')
        for h in (5,10,20):
            # Entry T+1 open and exit H exchange sessions after entry. Require
            # exact consecutive valid bars and unchanged factor throughout, including signal day.
            # This excludes many real actions/gaps and measures gross price behavior only.
            query=f'''WITH w AS (
                SELECT code,ix,factor,lead(ix,1) OVER z eix,lead(ix,{h+1}) OVER z xix,
                lead(price,1) OVER z ep,lead(price,{h+1}) OVER z xp,
                lead(buyok,1) OVER z eb,lead(sellok,{h+1}) OVER z xs,
                min(factor) OVER (PARTITION BY code ORDER BY ix ROWS BETWEEN CURRENT ROW AND {h+1} FOLLOWING) fmin,
                max(factor) OVER (PARTITION BY code ORDER BY ix ROWS BETWEEN CURRENT ROW AND {h+1} FOLLOWING) fmax
                FROM bars WINDOW z AS(PARTITION BY code ORDER BY ix)
            ), obs AS (
                SELECT r.strategy,r.cohort,r.yr,CASE WHEN eix=r.ix+1 AND xix=r.ix+{h+1} AND eb AND xs AND fmin=fmax
                        THEN xp/ep-1 ELSE NULL END ret
                FROM ranked r LEFT JOIN w USING(code,ix)
            )
            SELECT strategy,cohort,count(*),count(ret),avg(ret),median(ret),
                   count(*) FILTER(WHERE ret>0),quantile_cont(ret,0.1),quantile_cont(ret,0.9)
            FROM obs GROUP BY strategy,cohort ORDER BY strategy,cohort'''
            out={}
            for strategy,cohort,n,valid,mean,median,wins,p10,p90 in db.execute(query).fetchall():
                out.setdefault(strategy,{})[cohort]={"signals":n,"valid_observations":valid,
                    "excluded_observations":n-valid,"mean_gross_return":mean,"median_gross_return":median,
                    "positive_fraction":wins/valid if valid else None,"p10":p10,"p90":p90}
            results[str(h)]=out
            print("I8_HORIZON_DONE",h,flush=True)
        counts=dict(db.execute("SELECT strategy,count(*) FROM ranked GROUP BY strategy").fetchall())
        for h,out in results.items():
            for k,c in counts.items():
                need(sum(x["signals"] for x in out[k].values())==c,"rank coverage")
        need(counts==read(sig/"summary.json")["signal_counts"],"signal count")
        _,_,checked=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),days)
        need(checked==refs and sha256(cal)==sc["calendar_sha256"],"source changed")
        for sh in hashes:
            n=sh["shard"]
            need(sha256(sig/f"shard-{n:03d}.json")==sh["receipt"] and sha256(sig/f"shard-{n:03d}.jsonl")==sh["data"],"signal changed")
        write_new(OUT/"report.json",{"status":"I8_SIGNAL_DIAGNOSTIC_NOT_CERTIFIED","formal_backtest_ready":False,
            "bt04_run_id":sc["run_id"],"signal_counts":counts,"results":results,
            "gross_price_only":True,"execution_portfolio_simulated":False,"fees_included":False,
            "factor_changes_excluded":True,"missing_sessions_excluded":True,"overlapping_observations":True})
    finally:db.close()
if __name__=="__main__":main()
