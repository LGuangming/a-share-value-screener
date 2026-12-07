#!/usr/bin/env python3
"""Run P1 consumer against an isolated synthetic spool with the accepted engine."""
import importlib.util
import json
import os
from pathlib import Path
import sys
src=Path(os.environ["ASHARE_SOURCE_ROOT"])
out=Path(os.environ["ASHARE_JOB_OUTPUT"])
spec=importlib.util.spec_from_file_location("consumer",src/"ops/vps-control/backtest-parameter-consumer.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
root=out/"queue";root.mkdir(mode=0o700)
for name in ("requests","statuses","work","results"):(root/name).mkdir(mode=0o700)
p=dict(strategy_id=m.REVERSAL,initial_cash=100000,holding_sessions=10,max_positions=5,exposure_cap_percent=40,stop_loss_percent=None,min_reversal_signals=10)
i=m.job_id(p)
record=dict(schema=m.SCHEMA,profile=m.PROFILE,engine_revision=m.REVISION,job_id=i,parameters=p,args=m.arguments(p),submitted_at="2026-12-07T00:00:00Z",formal_backtest_ready=False)
(root/"requests"/(i+".json")).write_text(json.dumps(record))
research=Path(os.environ["ASHARE_RESEARCH_INPUT"])
result=m.consume(root,src,Path(sys.executable),research)
status=m.read_json(root/"statuses"/(i+".json"))
if result!="COMPLETED":
    (out/"report.json").write_text(json.dumps({"status":"QUEUE_SMOKE_BLOCKED","formal_backtest_ready":False,"job_id":i,"state":status["state"],"error_code":status.get("error_code")}))
    raise SystemExit(1)
receipt=m.read_json(root/"work"/i/"report.json")
assert status["run_id"]==receipt["run_id"]=="a2445b83ea651d15f655e9ca9d7f655bc9281d7bf35849107e2a5941768b474a"
projection=json.loads((root/"results"/(i+".json")).read_text())
assert projection["job_id"]==i and projection["run_id"]==status["run_id"] and projection["formal_backtest_ready"] is False
r=projection["result"]
assert len(r["equity"])==1338 and len(r["monthly"])==66 and len(r["trades"])==193
assert r["metrics"]["total_return"]==receipt["metrics"]["total_return"]
assert m.consume(root,src,Path(sys.executable),research)=="IDLE"
p2=dict(p,initial_cash=110000);i2=m.job_id(p2)
(root/"requests"/(i2+".json")).write_text(json.dumps(dict(record,job_id=i2,parameters=p2,args=["run","invalid"])))
assert m.consume(root,src,Path(sys.executable),research)=="INVALID_REQUEST"
assert m.read_json(root/"statuses"/(i2+".json"))["error_code"]=="INVALID_REQUEST"
(out/"report.json").write_text(json.dumps({"status":"QUEUE_CONSUMER_SMOKE_PASS_NOT_CERTIFIED","formal_backtest_ready":False,"job_id":i,"run_id":status["run_id"],"sessions":receipt["sessions"],"projection_verified":True,"equity_points":len(r["equity"]),"months":len(r["monthly"]),"trades":len(r["trades"]),"duplicate_skipped":True,"tampered_request_rejected":True,"metrics":receipt["metrics"]},allow_nan=False))
