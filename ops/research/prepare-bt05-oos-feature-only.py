#!/usr/bin/env python3
"""Prepare sealed OOS feature-only candidates, never eligible signals or returns."""
from collections import deque,Counter
from datetime import date
from pathlib import Path
from dataclasses import asdict
import os,sys,json,fcntl
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04,bt05_research as bt05,technical_strategies as ts
from value_screener.backtest_engine import Bar
from value_screener.technical_research import sha256,write_new
MARKET=Path("/var/lib/ashare-generic-research-work/issue-6841906624/output")
NAME=Path("/var/lib/ashare-generic-research-work/issue-6850040488/output")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return bt04.json_file(p)
def main():
    protocol=read(SRC/"backend/tests/fixtures/bt05-oos-2026-frozen-protocol.json")
    need(protocol["strategy"]==ts.REVERSAL and protocol["development_through"]=="2025-12-31" and protocol["formal_backtest_ready"] is False,"protocol")
    work=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
    source=read(work/"settlement-v5/signals/run.json")
    need(source["run_id"]==protocol["historical_signal_run_id"] and source["run_id"]==bt05.identity({k:v for k,v in source.items() if k!="run_id"}),"frozen signal identity")
    for name in ("technical_strategies.py","backtest_engine.py"):
        need(sha256(SRC/"backend/value_screener"/name)==source["code_sha256"][name],"frozen engine hash")
    config=ts.TechnicalConfig(**source["technical_config"])
    warmup=date.fromisoformat(source["warmup"]);last=date(2025,12,31)
    need(source["end"]==last.isoformat(),"historical end")
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    oldcfg=read(Path("/etc/ashare-control/h1-v5.json"))
    need(sha256(cal)==oldcfg["calendar_sha256"]==source["calendar_sha256"],"history calendar")
    olddays=bt04.read_calendar(cal,warmup,last)
    newcal=SRC/"backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json"
    need(sha256(newcal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","scheduled calendar")
    newdays=[date.fromisoformat(x) for x in read(newcal)["sessions"]]
    need(len(newdays)==223 and newdays==sorted(set(newdays)) and newdays[0]==date(2026,1,5) and newdays[-1]==date(2026,12,4),"OOS dates")
    days=olddays+newdays;index={d:i for i,d in enumerate(days)}
    mi=MARKET/"market-build-receipts.json";ni=NAME/"candidate-receipt-index.json"
    need(sha256(mi)=="115590a2eb08684dde5fe5a013a98310bd572f824e7bbc5864e181bb8332370a" and sha256(ni)=="474f435557d508ad1dc4e283b1e27d5d248b23be5b291218634fdaf010f9d82e","OOS indices")
    market_idx=read(mi);name_idx=read(ni)
    need(set(market_idx)==set(name_idx)=={d.isoformat() for d in newdays},"daily indices")
    db=bt04.connect(OUT)
    try:
        oldfiles,_,refs=bt04.receipts(db,Path(oldcfg["market"]),Path(oldcfg["security"]),olddays)
        need(refs==source["inputs"],"historical input scope")
        newfiles=[];names=[];input_hashes=[]
        for d in newdays:
            ds=d.isoformat();rel=Path(f"year=2026/month={d.month:02d}/day={d:%Y%m%d}")
            mr=MARKET/"market"/rel/"manifest.json";nr=NAME/"namechange-candidates"/rel/"manifest.json"
            need(sha256(mr)==market_idx[ds] and sha256(nr)==name_idx[ds],"daily receipts")
            m,n=read(mr),read(nr);mp=bt04.output_file(MARKET/"market",mr.parent,m["outputs"]["market"],"market")
            np=nr.parent/n["file"]
            need(n["file"]=="namechange-evidence.parquet" and np.resolve()==np and sha256(np)==n["sha256"] and n["market_receipt_sha256"]==market_idx[ds] and n["market_sha256"]==m["outputs"]["market"]["sha256"],"sidecar scope")
            newfiles.append(str(mp));names.append(str(np))
            input_hashes.append((str(mp),m["outputs"]["market"]["sha256"],str(np),n["sha256"]))
        n,u,bad=db.execute("SELECT count(*),count(DISTINCT(ts_code,trade_date)),count(*) FILTER(WHERE entry_eligible IS DISTINCT FROM FALSE OR st_certified IS DISTINCT FROM FALSE OR capture_time_certified IS DISTINCT FROM FALSE) FROM read_parquet(?,hive_partitioning=false)",[names]).fetchone()
        need(n==u==710764 and bad==0,"sidecar eligibility boundary")
        total=0;historical=0;shards=[];seen_dates=set()
        cols='ts_code,trade_date,open,high,low,"close",vol,amount,adj_factor,up_limit,down_limit,factor_valid,limits_valid,ohlcv_valid,suspend_event_count'
        for shard in range(16):
            # No setting eligible=True: FactorState receives unknown eligibility.
            # Evaluate the frozen reversal predicate separately as feature-only
            # evidence, never call the trading signal generator or portfolio.
            sql=f"""WITH old AS (SELECT {cols},NULL::VARCHAR AS candidate_status FROM read_parquet(?,hive_partitioning=false)
               WHERE regexp_full_match(ts_code,?) AND cast(substr(ts_code,1,6) AS BIGINT)%16=? AND trade_date BETWEEN ? AND ?),
              new AS (SELECT {','.join('m.'+x for x in cols.split(','))},n.candidate_status FROM read_parquet(?,hive_partitioning=false) m
              LEFT JOIN read_parquet(?,hive_partitioning=false) n USING(ts_code,trade_date)
              WHERE regexp_full_match(m.ts_code,?) AND cast(substr(m.ts_code,1,6) AS BIGINT)%16=?)
              SELECT * FROM old UNION ALL SELECT * FROM new ORDER BY ts_code,trade_date"""
            cur=db.execute(sql,[oldfiles,bt04.MAIN_SQL,shard,warmup,last,newfiles,names,bt04.MAIN_SQL,shard])
            code=None;last_session=-1;age=0;state=ts.FactorState(config);prior=None;count=0
            p=OUT/f"feature-only-{shard:03d}.jsonl"
            with p.open("x") as f:
                while rows:=cur.fetchmany(4096):
                    for c,d,o,h,l,cl,v,amount,adj,up,down,fok,lok,ook,events,nstatus in rows:
                        need(d in index and ook and events is not None and events>=0,"observation validity")
                        if c!=code:
                            code=c;last_session=-1;age=0;state=ts.FactorState(config);prior=None
                        i=index[d]
                        need(i>last_session,"observation ordering")
                        if last_session>=0 and i!=last_session+1:state=ts.FactorState(config);prior=None
                        last_session=i;suspended=events>0 or v<=0
                        if not suspended:age+=1
                        bar=Bar(c,d,o,h,l,cl,v,up if lok else None,down if lok else None,suspended)
                        obs=ts.Observation(bar,adj if fok else None,amount*1000,None,age,i)
                        point=state.push(obs)
                        if d<=last:historical+=1
                        else:
                            total+=1;seen_dates.add(d);need(nstatus is not None,"OOS name coverage")
                        if point is None:state=ts.FactorState(config);prior=None;continue
                        if d>last and age>=config.min_listing_sessions and point.amount20 is not None and point.amount20>=config.min_amount_yuan and prior is not None and point.close>prior.high and prior.return_n is not None and prior.return_n<=config.oversold_return and prior.rsi14 is not None and prior.rsi14<config.rsi_limit and prior.bias20 is not None and prior.bias20<config.bias_limit and prior.volume5 is not None and point.volume>prior.volume5*config.volume_ratio:
                            x={"schema":"oos-feature-only-v1","ts_code":c,"day":d.isoformat(),"feature_score":-prior.return_n,"candidate_status":nstatus,"entry_eligible":False,"st_certified":False,"listing_sessions":age,"limits_valid":lok,"prior_return":prior.return_n,"prior_rsi":prior.rsi14,"prior_bias":prior.bias20}
                            f.write(json.dumps(x,allow_nan=False,separators=(",",":"))+"\n");count+=1
                        prior=point
                f.flush();os.fsync(f.fileno())
            shards.append({"file":p.name,"sha256":sha256(p),"rows":count})
        need(total==710764 and seen_dates==set(newdays) and historical==4529503,"observation totals")
        for mp,mh,np,nh in input_hashes:need(sha256(Path(mp))==mh and sha256(Path(np))==nh,"OOS input drift")
        need(bt04.receipts(db,Path(oldcfg["market"]),Path(oldcfg["security"]),olddays)[2]==refs,"historical drift")
    finally:db.close()
    p=OUT/"feature-only-manifest.json"
    write_new(p,{"schema":"oos-feature-only-manifest-v1","formal_backtest_ready":False,"entry_eligible_rows":0,
      "frozen_signal_run_id":source["run_id"],"protocol_sha256":sha256(SRC/"backend/tests/fixtures/bt05-oos-2026-frozen-protocol.json"),
      "technical_config":asdict(config),"historical_inputs":refs,"market_index_sha256":sha256(mi),"name_index_sha256":sha256(ni),
      "warmup":warmup.isoformat(),"sessions":223,"observations":total,"shards":shards,
      "limitations":["feature_predicate_only_not_trade_signal","ST_capture_uncertified","dividend_settlement_uncertified","scheduled_calendar_not_certified","no_oos_return_computed"]})
    # Do not expose candidate counts or rankings in the remote receipt. Preserve
    # holdout isolation until the reviewed evidence is complete.
    write_new(OUT/"report.json",{"status":"OOS_FEATURE_ONLY_PREPARED_NOT_CERTIFIED","formal_backtest_ready":False,
       "historical_observations":historical,"oos_observations":total,"sessions":223,"shards":16,"entry_eligible_rows":0,
       "st_certified_rows":0,"returns_computed":False,"manifest_sha256":sha256(p),"api_requests":0})
if __name__=="__main__":main()
