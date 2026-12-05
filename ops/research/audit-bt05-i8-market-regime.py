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
        from value_screener import bt05_walk_forward as wf
        bench=Path("/etc/ashare-control/bt05-h1-reference/benchmark-000300.SH.json")
        need(sha256(bench)==cfg["benchmark_sha256"],"benchmark identity")
        start=date.fromisoformat(ref["start"]);end=date.fromisoformat(ref["end"])
        execution_days=[d for d in days if start<=d<=end]
        levels,_=wf.benchmark(bench,execution_days)
        # Use only the benchmark closes already observed on signal day.
        # Freeze 20-session trend and 60-session MA filters before analysis.
        known=sorted(d for d in levels if d in set(days))
        regimes=[]
        for i,d in enumerate(known):
            if i<59:continue
            recent=known[i-59:i+1]
            if any(days.index(x)!=days.index(recent[0])+j for j,x in enumerate(recent)):continue
            trend=levels[d]/levels[known[i-20]]-1
            ma=sum(levels[x] for x in recent)/60
            state=("BULL" if trend>=0 and levels[d]>=ma else "BEAR" if trend<0 and levels[d]<ma else "MIXED")
            regimes.append((days.index(d),state))
        db.execute("CREATE TEMP TABLE regimes(ix INTEGER,state VARCHAR)")
        db.executemany("INSERT INTO regimes VALUES (?,?)",regimes)
        db.execute('''CREATE TEMP TABLE ranked AS SELECT code,ix,year(day) yr,r,n,
             CASE WHEN year(day)<=2022 THEN 'DEVELOPMENT' ELSE 'LATER_PERIOD' END AS sample_period
             FROM (SELECT *,row_number() OVER(PARTITION BY strategy,day ORDER BY score DESC,code) r,
             count(*) OVER(PARTITION BY strategy,day) n FROM signals WHERE strategy='oversold_reversion_v0')
             JOIN calendar ON day=d WHERE r<=5''')
        for h in (5,10,20):
            query=f'''WITH w AS (
                SELECT code,ix,lead(ix,1) OVER z eix,lead(ix,{h+1}) OVER z xix,
                lead(price,1) OVER z ep,lead(price,{h+1}) OVER z xp,
                lead(buyok,1) OVER z eb,lead(sellok,{h+1}) OVER z xs,
                min(factor) OVER (PARTITION BY code ORDER BY ix ROWS BETWEEN CURRENT ROW AND {h+1} FOLLOWING) fmin,
                max(factor) OVER (PARTITION BY code ORDER BY ix ROWS BETWEEN CURRENT ROW AND {h+1} FOLLOWING) fmax
                FROM bars WINDOW z AS(PARTITION BY code ORDER BY ix)
            ), obs AS (
                SELECT r.ix,r.sample_period,r.n,coalesce(g.state,'UNAVAILABLE') AS market_state,
                    CASE WHEN eix=r.ix+1 AND xix=r.ix+{h+1} AND eb AND xs AND fmin=fmax
                    THEN xp/ep-1 ELSE NULL END ret
                FROM ranked r LEFT JOIN w USING(code,ix) LEFT JOIN regimes g ON g.ix=r.ix
            ), daily AS (
                SELECT ix,sample_period,market_state,n,count(*) AS selected_n,count(ret) AS valid_n,avg(ret) AS basket_ret
                FROM obs GROUP BY ix,sample_period,market_state,n
            ), grouped AS (
                SELECT *,CASE WHEN n>=10 THEN 'TEN_OR_MORE' ELSE 'UNDER_TEN' END AS density
                FROM daily
            )
            SELECT sample_period,market_state,density,count(*),count(*) FILTER(WHERE selected_n=valid_n),
                avg(basket_ret) FILTER(WHERE selected_n=valid_n),
                median(basket_ret) FILTER(WHERE selected_n=valid_n),
                count(*) FILTER(WHERE selected_n=valid_n AND basket_ret>0),
                sum(selected_n),sum(valid_n)
            FROM grouped GROUP BY sample_period,market_state,density ORDER BY sample_period,market_state,density'''
            out={}
            for period,state,density,n,valid,mean,med,wins,sn,vn in db.execute(query).fetchall():
                out.setdefault(period,{})[state+"_"+density]={"signal_days":n,"complete_basket_days":valid,
                    "mean_gross_return":mean,"median_gross_return":med,"positive_fraction":wins/valid if valid else None,
                    "selected_signals":int(sn),"valid_signals":int(vn)}
            results[str(h)]=out
            print("I8_REGIME_HORIZON_DONE",h,flush=True)
        counts=read(sig/"summary.json")["signal_counts"]
        need(sha256(bench)==cfg["benchmark_sha256"],"benchmark changed")
        _,_,checked=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),days)
        need(checked==refs and sha256(cal)==sc["calendar_sha256"],"source changed")
        for sh in hashes:
            n=sh["shard"]
            need(sha256(sig/f"shard-{n:03d}.json")==sh["receipt"] and sha256(sig/f"shard-{n:03d}.jsonl")==sh["data"],"signal changed")
        write_new(OUT/"report.json",{"status":"I8_REGIME_DIAGNOSTIC_NOT_CERTIFIED","formal_backtest_ready":False,
            "bt04_run_id":sc["run_id"],"signal_counts":counts,"results":results,
            "benchmark_sha256":cfg["benchmark_sha256"],"development_end_year":2022,"later_period_start_year":2023,"regime_ma_sessions":60,"regime_momentum_sessions":20,"complete_baskets_only":True,"gross_price_only":True,"execution_portfolio_simulated":False,"fees_included":False,
            "factor_changes_excluded":True,"missing_sessions_excluded":True,"overlapping_observations":True})
    finally:db.close()
if __name__=="__main__":main()
