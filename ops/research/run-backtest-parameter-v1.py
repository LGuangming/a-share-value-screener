#!/usr/bin/env python3
"""P1 isolated portfolio-parameter jobs; fixed evidence, no arbitrary paths or commands."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

TREND="ma_trend_research_v0"
REVERSAL="oversold_reversion_v0"
REFERENCE="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d"
DENSITY_REFERENCE="670fd434bdb820f928853b0b73b276bf012559de92fcfdacc6442abecb34c5bf"
REPLAY="a2445b83ea651d15f655e9ca9d7f655bc9281d7bf35849107e2a5941768b474a"

def need(ok, msg):
    if not ok:
        raise ValueError(msg)

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def integer(s, lo, hi):
    need(re.fullmatch(r"[0-9]{1,8}", s) is not None, "integer parameter")
    n=int(s)
    need(lo<=n<=hi, "parameter range")
    return n

def parse(args):
    # Seven bounded fields only; no filenames, code, fees or dates supplied by caller.
    need(len(args)==7, "expected seven portfolio parameters")
    strategy, cash, holding, positions, cap, stop, density=args
    need(strategy in (TREND, REVERSAL), "unsupported strategy")
    cap=integer(cap,20,100)
    need(cap in (20,40,60,80,100), "unsupported exposure cap")
    stop=None if stop=="none" else integer(stop,1,20)/100
    density=None if density=="none" else integer(density,5,20)
    need(density is None or (strategy==REVERSAL and density in (5,10,15,20)), "unsupported density")
    return {"strategy":strategy,"initial_cash":integer(cash,10000,10000000),
            "holding_sessions":integer(holding,5,20),"max_positions":integer(positions,1,10),
            "exposure_cap":cap/100,"stop_loss_rate":stop,"min_reversal_signals":density}

def main():
    need(len(sys.argv)>=2 and sys.argv[1] in ("validate","run","replay"), "fixed mode")
    mode=sys.argv[1]
    src=Path(os.environ["ASHARE_SOURCE_ROOT"])
    out=Path(os.environ["ASHARE_JOB_OUTPUT"])
    work=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
    sys.path.insert(0,str(src/"backend"))
    from value_screener import bt05_research as bt05
    from value_screener.technical_research import sha256,write_new
    from value_screener.backtest_engine import BacktestConfig
    ref=read(work/"i4-v1-delisting-stress/run.json")
    need(ref["run_id"]==REFERENCE==bt05.identity({k:v for k,v in ref.items() if k!="run_id"}), "reference identity")
    prior=read(Path("/var/lib/ashare-generic-research-work/issue-6811828885/output/portfolio/run.json"))
    need(prior["run_id"]==DENSITY_REFERENCE==bt05.identity({k:v for k,v in prior.items() if k!="run_id"}), "density reference")
    for name,h in prior["code_sha256"].items():
        need(sha256(src/"backend/value_screener"/name)==h or name in ("bt05_research.py","bt05_portfolio.py"), "dependency mismatch")
    # Compare to the exact engine used by the already completed exposure sweep.
    accepted=read(Path("/var/lib/ashare-generic-research-work/issue-6812246758/output/density10_cap40/run.json"))
    need(accepted["run_id"]==REPLAY==bt05.identity({k:v for k,v in accepted.items() if k!="run_id"}),"accepted identity")
    for name,h in accepted["code_sha256"].items():
        need(sha256(src/"backend/value_screener"/name)==h, "accepted engine identity mismatch")
    if mode=="replay":
        need(len(sys.argv)==2,"replay takes no parameters")
        p={"strategy":REVERSAL,"initial_cash":accepted["config"]["initial_cash"],
           "holding_sessions":accepted["config"]["holding_sessions"],"max_positions":accepted["config"]["max_positions"],
           "exposure_cap":accepted["exposure_cap"],"stop_loss_rate":accepted["config"]["stop_loss_rate"],
           "min_reversal_signals":accepted["min_reversal_signals"]}
    else:
        p=parse(sys.argv[2:])
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    actions=work/"settlement-v5/dividend-candidates.json"
    signals=work/"settlement-v5/signals"
    events=src/"backend/tests/fixtures/bt05-i4-delisting-pilot.json"
    need(sha256(cal)==cfg["calendar_sha256"],"calendar identity")
    need(sha256(actions)==ref["action_input_sha256"] and sha256(events)==ref["delisting_input_sha256"],"action identity")
    for sh in ref["signals"]:
        n=sh["shard"]
        need(sha256(signals/f"shard-{n:03d}.json")==sh["receipt"] and sha256(signals/f"shard-{n:03d}.jsonl")==sh["data"],"signal identity")
    for k in ("inputs","signals","action_input_sha256","delisting_input_sha256","bt04_run_id","fee_periods","fee_input_sha256"):
        need(accepted[k]==ref[k],"reference evidence differs")
    config=dict(accepted["config"],**{k:p[k] for k in ("initial_cash","holding_sessions","max_positions","stop_loss_rate")})
    BacktestConfig(**config)
    report={"status":"PARAMETER_VALIDATED_NOT_EXECUTED","formal_backtest_ready":False,
            "reference_run_id":REPLAY,"request_id":bt05.identity(p),
            "parameters":{**p,"strategy": "REVERSAL" if p["strategy"]==REVERSAL else "TREND"}}
    if mode=="validate":
        write_new(out/"report.json",report)
        return
    scratch=out/"scratch";scratch.mkdir()
    folder=out/"portfolio";folder.mkdir()
    cp=folder/"execution-config.json";write_new(cp,config)
    with (work/"pipeline.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        bt05.run(argparse.Namespace(market=Path(cfg["market"]),security=Path(cfg["security"]),
            signals=signals,scratch=scratch,output=folder,calendar=cal,start=date.fromisoformat(ref["start"]),
            end=date.fromisoformat(ref["end"]),config=cp,fees=None,actions=actions,
            provider_candidate_sha256=ref["action_input_sha256"],delistings=events,
            strategies=[p["strategy"]],min_reversal_signals=p["min_reversal_signals"],exposure_cap=p["exposure_cap"]))
    run=read(folder/"run.json");summary=read(folder/"summary.json")
    need(run["run_id"]==summary["run_id"]==bt05.identity({k:v for k,v in run.items() if k!="run_id"}),"run identity")
    need(run["config"]==config and run["strategies"]==[p["strategy"]] and run.get("exposure_cap",1.)==p["exposure_cap"]
         and run.get("min_reversal_signals")==p["min_reversal_signals"],"parameter identity")
    for k in ("inputs","signals","action_input_sha256","delisting_input_sha256","bt04_run_id","fee_periods","fee_input_sha256"):
        need(run[k]==accepted[k],"run evidence differs")
    need(summary["sessions"]==1338 and summary["rows_seen_including_warmup"]==4529503 and summary["formal_backtest_ready"] is False,"coverage")
    prev=None;count=0
    for item in summary["checkpoints"]:
        body,h=bt05.verify_checkpoint(folder/item["file"],run["run_id"],prev)
        need(h==item["sha256"],"checkpoint digest");prev=h
        count+=len(body["records"][p["strategy"]])
    need(count==1338,"checkpoint coverage")
    if mode=="replay":
        need(run["run_id"]==REPLAY,"replay run differs")
        prior_summary=read(Path("/var/lib/ashare-generic-research-work/issue-6812246758/output/density10_cap40/summary.json"))
        need(summary["results"]==prior_summary["results"] and summary["checkpoints"]==prior_summary["checkpoints"],"replay result differs")
    m=summary["results"][p["strategy"]]["metrics"]
    report.update(status="PARAMETER_RUN_COMPLETED_NOT_CERTIFIED",run_id=run["run_id"],sessions=count,
                  replay_verified=mode=="replay",metrics={k:m.get(k) for k in ("total_return","annualized_return","max_drawdown","economic_profit_factor","economic_win_rate","closed_trades","fees_paid","stale_mark_count","blocked_sell_attempts")})
    write_new(out/"report.json",report)

if __name__=="__main__":
    main()
