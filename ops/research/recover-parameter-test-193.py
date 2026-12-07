#!/usr/bin/env python3
"""Recover expired parameter test without repeating existing execution."""
import json, os, runpy, sys
from pathlib import Path
src=Path(os.environ["ASHARE_SOURCE_ROOT"])
out=Path(os.environ["ASHARE_JOB_OUTPUT"])
old=Path("/var/lib/ashare-generic-research-work/issue-6842089253")
sys.path.insert(0,str(src/"backend"))
from value_screener import bt05_research as bt05
from value_screener.technical_research import write_new
strategy="oversold_reversion_v0"
def verify(folder):
    d=json.loads((folder/"report.json").read_text())
    run=json.loads((folder/"portfolio/run.json").read_text())
    s=json.loads((folder/"portfolio/summary.json").read_text())
    assert d["status"]=="PARAMETER_RUN_COMPLETED_NOT_CERTIFIED" and d["formal_backtest_ready"] is False
    assert d["parameters"]==dict(strategy="REVERSAL",initial_cash=200000,holding_sessions=10,max_positions=5,exposure_cap=.4,stop_loss_rate=None,min_reversal_signals=10)
    assert run["run_id"]==s["run_id"]==d["run_id"]==bt05.identity({k:v for k,v in run.items() if k!="run_id"})
    assert run["run_id"]!="a2445b83ea651d15f655e9ca9d7f655bc9281d7bf35849107e2a5941768b474a"
    assert run["config"]["initial_cash"]==200000 and s["sessions"]==1338 and d["sessions"]==1338 and s["formal_backtest_ready"] is False
    assert run["config"]["holding_sessions"]==10 and run["config"]["max_positions"]==5 and run["config"]["stop_loss_rate"] is None and run["exposure_cap"]==.4 and run["min_reversal_signals"]==10 and run["strategies"]==[strategy]
    prev=None;count=0
    for item in s["checkpoints"]:
        body,h=bt05.verify_checkpoint(folder/"portfolio"/item["file"],run["run_id"],prev)
        assert h==item["sha256"];prev=h;count+=len(body["records"][strategy])
    assert count==1338
    assert all(v==s["results"][strategy]["metrics"].get(k) for k,v in d["metrics"].items())
    return d
if old.exists() or old.is_symlink():
    assert old.is_dir() and not old.is_symlink()
    if (old/"output/report.json").is_file():
        write_new(out/"report.json",{**verify(old/"output"),"recovered_existing":True,"original_issue":193})
    else:
        write_new(out/"report.json",{"status":"PRIOR_EXECUTION_EXISTS_NO_RETRY","formal_backtest_ready":False,"original_issue":193})
else:
    sys.argv=[str(src/"ops/research/run-backtest-parameter-v1.py"),"run",strategy,"200000","10","5","40","none","10"]
    runpy.run_path(sys.argv[0],run_name="__main__")
    verify(out)
