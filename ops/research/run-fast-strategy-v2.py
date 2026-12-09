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
from collections import defaultdict, deque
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
    # Freeze a small development matrix, retaining original signal/price evidence.
    # MA: favor early trends, optionally require the broad market to be above its MA50.
    # Net: test longer horizons, diversification and lower exposure.
    TREND=bt05.TREND
    trials={
        "MA_early_40":(TREND,40,10,1.0,"early"),
        "MA_early_market_40":(TREND,40,10,1.0,"market"),
        "MA_early_market_20":(TREND,20,10,1.0,"market"),
        "NET_120_pos10":(NET,120,10,1.0,"original"),
        "NET_120_pos15":(NET,120,15,1.0,"original"),
        "NET_250_pos10":(NET,250,10,1.0,"original"),
        "NET_120_pos10_cap60":(NET,120,10,.6,"original"),
    }
    portfolios={};results={}
    for key,(k,hold,pos,cap,mode) in trials.items():
        c=replace(config,initial_cash=100000,holding_sessions=hold,max_positions=pos,stop_loss_rate=None)
        # Apply the identical already-reviewed small cash correction and optional election scenario.
        portfolios[key]=CashElectionPortfolio(c,bt05.FeeSchedule.fixed(c),actions,delistings,exposure_cap=cap)
    ages={};signal_root=work/"settlement-v5/signals";prev={};market_level=1.;market_history=deque(maxlen=50)
    audit={"sessions":0,"market_up_days":0,"early_signal_days":0,"early_market_days":0,"market_pairs":0}
    with (work/"pipeline.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db=bt04.connect(out)
        try:
            mf,sf,inputs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
            need(inputs==accepted["inputs"],"market identity")
            hashes=bt05.signal_store(db,signal_root,source,sessions)
            need(hashes==accepted["signals"],"technical signal identity")
            for part,(_,ds) in enumerate(bt04.expected(sessions).items()):
                early=defaultdict(list)
                for day,code,score in db.execute("SELECT day,code,score FROM signals WHERE strategy=? AND day BETWEEN ? AND ? AND score>0 AND score<=0.05 ORDER BY day,score,code",[TREND,ds[0],ds[-1]]).fetchall():
                    early[day].append(code)
                for day,bars,eligible,factors in bt05.partition_days(db,mf[part],sf[part],ds,ages,source["technical_config"]["min_listing_sessions"]):
                    cur={code:bars[code].close*factors[code] for code in eligible if factors.get(code) is not None and factors[code]>0}
                    paired=sorted(prev.keys()&cur.keys())
                    market_ok=False
                    if len(paired)>=100:
                        market_level*=sum(cur[c]/prev[c] for c in paired)/len(paired)
                        market_history.append(market_level)
                        market_ok=len(market_history)==50 and market_level>sum(market_history)/50
                    else:
                        market_history.clear()
                    prev=cur
                    if day<start:continue
                    audit["sessions"]+=1;audit["market_pairs"]+=len(paired);audit["market_up_days"]+=market_ok
                    ma=early.get(day,[]);net=ranked.get(day,{}).get(NET,[])
                    audit["early_signal_days"]+=bool(ma);audit["early_market_days"]+=bool(ma and market_ok)
                    for key,p in list(portfolios.items()):
                        k,hold,pos,cap,mode=trials[key]
                        candidates=net if k==NET else (ma if mode=="early" or market_ok else [])
                        try:p.step(day,bars,eligible,factors,candidates)
                        except ValueError as e:
                            msg=str(e)
                            reason=next((tag for tag,phrase in (("UNSUPPORTED_ACTION","Unsupported corporate action"),("FACTOR_GAP","Corporate action or factor gap"),("UNRECONCILED_ACTION","Unreconciled corporate action"),("OVERLAPPING_ACTION","Overlapping corporate action"),("DELISTING_CONFLICT","Delisting evidence conflicts")) if phrase in msg),"OTHER_VALUE_ERROR")
                            blocked=sorted(actions.blocked.get(day,set()) & p.holdings.keys())
                            results[key]={"status":"BLOCKED","day":int(day.strftime("%Y%m%d")),"reason":reason,"affected":{c.replace(".","_"):True for c in blocked}}
                            print(key,day,msg,flush=True);del portfolios[key]
            _,_,after=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
            need(after==inputs and sha256(actionpath)==ah and sha256(delistingpath)==dh and sha256(cal)==source["calendar_sha256"] and sha256(SIGNALS/"fundamental-signals.jsonl")==m["signals_sha256"] and sha256(SIGNALS/"fundamental-signals-manifest.json")==manifest_hash and source_identity(raw)==m["financial_sources"] and sha256(election_path)==election_hash and sha256(evidence_path)==evidence_hash,"input drift")
        finally:db.close()
    need(audit["sessions"]==len(days)==1338,"session coverage")
    for key,p in portfolios.items():
        need(p.index+1==len(days) and p.election_settled and "000666.SZ" not in p.holdings,"portfolio coverage")
        met=p.metrics()
        results[key]={"status":"COMPLETED_RESEARCH_ONLY",**{k:met.get(k) for k in ("total_return","annualized_return","max_drawdown","economic_win_rate","economic_profit_factor","closed_trades","fees_paid","stale_mark_count","blocked_sell_attempts")}}
    params={key:{"holding":hold,"positions":pos,"exposure_cap":cap,"rule":mode.upper()} for key,(k,hold,pos,cap,mode) in trials.items()}
    report={"status":"FAST_STRATEGY_V2_DEVELOPMENT","formal_backtest_ready":False,"start":int(start.strftime("%Y%m%d")),"end":int(end.strftime("%Y%m%d")),"audit":audit,"results":results,"parameters":params,"limitations":{"development_not_oos":True,"market_proxy_not_official_index":True,"ma_early_spread_cap_5pct":True,"cash_election_scenario":True,"unresolved_actions_fail_closed":True}}
    write_new(out/"report.json",report)

if __name__=="__main__":
    main()
