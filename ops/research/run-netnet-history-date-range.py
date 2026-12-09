#!/usr/bin/env python3
"""Execute two independent fundamental portfolios with the accepted P1 execution kernel.

Research-only voluntary delisting cash-election scenario; no production writes.
"""
from dataclasses import asdict
from datetime import date
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import sys
from collections import defaultdict
from math import isfinite

src=Path(os.environ["ASHARE_SOURCE_ROOT"]);out=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(src/"backend"))
from value_screener import bt05_research as bt05, bt04_research as bt04, bt05_actions
from value_screener.bt05_portfolio import Portfolio
from value_screener.netnet_cash_election_parameters import CashElectionPortfolio, ELECTION_POLICY, RECORD, EXERCISE, SETTLEMENT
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
# Fixed-evidence parameter trial; no website queue activation.
import re
def integer(s,lo,hi):
    if not re.fullmatch(r"[0-9]{1,8}",s) or not lo<=int(s)<=hi:raise ValueError("parameter range")
    return int(s)
def parameters(args):
    if len(args)!=7 or args[0]!="netnet_v1" or args[6]!="none":raise ValueError("unsupported strategy or density")
    cap=integer(args[4],20,100)
    if cap not in (20,40,60,80,100):raise ValueError("unsupported exposure")
    return dict(initial_cash=integer(args[1],10000,10000000),holding_sessions=integer(args[2],5,250),max_positions=integer(args[3],1,20),exposure_cap=cap/100,stop_loss_rate=None if args[5]=="none" else integer(args[5],1,20)/100)
need_dates=sys.argv[8:]
if len(sys.argv)!=10 or not all(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",v) for v in need_dates):raise ValueError("exact start and end required")
REQUEST_START,REQUEST_END=map(date.fromisoformat,need_dates)
PARAMS=parameters(sys.argv[1:8])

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
    need(start<=REQUEST_START<REQUEST_END<=end,"date range outside verified history")
    selected_days=[d for d in days if REQUEST_START<=d<=REQUEST_END]
    need(len(selected_days)>=20,"minimum 20 trading sessions")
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
    config=BacktestConfig(**dict(accepted["config"],**{k:v for k,v in PARAMS.items() if k!="exposure_cap"}))
    fees,fee_hash=bt05.load_fees(None,config,start,end)
    need(fees.record()==accepted["fee_periods"],"fee assumptions")
    evidence_path=Path("/var/lib/ashare-generic-research-work/issue-6863676341/output/report.json")
    evidence_hash=sha256(evidence_path)
    actions=review.overlay(actions,provider,ah,read(evidence_path),sessions)
    election_path=Path("/var/lib/ashare-generic-research-work/issue-6864366588/output/report.json")
    election_hash=sha256(election_path);election=read(election_path)
    need(election["status"]=="NETNET_CASH_CHOICE_EVIDENCE" and election["code"]==666 and election["official_record_day"]==20230922 and election["official_exercise_first"]==20231013 and election["official_exercise_last"]==20231019 and election["official_exercise_price"]==9.24 and election["official_delist_day"]==20231026,"election evidence")
    need(all(election["ownership"][k]["shares"]==1800 for k in ("day_20230922","day_20231013","day_20231016")),"ownership evidence")
    reports={};portfolios={};contracts={};refs={k:[] for k in SELECTED};prior={k:None for k in SELECTED}
    for k in SELECTED:
        path=out/k;path.mkdir()
        contract={"version":1,"status":bt05.STATUS,"formal_backtest_ready":False,"strategies":[k],"start":REQUEST_START.isoformat(),"end":REQUEST_END.isoformat(),"config":asdict(config),"inputs":source["inputs"],"fee_periods":fees.record(),"fee_input_sha256":fee_hash,"action_input_sha256":action_hash,"action_policy":bt05_actions.PROVIDER_POLICY,"delisting_input_sha256":delisting_hash,"delisting_policy":accepted["delisting_policy"],"code_sha256":{**accepted["code_sha256"],"fundamental_backtest_signals.py":sha256(src/"backend/value_screener/fundamental_backtest_signals.py"),"run-fundamental-portfolios.py":sha256(Path(__file__))},"fundamental_signal_manifest_sha256":manifest_hash,"fundamental_signal_sha256":m["signals_sha256"],"industry_snapshot_sha256":ih,"rebalance_sessions":20,"limitations":[x for x in m["limitations"] if x!="no_execution_yet"]+accepted["limitations"]+["custom_holding_period_fixed_signal_schedule_not_forced_rebalance","fresh_cash_at_selected_start_no_prior_holdings","historically_anchored_rebalance_calendar","fundamental_research_not_certified"]}
        contract["action_review_policy"]=review.POLICY
        contract["action_review_evidence_sha256"]=evidence_hash
        contract["action_review_candidate_id"]=review.CANDIDATE_ID
        contract["action_review_source"]=review.ANNOUNCEMENT
        contract["code_sha256"]["netnet_subtick_cash_review.py"]=sha256(src/"backend/value_screener/netnet_subtick_cash_review.py")
        contract["limitations"].append(review.POLICY)
        contract["exposure_cap"]=PARAMS["exposure_cap"]
        contract["cash_election_policy"]=ELECTION_POLICY
        contract["cash_election_evidence_sha256"]=election_hash
        contract["code_sha256"]["netnet_cash_election_parameters.py"]=sha256(src/"backend/value_screener/netnet_cash_election_parameters.py")
        contract["limitations"].extend(["ordinary_account_eligible_full_election_assumed","cash_election_costs_zero_assumption","settlement_cash_available_next_session","no_account_level_execution_certification"])
        rid=bt05.identity(contract);record={"run_id":rid,**contract};contracts[k]=record
        write_new(path/"run.json",record);p=CashElectionPortfolio(config,fees,actions,delistings,exposure_cap=PARAMS['exposure_cap']);portfolios[k]=p
        # A fresh portfolio has no pre-start ownership or election entitlement.
        p.election_registered=REQUEST_START>RECORD
        p.election_exercised=REQUEST_START>EXERCISE
        p.election_settled=REQUEST_START>SETTLEMENT
    ages={};rows_seen=0
    with (work/"pipeline.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db=bt04.connect(out)
        try:
            mf,sf,inputs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
            need(inputs==accepted["inputs"],"market identity")
            for i,(_,ds) in enumerate(bt04.expected(sessions).items()):
                records={k:[] for k in portfolios};exec_days=[d for d in ds if REQUEST_START<=d<=REQUEST_END]
                if not portfolios:break
                for day,bars,eligible,factors in bt05.partition_days(db,mf[i],sf[i],ds,ages,source["technical_config"]["min_listing_sessions"]):
                    rows_seen+=len(bars)
                    if not REQUEST_START<=day<=REQUEST_END:continue
                    for k,p in list(portfolios.items()):
                        try:records[k].append(p.step(day,bars,eligible,factors,ranked.get(day,{}).get(k,[])))
                        except ValueError as e:
                            # Fail closed for this strategy; no fabricated partial return.
                            print("FUNDAMENTAL_PORTFOLIO_BLOCKED",k,day,str(e),flush=True)
                            reason=next((tag for tag,phrase in (("UNSUPPORTED_ACTION","Unsupported corporate action"),("FACTOR_GAP","Corporate action or factor gap"),("UNRECONCILED_ACTION","Unreconciled corporate action"),("OVERLAPPING_ACTION","Overlapping corporate action"),("DELISTING_CONFLICT","Delisting evidence conflicts")) if phrase in str(e)),"UNKNOWN")
                            reports[k]={"status":"EXECUTION_BLOCKED","reason":reason,"blocked_day":int(day.strftime("%Y%m%d")),"completed_sessions":p.index,"formal_backtest_ready":False}
                            del portfolios[k]
                if not exec_days:continue
                month=exec_days[0].strftime("%Y-%m")
                for k,p in portfolios.items():
                    name="month-"+month+".json"
                    body={"run_id":contracts[k]["run_id"],"month":month,"previous_hash":prior[k],"sessions":[d.isoformat() for d in exec_days],"rows_seen":rows_seen,"ages":dict(ages),"portfolios":{k:p.checkpoint()},"records":{k:records[k]}}
                    h=bt05.identity(body);write_new(out/k/name,{"body":body,"sha256":h})
                    prior[k]=h;refs[k].append({"file":name,"sha256":h})
            _,_,after=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
            need(after==inputs and sha256(election_path)==election_hash and sha256(evidence_path)==evidence_hash and sha256(industry)==ih and source_identity(raw)==m["financial_sources"] and sha256(actionpath)==ah and sha256(delistingpath)==dh and sha256(cal)==source["calendar_sha256"] and sha256(SIGNALS/"fundamental-signals-manifest.json")==manifest_hash and sha256(SIGNALS/"fundamental-signals.jsonl")==m["signals_sha256"],"input drift")
        finally:db.close()
    for k,p in portfolios.items():
        need(p.index+1==len(selected_days),"session coverage")
        if REQUEST_END>=SETTLEMENT:
            need(p.election_settled and abs(p.election_cash-p.election_shares*9.24)<1e-7,"cash election settlement")
        summary={"run_id":contracts[k]["run_id"],"status":bt05.STATUS,"formal_backtest_ready":False,"sessions":len(selected_days),"rows_seen_including_warmup":rows_seen,"checkpoints":refs[k],"results":{k:{"metrics":p.metrics(),"final_positions":p.checkpoint()["holdings"],"final_cash":p.cash,"final_dividend_receivables":p.checkpoint()["receivables"]}}}
        write_new(out/k/"summary.json",summary)
        records=[a for ref in refs[k] for record in read(out/k/ref["file"])["body"]["records"][k] for a in record["corporate_actions"] if a.get("type")=="CASH_ELECTION_SCENARIO"]
        need(len(records)==int(p.election_settled and p.election_shares>0) and (not records or records[0]["shares"]==p.election_shares and records[0]["cash_received"]==p.election_cash),"cash ledger reconciliation")
        if REQUEST_END>=SETTLEMENT:need("000666.SZ" not in p.holdings,"unsettled cash election")
        spec=importlib.util.spec_from_file_location("exporter",src/"ops/research/validate-fundamental-publication.py")
        exporter=importlib.util.module_from_spec(spec);spec.loader.exec_module(exporter)
        projection=exporter.export_run(out/k)[NET]
        need(projection["config"]==asdict(config) and projection["policy"]["exposure_cap"]==PARAMS["exposure_cap"],"projection identity")
        write_new(out/k/"projection.json",projection)
        metrics=p.metrics()
        selected={x:metrics[x] for x in ("total_return","annualized_return","max_drawdown","economic_win_rate","economic_profit_factor","sharpe_zero_rf","closed_trades","delisting_settlements","economic_exits","stale_mark_count","blocked_sell_attempts","fees_paid","open_positions")}
        reports[k]={"status":"COMPLETED_NOT_CERTIFIED","formal_backtest_ready":False,"sessions":len(selected_days),"run_id":contracts[k]["run_id"],"metrics":selected,"projection_sha256":sha256(out/k/"projection.json"),"cash_election_shares":p.election_shares,"cash_election_received":p.election_cash,"summary_sha256":sha256(out/k/"summary.json")}
    write_new(out/"report.json",{"status":"NETNET_CUSTOM_DATE_RANGE_RESEARCH","requested_start":int(REQUEST_START.strftime("%Y%m%d")),"requested_end":int(REQUEST_END.strftime("%Y%m%d")),"actual_start":int(selected_days[0].strftime("%Y%m%d")),"actual_end":int(selected_days[-1].strftime("%Y%m%d")),"parameters":PARAMS,"formal_backtest_ready":False,"results":reports,"signal_manifest_sha256":manifest_hash})
if __name__=="__main__":
    import traceback,re
    try:main()
    except Exception as e:
        traceback.print_exc()
        frame=traceback.extract_tb(e.__traceback__)[-1]
        reason=re.sub("[^A-Z0-9_]","_",str(e).upper())[:100] if type(e) is ValueError and re.fullmatch("[A-Za-z0-9 _-]{1,100}",str(e)) else "CHECK_LOCAL_LOG"
        write_new(out/"report.json",{"status":"FUNDAMENTAL_EXECUTION_BLOCKED","formal_backtest_ready":False,"exception":type(e).__name__.upper(),"source_file":re.sub("[^A-Z0-9_]","_",Path(frame.filename).name.upper()),"source_line":frame.lineno,"reason":reason})
