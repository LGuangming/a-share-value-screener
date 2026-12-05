#!/usr/bin/env python3
"""I7 diagnostic sweep, using immutable I4/I6 inputs and a new job output directory."""
import argparse
import fcntl
import json
import os
from datetime import date
from pathlib import Path
import sys
import traceback

SRC=Path(os.environ["ASHARE_SOURCE_ROOT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
BASE=WORK/"settlement-v5"
I4=WORK/"i4-v1-delisting-stress"
I6=WORK/"i6-stop-sensitivity"
REFERENCE="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d"

sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_research as bt05
from value_screener.technical_research import sha256,write_new

def require(ok,msg):
    if not ok:
        raise ValueError(msg)
def read(p):
    return json.loads(p.read_text())
def contract(doc):
    return {k:v for k,v in doc.items() if k not in ("run_id","config")}

fields=("total_return","annualized_return","max_drawdown","win_rate","profit_factor",
        "economic_win_rate","economic_profit_factor","closed_trades","economic_exits",
        "fees_paid","sharpe_zero_rf","blocked_sell_attempts","stale_mark_count",
        "delisting_settlements","delisting_net_pnl","traded_notional","open_positions")

def extract(summary):
    return {k:{f:v["metrics"].get(f) for f in fields}
            for k,v in summary["results"].items()}

def check_run(run,summary,reference,expected,rows):
    require(run["run_id"]==summary["run_id"]==bt05.identity(
        {k:v for k,v in run.items() if k!="run_id"}),"run identity")
    require(contract(run)==contract(reference) and run["config"]==expected,
            "non-experiment inputs changed")
    require(summary["sessions"]==1338 and summary["rows_seen_including_warmup"]==rows,
            "coverage changed")
    require(summary["formal_backtest_ready"] is False,"unexpected formal certification")

def main():
    require(len(sys.argv)==1,"fixed I7 experiment")
    ref=read(I4/"run.json")
    baseline=read(I4/"summary.json")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    require(ref["run_id"]==REFERENCE,"unexpected I4 reference")
    rows=baseline["rows_seen_including_warmup"]
    require(rows==4529503,"unexpected baseline rows")
    check_run(ref,baseline,ref,ref["config"],rows)
    require(ref["config"]["holding_sessions"]==10 and ref["config"]["max_positions"]==5
            and ref["config"]["stop_loss_rate"]==.05 and ref["fee_input_sha256"] is None,
            "unexpected baseline config")
    for name,h in ref["code_sha256"].items():
        require(sha256(SRC/"backend/value_screener"/name)==h,"engine mismatch: "+name)
    actions=BASE/"dividend-candidates.json"
    events=SRC/"backend/tests/fixtures/bt05-i4-delisting-pilot.json"
    calendar=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    require(sha256(actions)==ref["action_input_sha256"],"action evidence")
    require(sha256(events)==ref["delisting_input_sha256"],"delisting evidence")
    require(sha256(calendar)==cfg["calendar_sha256"],"calendar evidence")
    signals=BASE/"signals"
    for sh in ref["signals"]:
        n=sh["shard"]
        require(sha256(signals/f"shard-{n:03d}.json")==sh["receipt"] and
                sha256(signals/f"shard-{n:03d}.jsonl")==sh["data"],"signal evidence")
    no_stop=read(I6/"stop_none"/"run.json")
    no_stop_result=read(I6/"stop_none"/"summary.json")
    check_run(no_stop,no_stop_result,ref,dict(ref["config"],stop_loss_rate=None),rows)
    i6=read(I6/"comparison.json")
    require(i6["reference_run_id"]==REFERENCE and i6["sessions"]==1338 and
            i6["formal_backtest_ready"] is False,"I6 report identity")
    for label, summary in (("stop_05",baseline),("stop_none",no_stop_result)):
        for k,m in i6["results"][label].items():
            require(all(summary["results"][k]["metrics"].get(f)==v for f,v in m.items()),
                    "I6 report differs from summary")
    start,end=map(date.fromisoformat,(ref["start"],ref["end"]))
    scratch=OUT/"scratch"
    runs=OUT/"runs"
    scratch.mkdir(mode=0o700)
    runs.mkdir(mode=0o700)
    report={"status":"I7_RESEARCH_NOT_CERTIFIED","formal_backtest_ready":False,
            "sessions":1338,"reference_run_id":REFERENCE,"completed_new_runs":0,
            "failed_new_runs":0,
            "results":{"hold10_pos5_stop05":{"status":"COMPLETED","results":extract(baseline)},
                       "hold10_pos5_none":{"status":"COMPLETED","results":extract(no_stop_result)}}}
    # The baseline workspace is mounted read-only. Lock the existing pipeline
    # file without opening for write; never create or change original artifacts.
    with (WORK/"pipeline.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for hold,positions in ((5,5),(20,5),(10,10)):
            for stop in (.05,None):
                label=f"hold{hold}_pos{positions}_{'stop05' if stop else 'none'}"
                folder=runs/label
                folder.mkdir(mode=0o700)
                config=dict(ref["config"],holding_sessions=hold,
                            max_positions=positions,stop_loss_rate=stop)
                config_path=folder/"execution-config.json"
                write_new(config_path,config)
                print("I7_START",label,flush=True)
                try:
                    bt05.run(argparse.Namespace(market=Path(cfg["market"]),security=Path(cfg["security"]),
                        signals=signals,scratch=scratch,output=folder,calendar=calendar,
                        start=start,end=end,config=config_path,fees=None,actions=actions,
                        provider_candidate_sha256=ref["action_input_sha256"],
                        delistings=events,strategies=ref["strategies"]))
                    run=read(folder/"run.json")
                    summary=read(folder/"summary.json")
                    check_run(run,summary,ref,config,rows)
                    report["results"][label]={"status":"COMPLETED","run_id":run["run_id"],
                        "holding_sessions":hold,"max_positions":positions,"stop_loss_rate":stop,
                        "results":extract(summary)}
                    report["completed_new_runs"]+=1
                except Exception:
                    traceback.print_exc()
                    report["results"][label]={"status":"FAILED","holding_sessions":hold,
                        "max_positions":positions,"stop_loss_rate":stop,
                        "checkpoint_count":len(list(folder.glob("month-*.json")))}
                    report["failed_new_runs"]+=1
                print("I7_END",label,report["results"][label]["status"],flush=True)
    if report["failed_new_runs"]:
        report["status"]="I7_PARTIAL_BLOCKED_NOT_CERTIFIED"
    write_new(OUT/"report.json",report)
    print(json.dumps(report,indent=2,allow_nan=False),flush=True)

if __name__=="__main__":
    main()
