#!/usr/bin/env python3
"""Read-only integration test of the V4 result projection against accepted VPS output."""
import importlib.util,json,os,sys,subprocess,hashlib
from pathlib import Path
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
spec=importlib.util.spec_from_file_location("consumer",SRC/"ops/vps-control/backtest-parameter-consumer.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
subprocess.run([sys.executable,"-I","-B","-m","unittest","discover","-s",str(SRC/"backend/tests"),"-p","test_backtest_parameter_consumer.py"],check=True)
p=m.validate(dict(strategy_id="netnet_v1",initial_cash=100000,holding_sessions=120,max_positions=15,exposure_cap_percent=100,stop_loss_percent=None,min_reversal_signals=None,start_date="2024-01-01",end_date="2024-12-31"))
source=Path("/var/lib/ashare-generic-research-work/issue-6889998666/output")
rid=m.verify_report(source,p)
assert rid=="3ace0e4386f850d7308c906d7176746e7fe19e5034a8a613d0a96058ddaaf965"
target=OUT/"projected.json"
m.project(source,p,m.job_id(p),rid,target)
d=json.loads(target.read_text());r=d["result"]
assert d["formal_backtest_ready"] is False and r["sessions"]==242 and r["start"]=="2024-01-01" and r["actual_first_day"]=="2024-01-02" and r["end"]=="2024-12-31"
assert abs(r["metrics"]["total_return"]-.3072535540800001)<1e-9
assert abs(r["metrics"]["max_drawdown"]+.23972258961270754)<1e-9
(OUT/"report.json").write_text(json.dumps({"status":"HISTORICAL_DATE_QUEUE_PROJECTION_PASS","formal_backtest_ready":False,"sessions":r["sessions"],"run_id":rid,"job_id":m.job_id(p),"projection_sha256":hashlib.sha256(target.read_bytes()).hexdigest(),"total_return":r["metrics"]["total_return"],"max_drawdown":r["metrics"]["max_drawdown"]}))
