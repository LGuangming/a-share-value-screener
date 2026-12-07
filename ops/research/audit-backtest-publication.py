#!/usr/bin/env python3
"""Read-only validation of the two explicitly selected historical research runs."""
import importlib.util
import json
import os
from pathlib import Path

SOURCE = Path(os.environ["ASHARE_SOURCE_ROOT"])
OUT = Path(os.environ["ASHARE_JOB_OUTPUT"])
BASE = Path(os.environ["ASHARE_RESEARCH_INPUT"]) / "bt05-h1-v3"
spec = importlib.util.spec_from_file_location("publication", SOURCE / "ops/vps-control/export-backtest-research.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
TREND = "ma_trend_research_v0"
REVERSAL = "oversold_reversion_v0"
results = mod.select_runs([
    TREND + "=d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d=" + str(BASE / "i4-v1-delisting-stress"),
    REVERSAL + "=a2445b83ea651d15f655e9ca9d7f655bc9281d7bf35849107e2a5941768b474a=/var/lib/ashare-generic-research-work/issue-6812246758/output/density10_cap40",
])
expected = {TREND: {"total_return":-.99210378584,"max_drawdown":-.9927567747790215},
            REVERSAL: {"total_return":.34328278738999995,"annualized_return":.05715619943328454,"max_drawdown":-.17264198824827315,"economic_profit_factor":1.5564889570673146}}
for key, result in results.items():
    mod.require(result["sessions"] == 1338, "Unexpected session count")
    for metric, value in expected[key].items():
        mod.require(mod.close(result["metrics"][metric], value), "Receipt metrics mismatch")
mod.require(results[REVERSAL]["policy"]["min_reversal_signals"] == 10 and results[REVERSAL]["policy"]["exposure_cap"] == .4, "Unexpected research policy")
payload = json.dumps({"schema":mod.SCHEMA,"formal_backtest_ready":False,"results":results},ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
mod.require(len(payload) <= mod.MAX_BYTES, "Publication exceeds limit")
report = {"status":"VALIDATED_RESEARCH_ONLY","formal_backtest_ready":False,"publication_bytes":len(payload),
          "results":{key:{"run_id":x["run_id"],"source_summary_sha256":x["source_summary_sha256"],"sessions":x["sessions"],"equity_points":len(x["equity"]),"months":len(x["monthly"]),"trades":len(x["trades"]),"holdings":len(x["holdings"]),"metrics":x["metrics"]} for key,x in results.items()}}
(OUT / "report.json").write_text(json.dumps(report,allow_nan=False),encoding="utf8")
