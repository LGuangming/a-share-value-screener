#!/usr/bin/env python3
"""Bounded diagnostic from the failed portfolio job; never expose raw log."""
import os,json,re
from pathlib import Path
root=Path("/var/lib/ashare-generic-research-work/issue-6862602172")
out=Path(os.environ["ASHARE_JOB_OUTPUT"])
with (root/"run.log").open("rb") as f:
    f.seek(max(0,(root/"run.log").stat().st_size-65536))
    lines=f.read().decode("utf8","replace").splitlines()
frames=[]
for line in lines:
    m=re.search(r'File "[^"]*/([A-Za-z0-9_-]+\.py)", line (\d+), in ([A-Za-z0-9_<>]+)',line)
    if m:frames.append((m[1],int(m[2]),m[3]))
err=[l for l in lines if re.match(r"^(?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception):",l)]
last=err[-1] if err else ""
patterns={"IMPORT_MISSING":"No module named","IMPORT_SYMBOL":"cannot import name","ENGINE_HASH":"accepted engine hash","SIGNAL_RECEIPT":"signal receipt","SIGNAL_COUNT":"signal count","DAILY_COUNT":"daily count","SCHEDULE":"schedule","INVALID_SIGNAL":"invalid signal","DUPLICATE_SIGNAL":"duplicate signal","REFERENCE":"accepted reference","FILE_MISSING":"No such file or directory","PERMISSION":"Permission denied","LOCK_BUSY":"Resource temporarily unavailable","INDUSTRY":"industry identity","FINANCIAL":"financial source drift","ACTION_SCOPE":"action scope","ACTION_INTERVAL":"action interval","FEES":"fee assumptions"}
reason=next((k for k,p in patterns.items() if p in last),"UNKNOWN")
report={"status":"PORTFOLIO_FAILURE_DIAGNOSIS","formal_backtest_ready":False,"reason":reason,"exception":last.split(":",1)[0].split(".")[-1].upper() if last else "UNKNOWN"}
if frames:
    report["source_file"]=re.sub("[^A-Z0-9_]","_",frames[-1][0].upper())
    report["source_line"]=frames[-1][1]
    report["caller_line"]=frames[-2][1] if len(frames)>1 else 0
if reason=="IMPORT_MISSING":
    m=re.search(r"No module named '([A-Za-z0-9_.]+)'",last)
    if m:report["module"]=m[1].replace(".","_").upper()
(out/"report.json").write_text(json.dumps(report))
