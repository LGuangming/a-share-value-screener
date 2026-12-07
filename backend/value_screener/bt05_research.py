"""BT05: run continuous portfolios from immutable BT04 signal shards and BT03.

Read one calendar partition at a time; retain only daily bars, listing-age
counters and portfolio state. Publish a hash-linked monthly checkpoint.
No production DB, network or formal performance publication.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict
from datetime import date
import fcntl
import hashlib
import json
from pathlib import Path
import resource
import time
from tempfile import TemporaryDirectory
from math import isfinite
from . import bt04_research as bt04, bt05_portfolio, backtest_engine, technical_strategies, technical_research
from .backtest_engine import Bar, BacktestConfig
from .bt05_portfolio import Portfolio,FeePeriod,FeeSchedule
from . import bt05_actions
from .bt05_actions import Actions
from . import bt05_rights_stress
from .bt05_rights_stress import RightsStress
from . import bt05_delistings
from .bt05_delistings import Delistings
from .technical_strategies import TREND,REVERSAL,MAINBOARD
from .technical_research import sha256,write_new

STATUS="BT05_ENGINEERING_ONLY_NOT_CERTIFIED"
STRATEGIES=(TREND,REVERSAL)

def identity(doc):
    return hashlib.sha256(json.dumps(doc,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def signal_store(db,root,contract,sessions):
    summary=bt04.json_file(root/"summary.json")
    rid=contract["run_id"]
    if (summary.get("run_id")!=rid or summary.get("shards_completed")!=contract["shards"]
            or summary.get("status")!=bt04.STATUS):
        raise ValueError("BT04 signals are not complete")
    db.execute("CREATE TEMP TABLE signals(strategy VARCHAR,day DATE,code VARCHAR,score DOUBLE)")
    hashes=[];counts={k:0 for k in STRATEGIES};total_rows=0
    def insert(batch):
        if batch:
            columns=list(zip(*batch))
            db.execute("INSERT INTO signals SELECT unnest(?::VARCHAR[]),unnest(?::DATE[]),unnest(?::VARCHAR[]),unnest(?::DOUBLE[])",[list(c) for c in columns])
    allowed=set(sessions);start=date.fromisoformat(contract["start"]);end=date.fromisoformat(contract["end"])
    for shard in range(contract["shards"]):
        marker=root/f"shard-{shard:03d}.json";p=root/f"shard-{shard:03d}.jsonl"
        receipt_hash=sha256(marker);doc=bt04.json_file(marker)
        if (doc.get("run_id")!=rid or doc.get("shard")!=shard or doc.get("file")!=p.name or
                p.is_symlink() or sha256(p)!=doc["sha256"]):
            raise ValueError("Invalid BT04 shard receipt or data")
        seen={k:0 for k in STRATEGIES};batch=[]
        with p.open(encoding="utf-8") as f:
            for line in f:
                x=json.loads(line);day=date.fromisoformat(x["day"]);code=x["ts_code"];k=x["strategy_id"];score=x["score"]
                if (k not in STRATEGIES or not MAINBOARD.fullmatch(code) or
                    int(code[:6])%contract["shards"]!=shard or day not in allowed or not start<=day<=end
                    or type(score) not in (float,int) or not isfinite(score)):
                    raise ValueError("Invalid BT04 signal")
                seen[k]+=1;batch.append((k,day,code,score))
                if len(batch)>=4096:
                    insert(batch);batch.clear()
        if batch:insert(batch)
        if seen!=doc["signal_counts"] or sha256(p)!=doc["sha256"] or sha256(marker)!=receipt_hash:
            raise ValueError("BT04 shard changed or count mismatch")
        total_rows+=doc["rows"]
        for k in STRATEGIES:counts[k]+=seen[k]
        hashes.append({"shard":shard,"receipt":receipt_hash,"data":doc["sha256"]})
    if counts!=summary["signal_counts"] or total_rows!=summary["rows"]:
        raise ValueError("BT04 summary counts mismatch")
    n,u=db.execute("SELECT count(*),count(DISTINCT(strategy,day,code)) FROM signals").fetchone()
    if n!=u:raise ValueError("Duplicate signal")
    return hashes

def day_rows(db,mp,sp,lo,hi):
    # Bounded by one BT03 partition (month for historical data, day for incremental).
    cur=db.execute("""
      SELECT m.ts_code,m.trade_date,m.open,m.high,m.low,m."close",m.vol,
       m.adj_factor,m.up_limit,m.down_limit,m.factor_valid,m.limits_valid,m.ohlcv_valid,
       m.suspend_event_count,m.st_normal_evidence,m.st_ann_date,
       s.listing_evidence,s.historical_st_type,s.st_evidence
      FROM read_parquet(?,hive_partitioning=false) m
      JOIN read_parquet(?,hive_partitioning=false) s USING(ts_code,trade_date)
      WHERE regexp_full_match(m.ts_code,?) AND m.trade_date BETWEEN ? AND ?
      ORDER BY m.trade_date,m.ts_code
    """,[mp,sp,bt04.MAIN_SQL,lo,hi])
    while rows:=cur.fetchmany(4096):
        yield from rows

def partition_days(db,mp,sp,days,ages,min_age,resume_open_keys=None):
    iterator=iter(day_rows(db,mp,sp,days[0],days[-1]))
    row=next(iterator,None)
    for day in days:
        bars={};factors={};eligible=set()
        while row is not None and row[1]==day:
            (code,d,o,h,l,c,vol,f,up,down,factor_ok,limit_ok,ohlcv_ok,events,
             normal,ann,listing,st,evidence)=row
            if code in bars or not ohlcv_ok or events is None or events<0:
                raise ValueError("Invalid execution bar")
            originally_suspended=events>0 or vol<=0
            # Optimistic sensitivity only; preserve original listing-age count.
            resume_open=bool(resume_open_keys and (code,d) in resume_open_keys and events>0 and vol>0 and limit_ok)
            suspended=originally_suspended and not resume_open
            # Open-time listing-age lower bound excludes today's traded bar.
            age=ages.get(code,0)
            if (age>=min_age and listing=="within_snapshot_listing_dates_not_certified" and
                    st=="NORMAL" and evidence=="historical_merged_not_certified" and
                    normal is True and ann is not None and ann<d and limit_ok and not suspended):
                eligible.add(code)
            if not originally_suspended:ages[code]=age+1
            bars[code]=Bar(code,d,o,h,l,c,vol,up if limit_ok else None,down if limit_ok else None,suspended)
            factors[code]=f if factor_ok else None
            row=next(iterator,None)
        if row is not None and row[1]<day:raise ValueError("Unexpected market day")
        yield day,bars,eligible,factors
    if row is not None:raise ValueError("Unconsumed market rows")

def rankings(db,lo,hi):
    result={}
    for k,day,code in db.execute("""SELECT strategy,day,code FROM signals
        WHERE day BETWEEN ? AND ? ORDER BY day,strategy,score DESC,code""",[lo,hi]).fetchall():
        result.setdefault(day,{}).setdefault(k,[]).append(code)
    return result

def random_rank(codes,day,seed):
    """Deterministic permutation of the same daily signal pool, never future bars."""
    return sorted(codes,key=lambda code:(hashlib.sha256(f"{seed}|{day.isoformat()}|{code}".encode()).digest(),code))

def load_fees(path,cfg,start,end):
    if path is None:return FeeSchedule.fixed(cfg),None
    h=sha256(path);doc=bt04.json_file(path)
    if doc.get("status")!="OPERATOR_ASSUMPTIONS_NOT_CERTIFIED" or date.fromisoformat(doc["through"])<end:
        raise ValueError("Fee assumptions lack declared coverage")
    fees=FeeSchedule([FeePeriod(**{**p,"start":date.fromisoformat(p["start"])}) for p in doc["periods"]])
    fees.at(start)
    if sha256(path)!=h:raise ValueError("Fee input changed")
    return fees,h

def verify_checkpoint(path,expected,prior):
    doc=bt04.json_file(path)
    body=doc["body"]
    if doc["sha256"]!=identity(body) or body["run_id"]!=expected or body["previous_hash"]!=prior:
        raise ValueError("Checkpoint hash or chain mismatch")
    return body,doc["sha256"]

def run(args):
    market,security,signals,scratch,out=(getattr(args,k).resolve(strict=True) for k in
            ("market","security","signals","scratch","output"))
    roots=(market,security,signals,scratch,out)
    if any(a==b or a.is_relative_to(b) or b.is_relative_to(a) for i,a in enumerate(roots) for b in roots[i+1:]):
        raise ValueError("BT05 source, scratch, signal and output roots must be disjoint")
    if not args.start<args.end:raise ValueError("Invalid execution interval")
    cfg=BacktestConfig(**(bt04.json_file(args.config) if args.config else {}))
    lock=out/".bt05.lock"
    if lock.is_symlink():raise ValueError("Invalid lock")
    with lock.open("a") as handle:
        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return run_locked(args,market,security,signals,scratch,out,cfg)

def run_locked(args,market,security,signals,scratch,out,cfg):
    selected=tuple(getattr(args,"strategies",None) or STRATEGIES)
    if not selected or len(set(selected))!=len(selected) or not set(selected)<=set(STRATEGIES):
        raise ValueError("Invalid strategy subset")
    source_hash=sha256(signals/"run.json");summary_hash=sha256(signals/"summary.json")
    source=bt04.json_file(signals/"run.json")
    if (source.get("status")!=bt04.STATUS or source.get("eligibility_policy")!="provisional_evidence"
            or source.get("formal_backtest_ready") is not False):
        raise ValueError("BT05 requires completed provisional BT04 research signals")
    if source["run_id"]!=identity({k:v for k,v in source.items() if k!="run_id"}):
        raise ValueError("BT04 run identity mismatch")
    warmup=date.fromisoformat(source["warmup"]);source_end=date.fromisoformat(source["end"])
    if not date.fromisoformat(source["start"])<=args.start<args.end<=source_end:
        raise ValueError("Execution outside BT04 signal interval")
    if sha256(args.calendar)!=source["calendar_sha256"]:raise ValueError("BT04 calendar mismatch")
    sessions=bt04.read_calendar(args.calendar,warmup,source_end)
    fees,fee_hash=load_fees(args.fees,cfg,args.start,args.end)
    action_path=getattr(args,'actions',None)
    opt=getattr(args,"provider_candidate_sha256",None)
    actions,action_hash=Actions.load(action_path,sessions,args.start,args.end,opt)
    delisting_path=getattr(args,"delistings",None)
    delistings,delisting_hash=Delistings.load(delisting_path,sessions,args.start,args.end)
    candidate=None
    action_policy=("explicit_net_cash_and_integer_shares_only" if action_path else "factor_gate_only")
    if opt is not None:
        candidate=bt05_actions.provider_document(action_path,opt)
        if (candidate["calendar_sha256"]!=source["calendar_sha256"]
                or candidate["market_inputs"]!=source["inputs"]
                or candidate["warmup"]!=source["warmup"]
                or candidate["from"]!=args.start.isoformat()
                or candidate["through"]!=args.end.isoformat()):
            raise ValueError("Provider candidate/BT04 scope mismatch")
        action_policy=bt05_actions.PROVIDER_POLICY
    rights_path=getattr(args,'rights_stress',None)
    rights,rights_hash=RightsStress.load(rights_path,sessions,args.start,args.end,actions,candidate,opt)
    resume_path=getattr(args,"resume_sensitivity",None)
    resume_hash=None;resume_keys=None
    if resume_path is not None:
        resume_hash=sha256(resume_path)
        if resume_hash!="9668ea87f5e30a64aaf7a155e9b1a28208ee92da34fbd6824c878a50fc0d77e4":
            raise ValueError("Unexpected resume evidence identity")
        resume_doc=bt04.json_file(resume_path)
        if len(resume_doc)!=2086:raise ValueError("Unexpected resume scope")
        resume_keys=set()
        for key,item in resume_doc.items():
            code,ds=key.split("_")
            d=date(int(ds[:4]),int(ds[4:6]),int(ds[6:]))
            if not MAINBOARD.fullmatch(code) or d not in sessions or item["bucket"]!="MISSING_TIMING":
                raise ValueError("Unexpected resume evidence row")
            resume_keys.add((code,d))
    min_density=getattr(args,"min_reversal_signals",None)
    if min_density is not None and (type(min_density) is not int or min_density not in (5,10,15,20) or selected!=(REVERSAL,)):
        raise ValueError("Fixed reversal density study only")
    random_seed=getattr(args,"random_rank_seed",None)
    if random_seed is not None and (type(random_seed) is not int or random_seed not in (11,23,37,53,71) or selected!=(REVERSAL,)):
        raise ValueError("Fixed rank randomization pilot only")
    entry_delay=getattr(args,"entry_delay_sessions",0)
    if type(entry_delay) is not int or entry_delay not in (0,1):raise ValueError('Invalid research entry delay')
    exposure_cap=getattr(args,"exposure_cap",1.)
    if type(exposure_cap) not in (float,int) or exposure_cap not in (.2,.4,.6,.8,1.):
        raise ValueError("Fixed exposure sensitivity grid only")
    import duckdb
    staging=TemporaryDirectory(dir=scratch,prefix="bt05-")
    try:
        db=duckdb.connect(str(Path(staging.name)/"signals.duckdb"),
            config={"threads":"1","memory_limit":"384MB","temp_directory":staging.name,
                    "preserve_insertion_order":"false"})
    except BaseException:
        staging.cleanup();raise
    try:
        mf,sf,inputs=bt04.receipts(db,market,security,sessions)
        if inputs!=source["inputs"]:raise ValueError("BT03 inputs differ from BT04")
        hashes=signal_store(db,signals,source,sessions)
        if entry_delay:
            # Move each signal to the following exchange close. Its order and density remain frozen.
            db.execute("CREATE TEMP TABLE delay_calendar AS SELECT unnest(?::DATE[]) AS day,unnest(?::DATE[]) AS next_day",[sessions[:-1],sessions[1:]])
            db.execute("CREATE TEMP TABLE delayed_signals AS SELECT strategy,next_day AS day,code,score FROM signals JOIN delay_calendar USING(day)")
            db.execute("DROP TABLE signals")
            db.execute("ALTER TABLE delayed_signals RENAME TO signals")
        contract={"version":1,"status":STATUS,"formal_backtest_ready":False,
            "bt04_run_id":source["run_id"],"signals":hashes,"inputs":inputs,
            "start":args.start.isoformat(),"end":args.end.isoformat(),"config":asdict(cfg),"strategies":list(selected),
            "fee_periods":fees.record(),"fee_input_sha256":fee_hash,
            "action_input_sha256":action_hash,"action_policy":action_policy,
            "delisting_input_sha256":delisting_hash,"delisting_policy":bt05_delistings.POLICY if delisting_hash else None,
            "code_sha256":{Path(p).name:sha256(Path(p)) for p in
                (__file__,bt05_portfolio.__file__,bt05_actions.__file__,bt04.__file__,backtest_engine.__file__,technical_strategies.__file__,technical_research.__file__,bt05_delistings.__file__)},
            "limitations":["provisional_historical_universe_and_tradeability","operator_fee_assumptions_not_certified",
              "unsupported_or_unreconciled_corporate_action_blocks_execution","net_dividend_assumptions_not_certified",
              "no_rights_fractional_shares_or_delisting_accounting",
              "delayed_share_whole_position_liquidation_deferred_until_listing",
              "no_independent_calendar_certification"]}
        if delisting_hash:
            contract['limitations'].append('partial_delisting_event_coverage_zero_recovery_stress_not_fair_value')
        if opt is not None:
            contract["limitations"].append("provider_dividends_not_independently_reviewed")
        if rights_hash:
            contract["rights_stress_policy"]=bt05_rights_stress.POLICY
            contract["rights_stress_sha256"]=rights_hash
            contract["code_sha256"][Path(bt05_rights_stress.__file__).name]=sha256(Path(bt05_rights_stress.__file__))
            contract["limitations"].append("two_documented_rights_events_no_subscription_not_general_rights_accounting")
        if resume_hash:
            contract["resume_sensitivity_sha256"]=resume_hash
            contract["resume_policy"]="optimistic_resume_open_frozen_signals_not_certified"
            contract["limitations"].append("resume_open_assumed_without_intraday_timing")
        if min_density is not None:
            contract["min_reversal_signals"]=min_density
            contract["limitations"].append("full_universe_daily_signal_density_filter")
        if exposure_cap!=1.:
            contract["exposure_cap"]=exposure_cap
            contract["limitations"].append("entry_exposure_cap_no_forced_rebalancing")
        if entry_delay:
            contract["entry_delay_sessions"]=entry_delay
            contract["limitations"].append("one_extra_exchange_session_signal_delay")
        if random_seed is not None:
            contract["random_rank_seed"]=random_seed
            contract["limitations"].append("random_rank_within_unchanged_signal_pool_not_random_universe")
        rid=identity(contract);manifest=out/"run.json";record={"run_id":rid,**contract}
        if manifest.exists():
            if bt04.json_file(manifest)!=record:raise ValueError("BT05 run identity changed; use new directory")
        else:write_new(manifest,record)
        groups=list(bt04.expected(sessions).items())
        # Checkpoint each calendar month, even when the incremental source is daily.
        months={}
        for i,(rel,days) in enumerate(groups):
            selected_days=[d for d in days if d<=args.end]
            if selected_days:months.setdefault(selected_days[0].strftime("%Y-%m"),[]).append((i,selected_days))
        portfolios={k:Portfolio(cfg,fees,actions,delistings,rights,exposure_cap) for k in selected}
        ages={};previous_hash=None;completed=0;rows_seen=0;checkpoint_refs=[]
        for month,parts in months.items():
            marker=out/f"month-{month}.json"
            days=[d for _,ds in parts for d in ds]
            exec_days=[d for d in days if args.start<=d<=args.end]
            if marker.exists():
                body,h=verify_checkpoint(marker,rid,previous_hash)
                if body["month"]!=month or body["sessions"]!=[d.isoformat() for d in exec_days]:
                    raise ValueError("Checkpoint period mismatch")
                ages=dict(body["ages"])
                portfolios={k:Portfolio.restore(cfg,fees,body["portfolios"][k],actions,delistings,rights,exposure_cap) for k in selected}
                rows_seen=body["rows_seen"]
                if any(p.index+1!=completed+len(exec_days) for p in portfolios.values()):
                    raise ValueError("Checkpoint session count mismatch")
            else:
                # Later checkpoints cannot be reused after a missing predecessor.
                if any(p.name>marker.name for p in out.glob("month-*.json")):
                    raise ValueError("Missing earlier checkpoint")
                started=time.monotonic();records={k:[] for k in selected}
                ranked=rankings(db,days[0],days[-1])
                if random_seed is not None:
                    for day,by_strategy in ranked.items():
                        if REVERSAL in by_strategy:by_strategy[REVERSAL]=random_rank(by_strategy[REVERSAL],day,random_seed)
                if min_density is not None:
                    for by_strategy in ranked.values():
                        if len(by_strategy.get(REVERSAL,[]))<min_density:by_strategy[REVERSAL]=[]
                for i,ds in parts:
                    for day,bars,eligible,factors in partition_days(db,mf[i],sf[i],ds,ages,
                                                        source["technical_config"]["min_listing_sessions"],resume_keys):
                        rows_seen+=len(bars)
                        if day<args.start:continue
                        for k,p in portfolios.items():
                            records[k].append(p.step(day,bars,eligible,factors,ranked.get(day,{}).get(k,[])))
                body={"run_id":rid,"month":month,"previous_hash":previous_hash,
                    "sessions":[d.isoformat() for d in exec_days],"rows_seen":rows_seen,
                    "ages":ages,"portfolios":{k:p.checkpoint() for k,p in portfolios.items()},
                    "records":records}
                h=identity(body);write_new(marker,{"body":body,"sha256":h})
                print("BT05_MONTH "+json.dumps({"month":month,"sessions":len(exec_days),
                       "seconds":round(time.monotonic()-started,3),
                       "peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}),flush=True)
            previous_hash=h;completed+=len(exec_days);checkpoint_refs.append({"file":marker.name,"sha256":h})
        expected_days=[d for d in sessions if args.start<=d<=args.end]
        if completed!=len(expected_days) or completed<2:raise ValueError("Execution session coverage mismatch")
        _,_,checked=bt04.receipts(db,market,security,sessions)
        if (checked!=inputs or sha256(args.calendar)!=source["calendar_sha256"] or (args.fees and sha256(args.fees)!=fee_hash)
                or (action_path and sha256(action_path)!=action_hash) or (delisting_path and sha256(delisting_path)!=delisting_hash)
                or (rights_path and sha256(rights_path)!=rights_hash) or (resume_path and sha256(resume_path)!=resume_hash) or sha256(signals/"run.json")!=source_hash or sha256(signals/"summary.json")!=summary_hash):
            raise ValueError("Source inputs changed during execution")
        for sh in hashes:
            n=sh["shard"]
            if sha256(signals/f"shard-{n:03d}.json")!=sh["receipt"] or sha256(signals/f"shard-{n:03d}.jsonl")!=sh["data"]:
                raise ValueError("Signal inputs changed during execution")
        summary={"run_id":rid,"status":STATUS,"formal_backtest_ready":False,
            "sessions":completed,"rows_seen_including_warmup":rows_seen,"checkpoints":checkpoint_refs,
            "results":{k:{"metrics":p.metrics(),"final_positions":p.checkpoint()["holdings"],
                          "final_cash":p.cash,"final_dividend_receivables":p.checkpoint()["receivables"]} for k,p in portfolios.items()}}
        if opt is not None:
            summary["action_policy"]=action_policy
            summary["provider_candidate_sha256"]=opt
            summary["withholding_assumption"]=candidate["withholding_assumption"]
        summary["delisting_policy"]=contract["delisting_policy"]
        summary["delisting_input_sha256"]=delisting_hash
        if rights_hash:
            summary["rights_stress_policy"]=contract["rights_stress_policy"]
            summary["rights_stress_sha256"]=rights_hash
        if resume_hash:
            summary["resume_sensitivity_sha256"]=resume_hash
        if min_density is not None:
            summary["min_reversal_signals"]=min_density
        if exposure_cap!=1.:
            summary["exposure_cap"]=exposure_cap
        if entry_delay:summary["entry_delay_sessions"]=entry_delay
        if random_seed is not None:summary["random_rank_seed"]=random_seed
        dest=out/"summary.json"
        if dest.exists():
            if bt04.json_file(dest)!=summary:raise ValueError("BT05 summary differs")
        else:write_new(dest,summary)
        print("BT05_SUMMARY "+json.dumps({"status":STATUS,"sessions":completed,"rows_seen":rows_seen}),flush=True)
        return summary
    finally:
        db.close();staging.cleanup()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("market","security","signals","scratch","output","calendar"):
        p.add_argument("--"+name,type=Path,required=True)
    for name in ("start","end"):p.add_argument("--"+name,type=date.fromisoformat,required=True)
    p.add_argument("--config",type=Path)
    p.add_argument("--fees",type=Path)
    p.add_argument("--actions",type=Path)
    p.add_argument("--delistings",type=Path,help="Explicit event evidence for zero recovery stress only")
    p.add_argument("--rights-stress",type=Path,help="Explicit evidence-bound non-subscription stress only")
    p.add_argument("--provider-candidate-sha256",help="Explicit unreviewed provider cash-only research mode")
    p.add_argument("--strategies",nargs="+",choices=STRATEGIES)
    run(p.parse_args())

if __name__=="__main__":main()
