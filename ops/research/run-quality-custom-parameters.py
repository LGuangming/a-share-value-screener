#!/usr/bin/env python3
"""Execute two independent fundamental portfolios with the accepted P1 execution kernel.

No engine modification, no retry or relaxed action settlement, no production writes.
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
from value_screener.bt05_actions import Actions
from value_screener.bt05_delistings import Delistings
from value_screener.backtest_engine import BacktestConfig
from value_screener.technical_research import sha256,write_new
from value_screener.backtest_financial_daily import source_identity
from value_screener.archive_paths import RAW_PREFIX
from value_screener import fundamental_backtest_signals as fs
NET,QUALITY=fs.NET,fs.QUALITY
STRATEGIES=(NET,QUALITY)
# Fixed-evidence parameter trial; no website queue activation.
import re
def integer(s,lo,hi):
    if not re.fullmatch(r"[0-9]{1,8}",s) or not lo<=int(s)<=hi:raise ValueError("parameter range")
    return int(s)
def parameters(args):
    if len(args)!=7 or args[0]!="quality_momentum_v0" or args[6]!="none":raise ValueError("unsupported strategy or density")
    cap=integer(args[4],20,100)
    if cap not in (20,40,60,80,100):raise ValueError("unsupported exposure")
    return dict(initial_cash=integer(args[1],10000,10000000),holding_sessions=integer(args[2],5,20),max_positions=integer(args[3],1,10),exposure_cap=cap/100,stop_loss_rate=None if args[5]=="none" else integer(args[5],1,20)/100)
PARAMS=parameters(sys.argv[1:])
CASES={"custom":PARAMS["exposure_cap"]}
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
    config=BacktestConfig(**dict(accepted["config"],**{k:v for k,v in PARAMS.items() if k!="exposure_cap"}))
    fees,fee_hash=bt05.load_fees(None,config,start,end)
    need(fees.record()==accepted["fee_periods"],"fee assumptions")
    base=Path("/var/lib/ashare-generic-research-work/issue-6863070857/output/quality_momentum_v0")
    base_run=read(base/"run.json");base_summary=read(base/"summary.json")
    need(base_run["run_id"]==base_summary["run_id"]=="e0c286b8c7c336e6d219df7af40afb9f3415712075dfe73c4db52f08b11ca4f0"==bt05.identity({k:v for k,v in base_run.items() if k!="run_id"}),"baseline identity")
    need(base_run["inputs"]==source["inputs"] and base_run["fundamental_signal_manifest_sha256"]==manifest_hash and base_run["fundamental_signal_sha256"]==m["signals_sha256"] and base_run["action_input_sha256"]==ah and base_run["delisting_input_sha256"]==dh and base_run["fee_periods"]==fees.record(),"baseline comparability")
    need(sha256(base/"projection.json")=="297671041cb637d619e0916b8ee8c3384b86c3a463ca2a01b8f14cc4b4f83dfb","baseline projection identity")
    baseline=read(base/"projection.json")["metrics"]
    reports={};portfolios={};contracts={};refs={k:[] for k in CASES};prior={k:None for k in CASES}
    exposure={k:[] for k in CASES}
    for k,cap in CASES.items():
        path=out/k;path.mkdir()
        contract={"version":1,"status":bt05.STATUS,"formal_backtest_ready":False,"strategies":[QUALITY],"start":start.isoformat(),"end":end.isoformat(),"config":asdict(config),"inputs":source["inputs"],"fee_periods":fees.record(),"fee_input_sha256":fee_hash,"action_input_sha256":action_hash,"action_policy":bt05_actions.PROVIDER_POLICY,"delisting_input_sha256":delisting_hash,"delisting_policy":accepted["delisting_policy"],"code_sha256":{**accepted["code_sha256"],"fundamental_backtest_signals.py":sha256(src/"backend/value_screener/fundamental_backtest_signals.py"),"run-fundamental-portfolios.py":sha256(Path(__file__))},"fundamental_signal_manifest_sha256":manifest_hash,"fundamental_signal_sha256":m["signals_sha256"],"industry_snapshot_sha256":ih,"rebalance_sessions":20,"limitations":[x for x in m["limitations"] if x!="no_execution_yet"]+accepted["limitations"]+["custom_holding_period_fixed_signal_schedule_not_forced_rebalance","fundamental_research_not_certified"]}
        contract["exposure_cap"]=cap
        contract["baseline_run_id"]=base_run["run_id"]
        contract["limitations"].append("fixed_signal_schedule_custom_portfolio_parameters_entry_cap_not_hard_daily_cap")
        rid=bt05.identity(contract);record={"run_id":rid,**contract};contracts[k]=record
        write_new(path/"run.json",record);portfolios[k]=Portfolio(config,fees,actions,delistings,exposure_cap=cap)
    ages={};rows_seen=0
    with (work/"pipeline.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db=bt04.connect(out)
        try:
            mf,sf,inputs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
            need(inputs==accepted["inputs"],"market identity")
            for i,(_,ds) in enumerate(bt04.expected(sessions).items()):
                records={k:[] for k in portfolios};exec_days=[d for d in ds if start<=d<=end]
                if not portfolios:break
                for day,bars,eligible,factors in bt05.partition_days(db,mf[i],sf[i],ds,ages,source["technical_config"]["min_listing_sessions"]):
                    rows_seen+=len(bars)
                    if day<start:continue
                    for k,p in list(portfolios.items()):
                        try:
                            record=p.step(day,bars,eligible,factors,ranked.get(day,{}).get(QUALITY,[]))
                            records[k].append(record)
                            eq=record["equity"]["equity"]
                            exposure[k].append(sum(v.size*p.marks[c] for c,v in p.holdings.items())/eq if eq>0 else 0.)
                        except ValueError as e:
                            # Fail closed for this strategy; no fabricated partial return.
                            print("FUNDAMENTAL_PORTFOLIO_BLOCKED",k,day,str(e),flush=True)
                            reports[k]={"status":"EXECUTION_BLOCKED","blocked_day":int(day.strftime("%Y%m%d")),"completed_sessions":p.index,"formal_backtest_ready":False}
                            del portfolios[k]
                if not exec_days:continue
                month=exec_days[0].strftime("%Y-%m")
                for k,p in portfolios.items():
                    name="month-"+month+".json"
                    body={"run_id":contracts[k]["run_id"],"month":month,"previous_hash":prior[k],"sessions":[d.isoformat() for d in exec_days],"rows_seen":rows_seen,"ages":dict(ages),"portfolios":{QUALITY:p.checkpoint()},"records":{QUALITY:records[k]}}
                    h=bt05.identity(body);write_new(out/k/name,{"body":body,"sha256":h})
                    prior[k]=h;refs[k].append({"file":name,"sha256":h})
            _,_,after=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
            need(after==inputs and sha256(industry)==ih and source_identity(raw)==m["financial_sources"] and sha256(actionpath)==ah and sha256(delistingpath)==dh and sha256(cal)==source["calendar_sha256"] and sha256(SIGNALS/"fundamental-signals-manifest.json")==manifest_hash and sha256(SIGNALS/"fundamental-signals.jsonl")==m["signals_sha256"],"input drift")
        finally:db.close()
    spec=importlib.util.spec_from_file_location("exporter",src/"ops/research/validate-fundamental-publication.py")
    exporter=importlib.util.module_from_spec(spec);spec.loader.exec_module(exporter)
    keys=("total_return","annualized_return","max_drawdown","economic_win_rate","economic_profit_factor","sharpe_zero_rf","closed_trades","delisting_settlements","economic_exits","stale_mark_count","blocked_sell_attempts","fees_paid","open_positions")
    for k,p in portfolios.items():
        need(p.index+1==len(days)==len(exposure[k]),"session coverage")
        metrics=p.metrics()
        summary={"run_id":contracts[k]["run_id"],"status":bt05.STATUS,"formal_backtest_ready":False,"sessions":len(days),"rows_seen_including_warmup":rows_seen,"checkpoints":refs[k],"results":{QUALITY:{"metrics":metrics,"final_positions":p.checkpoint()["holdings"],"final_cash":p.cash,"final_dividend_receivables":p.checkpoint()["receivables"]}}}
        write_new(out/k/"summary.json",summary)
        projection=exporter.export_run(out/k)[QUALITY]
        need(projection["config"]==asdict(config) and projection["policy"]["exposure_cap"]==CASES[k],"projection parameter identity")
        write_new(out/k/"projection.json",projection)
        reports[k]={"projection_sha256":sha256(out/k/"projection.json"),"status":"COMPLETED_NOT_CERTIFIED","formal_backtest_ready":False,"sessions":len(days),"run_id":contracts[k]["run_id"],"summary_sha256":sha256(out/k/"summary.json"),
            "entry_exposure_cap":CASES[k],"average_close_exposure":sum(exposure[k])/len(days),"max_close_exposure":max(exposure[k]),"close_exposure_above_cap_days":sum(v>CASES[k]+1e-8 for v in exposure[k]),"historical_drawdown_within_20pct":metrics["max_drawdown"]>=-0.20,"metrics":{x:metrics[x] for x in keys}}
    write_new(out/"report.json",{"status":"QUALITY_CUSTOM_PARAMETER_RESEARCH","formal_backtest_ready":False,"parameters":PARAMS,"baseline_run_id":base_run["run_id"],"baseline_metrics":{x:baseline[x] for x in keys},"results":reports,"signal_manifest_sha256":manifest_hash})
if __name__=="__main__":
    import traceback,re
    try:main()
    except Exception as e:
        traceback.print_exc()
        frame=traceback.extract_tb(e.__traceback__)[-1]
        reason=re.sub("[^A-Z0-9_]","_",str(e).upper())[:100] if type(e) is ValueError and re.fullmatch("[A-Za-z0-9 _-]{1,100}",str(e)) else "CHECK_LOCAL_LOG"
        write_new(out/"report.json",{"status":"FUNDAMENTAL_EXECUTION_BLOCKED","formal_backtest_ready":False,"exception":type(e).__name__.upper(),"source_file":re.sub("[^A-Z0-9_]","_",Path(frame.filename).name.upper()),"source_line":frame.lineno,"reason":reason})
