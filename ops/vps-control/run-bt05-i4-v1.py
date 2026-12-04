#!/usr/bin/env python3
"""Fixed I4-V1 research pilot using the completed V5 baseline inputs.
No network, production database, or writes to original V5 artifacts.
"""
import argparse
from dataclasses import asdict
from datetime import date
import fcntl
import json
import os
from pathlib import Path
import pwd
import sys

SOURCE=Path(__file__).resolve().parents[2]
WORK=Path("/var/lib/ashare-research-work/bt05-h1-v3")
BASE=WORK/"settlement-v5"
OUT=WORK/"i4-v1-delisting-stress"
REF=Path("/etc/ashare-control/bt05-h1-reference")
BASE_ID="c26c22beb5686b2b12382e5cc40ab02b77d3198eacbd84f28c7c47bcd02430f9"
MATCH=("bt04_run_id","signals","inputs","start","end","config","strategies",
       "fee_periods","fee_input_sha256","action_input_sha256","action_policy")
def require(ok,message):
    if not ok:raise ValueError(message)
def read(path):
    return json.loads(path.read_text())
def main():
    require(len(sys.argv)==1 and pwd.getpwuid(os.geteuid()).pw_name=="ashare-research","fixed research UID required")
    sys.path.insert(0,str(SOURCE/"backend"))
    from value_screener import bt05_research as bt05,bt04_research as bt04,bt05_walk_forward as wf
    from value_screener.backtest_engine import BacktestConfig
    from value_screener.technical_research import sha256,write_new
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    baseline=read(BASE/"portfolio/run.json");summary=read(BASE/"portfolio/summary.json")
    require(baseline["run_id"]==summary["run_id"]==BASE_ID and
            bt05.identity({k:v for k,v in baseline.items() if k!="run_id"})==BASE_ID,
            "unexpected V5 run")
    require(summary["sessions"]==1338 and summary["formal_backtest_ready"] is False,"baseline coverage")
    config_path=WORK/"config.json"
    require(asdict(BacktestConfig(**read(config_path)))==baseline["config"],"execution config differs")
    require(baseline["fee_input_sha256"] is None,"unexpected fee source")
    candidate=BASE/"dividend-candidates.json";action_hash=sha256(candidate)
    require(action_hash==baseline["action_input_sha256"],"dividend evidence differs")
    calendar=REF/"calendar.json";benchmark=REF/"benchmark-000300.SH.json"
    require(sha256(calendar)==cfg["calendar_sha256"] and sha256(benchmark)==cfg["benchmark_sha256"],"reference changed")
    signals=BASE/"signals";signal_contract=read(signals/"run.json")
    require(signal_contract["run_id"]==baseline["bt04_run_id"] and signal_contract["inputs"]==baseline["inputs"],"signal scope changed")
    for sh in baseline["signals"]:
        n=sh["shard"]
        require(sha256(signals/f"shard-{n:03d}.json")==sh["receipt"] and
                sha256(signals/f"shard-{n:03d}.jsonl")==sh["data"],"signal bytes differ")
    for name,h in baseline["code_sha256"].items():
        if name not in ("bt05_research.py","bt05_portfolio.py"):
            require(sha256(SOURCE/"backend/value_screener"/name)==h,"unexpected engine dependency change: "+name)
    events=SOURCE/"backend/tests/fixtures/bt05-i4-delisting-pilot.json"
    for p in (WORK,BASE,OUT):
        require(p.resolve()==p,"symlink research directory")
    OUT.mkdir(mode=0o700,exist_ok=True)
    start,end=map(date.fromisoformat,(baseline["start"],baseline["end"]))
    # One job at a time across the H1 research workspace.
    with (WORK/"pipeline.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        bt05.run(argparse.Namespace(market=Path(cfg["market"]),security=Path(cfg["security"]),
            signals=signals,scratch=WORK/"scratch",output=OUT,calendar=calendar,
            start=start,end=end,config=config_path,fees=None,actions=candidate,
            provider_candidate_sha256=action_hash,delistings=events,strategies=baseline["strategies"]))
        new=read(OUT/"run.json");result=read(OUT/"summary.json")
        require(all(new[k]==baseline[k] for k in MATCH),"non-delisting input changed")
        require(result["sessions"]==summary["sessions"] and result["rows_seen_including_warmup"]==summary["rows_seen_including_warmup"],"coverage differs")
        sessions=bt04.read_calendar(calendar,start,end)
        levels,bench=wf.benchmark(benchmark,sessions)
        report={"status":"I4_V1_PILOT_COMPLETED_NOT_CERTIFIED","formal_backtest_ready":False,
                "baseline_run_id":BASE_ID,"stress_run_id":result["run_id"],"sessions":result["sessions"],
                "delisting_evidence_sha256":new["delisting_input_sha256"],"benchmark":bench,"results":{}}
        for k in baseline["strategies"]:
            old=summary["results"][k]["metrics"];current=result["results"][k]["metrics"]
            old_comp=wf.comparison(BASE/"portfolio",summary,k,levels,sessions,baseline["config"]["initial_cash"])
            comp=wf.comparison(OUT,result,k,levels,sessions,baseline["config"]["initial_cash"])
            fields=("total_return","annualized_return","max_drawdown","win_rate","profit_factor","closed_trades",
                "blocked_sell_attempts","stale_mark_count","fees_paid","open_positions","sharpe_zero_rf",
                "delisting_settlements","delisting_net_pnl","economic_exits","economic_win_rate","economic_profit_factor")
            report["results"][k]={"v5":{f:old[f] for f in fields if f in old},
                "i4_v1":{f:current[f] for f in fields if f in current},
                "return_difference":current["total_return"]-old["total_return"],
                "v5_benchmark_excess":old_comp["excess_return_difference"],
                "i4_v1_benchmark_excess":comp["excess_return_difference"]}
        target=OUT/"comparison.json"
        if target.exists():require(read(target)==report,"comparison changed")
        else:write_new(target,report)
        print(json.dumps(report,indent=2,allow_nan=False))
if __name__=="__main__":main()
