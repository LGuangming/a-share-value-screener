#!/usr/bin/env python3
"""Run the frozen 2026 date engine and emit its verified, separate result schema."""
import json,os,sys,subprocess
from pathlib import Path
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"])
OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"ops/research"))
from oos_netnet_date_projection import project,sha
from datetime import date

def main():
    args=sys.argv[1:]
    if len(args)!=2 or not all(len(x)==10 and date.fromisoformat(x).isoformat()==x for x in args):
        raise ValueError("exact ISO start/end required")
    if not "2026-01-05"<=args[0]<args[1]<="2026-11-27":
        raise ValueError("date outside frozen evidence")
    # Use the exact reviewed research entry; no arbitrary parameters or paths.
    subprocess.run([sys.executable,"-I","-B",str(SRC/"ops/research/run-oos-netnet-date-range.py"),*args],check=True,cwd=OUT,timeout=1500)
    calendar=Path("/var/lib/ashare-generic-research-work/issue-6865644336/source/backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json")
    raw_report=(OUT/"report.json").read_bytes()
    raw_equity=(OUT/"proxy-equity.json").read_bytes()
    p=project(raw_report,raw_equity,calendar.read_bytes())
    if [p["requested_start"],p["requested_end"]]!=args:raise ValueError("request mismatch")
    dest=OUT/"oos-date-result.json"
    with dest.open("x") as f:json.dump(p,f,allow_nan=False,separators=(",",":"));f.write("\n")
    # Retain engine report unchanged and emit a separate receipt for consumer.
    receipt={"status":"OOS_DATE_RUN_AND_PROJECT_PASS","formal_backtest_ready":False,"sessions":p["sessions"],"requested_start":int(args[0].replace("-","")),"requested_end":int(args[1].replace("-","")),"total_return":p["metrics"]["total_return"],"max_drawdown":p["metrics"]["max_drawdown"],"projection_sha256":sha(dest.read_bytes()),"source_report_sha256":sha(raw_report),"source_equity_sha256":sha(raw_equity)}
    with (OUT/"projection-receipt.json").open("x") as f:json.dump(receipt,f,allow_nan=False,separators=(",",":"));f.write("\n")
    # Generic research bridge expects report.json; preserve original bytes.
    (OUT/"report.json").rename(OUT/"engine-report.json")
    with (OUT/"report.json").open("x") as f:json.dump(receipt,f,allow_nan=False,separators=(",",":"));f.write("\n")
if __name__=="__main__":main()
