#!/usr/bin/env python3
"""One-pass loss attribution on existing immutable historical research inputs."""
from dataclasses import asdict, replace
from datetime import date
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import sys
import random
from collections import defaultdict
from math import isfinite

src=Path(os.environ["ASHARE_SOURCE_ROOT"]);out=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(src/"backend"))
from value_screener import bt05_research as bt05, bt04_research as bt04, bt05_actions
from value_screener.bt05_portfolio import Portfolio
from value_screener.netnet_cash_election_parameters import CashElectionPortfolio, ELECTION_POLICY
from value_screener.bt05_actions import Actions
from value_screener.bt05_delistings import Delistings
from value_screener.backtest_engine import BacktestConfig
from value_screener.technical_research import sha256,write_new
from value_screener.backtest_financial_daily import source_identity
from value_screener.archive_paths import RAW_PREFIX
from value_screener import fundamental_backtest_signals as fs
from value_screener import netnet_subtick_cash_review as review
NET,QUALITY=fs.NET,fs.QUALITY
STRATEGIES=(NET,QUALITY)
SELECTED=(NET,)
SIGNALS=Path("/var/lib/ashare-generic-research-work/issue-6862391135/output")
REFERENCE=Path("/var/lib/ashare-generic-research-work/issue-6812246758/output/density10_cap40/run.json")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return bt04.json_file(p)
def signal_index(root,m,days):
    p=root/"fundamental-signals.jsonl";need(not p.is_symlink() and p.stat().st_size<=64*1024**2 and sha256(p)==m["signals_sha256"],"signal file identity")
    scheduled=set(days[::m["rebalance_sessions"]])
    need(m["rebalance_sessions"]==20 and set(m["coverage_by_day"])=={d.isoformat() for d in scheduled},"schedule")
    ranked=defaultdict(lambda:defaultdict(list));seen=set();counts={NET:0,QUALITY:0}
    for line in p.open():
        x=json.loads(line);k=x["strategy_id"];day=date.fromisoformat(x["day"]);code=x["ts_code"];score=x["score"]
        need(k in STRATEGIES and day in scheduled and bt05.MAINBOARD.fullmatch(code) and type(score) in (float,int) and isfinite(score),"invalid signal")
        key=(k,day,code);need(key not in seen,"duplicate signal");seen.add(key)
        counts[k]+=1;ranked[day][k].append((code,score))
    need(counts=={NET:m["totals"]["net_signals"],QUALITY:m["totals"]["quality_signals"]},"signal count")
    for day in scheduled:
        for k,n in ((NET,"net_signals"),(QUALITY,"quality_signals")):
            need(len(ranked[day][k])==m["coverage_by_day"][day.isoformat()][n],"daily count")
            ranked[day][k]=[c for c,s in sorted(ranked[day][k],key=lambda x:(-x[1],x[0]))]
    return ranked

def main():
    if not (SIGNALS/"fundamental-signals-manifest.json").is_file():
        write_new(out/"report.json",{"status":"FUNDAMENTAL_SIGNALS_NOT_READY","formal_backtest_ready":False});return
    m=read(SIGNALS/"fundamental-signals-manifest.json");receipt=read(SIGNALS/"report.json")
    need(receipt["status"]=="FUNDAMENTAL_SIGNALS_RESEARCH_ONLY" and m["schema"]=="fundamental-signals-v1" and m["formal_backtest_ready"] is False and receipt["manifest_sha256"]==sha256(SIGNALS/"fundamental-signals-manifest.json") and receipt["signals_sha256"]==m["signals_sha256"],"signal receipt")
    manifest_hash=receipt["manifest_sha256"]
    accepted=read(REFERENCE)
    need(accepted["run_id"]=="a2445b83ea651d15f655e9ca9d7f655bc9281d7bf35849107e2a5941768b474a"==bt05.identity({k:v for k,v in accepted.items() if k!="run_id"}),"accepted reference")
    for name,h in accepted["code_sha256"].items():need(sha256(src/"backend/value_screener"/name)==h,"accepted engine hash")
    work=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    source=read(work/"settlement-v5/signals/run.json")
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==cfg["calendar_sha256"]==source["calendar_sha256"],"calendar")
    start,end,warmup=(date.fromisoformat(source[k]) for k in ("start","end","warmup"))
    need(m["start"]==start.isoformat() and m["end"]==end.isoformat(),"interval")
    sessions=bt04.read_calendar(cal,warmup,end)
    days=[d for d in sessions if start<=d<=end]
    need(len(days)==m["sessions"]==1338,"sessions")
    ranked=signal_index(SIGNALS,m,days)
    snapshot=work.parent/"fundamental-financial-v1"
    raw=snapshot/"raw"
    need(sha256(snapshot/"manifest.json")==receipt["snapshot_manifest_sha256"],"snapshot manifest identity")
    need(read(snapshot/"manifest.json")["files"]==m["financial_sources"],"snapshot source identity")
    need(source_identity(raw)==m["financial_sources"],"financial source drift")
    industry=snapshot.parent/"fundamental-industry-v1/industry.json"
    ih=sha256(industry)
    need(ih==m["industry_snapshot_sha256"]==receipt["industry_snapshot_sha256"],"industry identity")
    fs.load_industry(raw,industry)
    actionpath=work/"settlement-v5/dividend-candidates.json"
    delistingpath=src/"backend/tests/fixtures/bt05-i4-delisting-pilot.json"
    ah=accepted["action_input_sha256"];dh=accepted["delisting_input_sha256"]
    need(sha256(actionpath)==ah and sha256(delistingpath)==dh,"action identity")
    actions,action_hash=Actions.load(actionpath,sessions,start,end,ah)
    delistings,delisting_hash=Delistings.load(delistingpath,sessions,start,end)
    provider=bt05_actions.provider_document(actionpath,ah)
    need(provider["market_inputs"]==source["inputs"]==accepted["inputs"]==m["market_security_inputs"] and provider["calendar_sha256"]==sha256(cal),"action scope")
    need(provider["from"]==start.isoformat() and provider["through"]==end.isoformat() and provider["warmup"]==warmup.isoformat(),"action interval")
    config=BacktestConfig(**accepted["config"])
    fees,fee_hash=bt05.load_fees(None,config,start,end)
    need(fees.record()==accepted["fee_periods"],"fee assumptions")
    evidence_path=Path("/var/lib/ashare-generic-research-work/issue-6863676341/output/report.json")
    evidence_hash=sha256(evidence_path)
    tech_actions=actions
    actions=review.overlay(actions,provider,ah,read(evidence_path),sessions)
    election_path=Path("/var/lib/ashare-generic-research-work/issue-6864366588/output/report.json")
    election_hash=sha256(election_path);election=read(election_path)
    need(election["status"]=="NETNET_CASH_CHOICE_EVIDENCE" and election["code"]==666 and election["official_record_day"]==20230922 and election["official_exercise_first"]==20231013 and election["official_exercise_last"]==20231019 and election["official_exercise_price"]==9.24 and election["official_delist_day"]==20231026,"election evidence")
    need(all(election["ownership"][k]["shares"]==1800 for k in ("day_20230922","day_20231013","day_20231016")),"ownership evidence")
    # Fixed comparison matrix. Same inputs, cash, and position count unless named otherwise.
    # These are development-set hypotheses, not OOS-selected parameters.
    TREND=bt05.TREND
    trials=[
        ("MA_10_stop5",TREND,10,5,.05,False,False),
        ("MA_10_stop5_free",TREND,10,5,.05,True,False),
        ("MA_10_none",TREND,10,5,None,False,False),
        ("MA_40_none",TREND,40,5,None,False,False),
        ("MA_40_reverse_rank",TREND,40,5,None,False,True),
        ("NET_20_none",NET,20,5,None,False,False),
        ("NET_20_free",NET,20,5,None,True,False),
        ("NET_60_none",NET,60,5,None,False,False),
        ("NET_120_none",NET,120,5,None,False,False),
        ("NET_250_none",NET,250,5,None,False,False),
        ("NET_120_pos10",NET,120,10,None,False,False),
    ]
    portfolios={}; specs={}; results={}
    for key,k,hold,pos,stop,free,reverse in trials:
        c=replace(config,initial_cash=100000,holding_sessions=hold,max_positions=pos,stop_loss_rate=stop)
        if free:
            c=replace(c,commission_rate=0.,min_commission=0.,sell_tax_rate=0.,slippage_rate=0.)
        f=bt05.FeeSchedule.fixed(c)
        cls=CashElectionPortfolio if k==NET else Portfolio
        portfolios[key]=cls(c,f,actions if k==NET else tech_actions,delistings)
        specs[key]=(k,reverse)
    # Independent, non-compounding event returns; deliberately separate from portfolio accounting.
    horizons=(5,10,20,60,120,250)
    rng=random.Random(20261209)
    groups={}; pending=defaultdict(list); entries=[]; ages={}
    def group(key):
        if key not in groups:
            groups[key]={"signals":0,"entered":0,"blocked_entry":0,"horizons":{h:{"due":0,"usable":0,"blocked_exit":0,"sum":0.,"raw_sum":0.,"wins":0} for h in horizons}}
        return groups[key]
    def valid_entry(b,f):
        return b is not None and not b.suspended and b.volume>0 and f is not None and f>0 and b.up_limit is not None and b.down_limit is not None and b.open<b.up_limit-1e-7
    def valid_exit(b,f):
        return b is not None and not b.suspended and b.volume>0 and f is not None and f>0 and b.up_limit is not None and b.down_limit is not None and b.open>b.down_limit+1e-7
    def sample_signals(key,candidates,eligible):
        count=min(5,len(candidates),len(eligible))
        if not count:return
        for label,codes in (("top",candidates[:count]),("bottom",candidates[-count:]),("random",rng.sample(sorted(eligible),count))):
            name=key+"_"+label
            group(name)["signals"]+=len(codes)
            entries.extend((name,code) for code in codes)
    audit={"rows":0,"factor_missing":0,"eligible_rows":0,"sessions":0,"ma_signal_days":0,"net_signal_days":0}
    i=-1
    signal_root=work/"settlement-v5/signals"
    with (work/"pipeline.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db=bt04.connect(out)
        try:
            mf,sf,inputs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
            need(inputs==accepted["inputs"],"market identity")
            tech_hashes=bt05.signal_store(db,signal_root,source,sessions)
            need(tech_hashes==accepted['signals'], 'technical signal identity')
            for part,(_,ds) in enumerate(bt04.expected(sessions).items()):
                tech_rank=bt05.rankings(db,ds[0],ds[-1])
                for day,bars,eligible,factors in bt05.partition_days(db,mf[part],sf[part],ds,ages,source["technical_config"]["min_listing_sessions"]):
                    if day<start:continue
                    i+=1;audit["sessions"]+=1;audit["rows"]+=len(bars)
                    audit["factor_missing"]+=sum(f is None or f<=0 for f in factors.values())
                    audit["eligible_rows"]+=len(eligible)
                    # Evaluate existing future endpoints before forming new close-time cohorts.
                    for name,code,h,raw_entry,adj in pending.pop(i,[]):
                        q=group(name)["horizons"][h];q["due"]+=1
                        b=bars.get(code);f=factors.get(code)
                        if not valid_exit(b,f):
                            q["blocked_exit"]+=1;continue
                        r=b.open*f/adj-1
                        q["usable"]+=1;q["sum"]+=r;q["raw_sum"]+=b.open/raw_entry-1;q["wins"]+=r>0
                    for name,code in entries:
                        q=group(name);b=bars.get(code);f=factors.get(code)
                        if code not in eligible or not valid_entry(b,f):
                            q["blocked_entry"]+=1;continue
                        q["entered"]+=1
                        for h in horizons:pending[i+h].append((name,code,h,b.open,b.open*f))
                    entries.clear()
                    ma=tech_rank.get(day,{}).get(TREND,[])
                    net=ranked.get(day,{}).get(NET,[])
                    audit["ma_signal_days"]+=bool(ma);audit["net_signal_days"]+=bool(net)
                    sample_signals("MA",ma,eligible);sample_signals("NET",net,eligible)
                    for key,p in list(portfolios.items()):
                        k,reverse=specs[key];candidates=ma if k==TREND else net
                        if reverse:candidates=list(reversed(candidates))
                        try:p.step(day,bars,eligible,factors,candidates)
                        except ValueError as e:
                            # Do not silently skip unresolved corporate actions or report partial returns.
                            msg=str(e)
                            reason=next((tag for tag,phrase in (("UNSUPPORTED_ACTION","Unsupported corporate action"),("FACTOR_GAP","Corporate action or factor gap"),("UNRECONCILED_ACTION","Unreconciled corporate action"),("OVERLAPPING_ACTION","Overlapping corporate action"),("DELISTING_CONFLICT","Delisting evidence conflicts")) if phrase in msg),"OTHER_VALUE_ERROR")
                            results[key]={"status":"BLOCKED","day":day.isoformat(),"reason":reason}
                            print(key,day,msg,flush=True);del portfolios[key]
            _,_,after=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
            need(after==inputs and sha256(actionpath)==ah and sha256(delistingpath)==dh and sha256(cal)==source["calendar_sha256"] and sha256(SIGNALS/"fundamental-signals.jsonl")==m["signals_sha256"] and sha256(SIGNALS/"fundamental-signals-manifest.json")==manifest_hash and source_identity(raw)==m["financial_sources"],"input drift")
        finally:db.close()
    need(audit["sessions"]==len(days)==1338,"session coverage")
    for key,p in portfolios.items():
        need(p.index+1==len(days),"portfolio coverage")
        if specs[key][0]==NET:need(p.election_settled and "000666.SZ" not in p.holdings,"cash election settlement")
        met=p.metrics()
        results[key]={"status":"COMPLETED_RESEARCH_ONLY",**{k:met.get(k) for k in ("total_return","annualized_return","max_drawdown","economic_win_rate","economic_profit_factor","closed_trades","fees_paid","stale_mark_count","blocked_sell_attempts")}}
    # Explicitly expose unavailable future observations (including blocked exit and final censoring).
    events={}
    for name,g in groups.items():
        events[name]={"signals":g["signals"],"entered":g["entered"],"blocked_entry":g["blocked_entry"],"unobserved_entry":g["signals"]-g["entered"]-g["blocked_entry"]}
        for h,q in g["horizons"].items():
            n=q["usable"]
            events[name]["h"+str(h)]={"n":n,"exit_blocked":q["blocked_exit"],"right_censored":g["entered"]-q["due"],"mean":round(q["sum"]/n,8) if n else None,"raw_mean":round(q["raw_sum"]/n,8) if n else None,"win":round(q["wins"]/n,8) if n else None}
    write_new(out/"report.json",{"status":"FAST_LOSS_ATTRIBUTION_RESEARCH_ONLY","formal_backtest_ready":False,"start":start.isoformat(),"end":end.isoformat(),"audit":audit,"portfolio_results":results,"event_returns":events,"financial_signal_manifest_sha256":manifest_hash,"technical_signal_run_id":source["run_id"],"limitations":["event_returns_next_open_to_horizon_open_adjusted_factor_proxy_not_cash_ledger","top_bottom_random_five_per_signal_day_conditional_on_observed_tradable_endpoints","no_independent_raw_source_verification_or_formal_certification","2026_not_in_training_snapshot"]})

if __name__=="__main__":
    main()
