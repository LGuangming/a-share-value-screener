#!/usr/bin/env python3
"""Bounded read-only diagnosis of the failed fundamental build. Never publish raw logs."""
from pathlib import Path
import json,os,re,sys
out=Path(os.environ["ASHARE_JOB_OUTPUT"])
root=Path("/var/lib/ashare-generic-research-work/issue-6861170549")
log=root/"run.log"
if log.is_file() and not log.is_symlink():
    with log.open("rb") as f:
        f.seek(max(0,log.stat().st_size-65536))
        lines=f.read().decode("utf-8","replace").splitlines()
else:lines=[]
frames=[]
for line in lines:
    match=re.search(r'File "[^"]*/([A-Za-z0-9_-]+\.py)", line (\d+), in ([A-Za-z0-9_<>]+)',line)
    if match:
        frames.append((match[1],int(match[2]),match[3]))
errors=[line for line in lines if re.match(r"^(?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception):",line)]
last=errors[-1] if errors else ""
k=last.split(":",1)[0].split(".")[-1].upper() if last else "UNKNOWN"
reason="UNKNOWN"
patterns={"FINANCIAL_SOURCE_MISSING":"Missing or symlink financial source","FINANCIAL_BATCH_INVALID":"Unverified financial batch","FINANCIAL_BATCH_SCHEMA":"Invalid financial row","FINANCIAL_BATCH_RECONCILIATION":"Financial batch reconciliation failed","SOURCE_DRIFT":"historical market/security changed","NO_DISCLOSURES":"No disclosure manifests","INVALID_DISCLOSURES":"Unverified disclosure archive","MISSING_PATH":"No such file or directory","PERMISSION_DENIED":"Permission denied","SQL_BINDER":"Binder Error","SQL_OOM":"Out of Memory","SQL_CONVERSION":"Conversion Error","INVALID_METADATA":"duplicate security snapshot","FINANCIAL_GRAIN":"financial event grain/date"}
for key,pattern in patterns.items():
    if pattern in last:reason=key;break
stage={"exception":k,"reason":reason,"log_readable":bool(lines),"frames":len(frames)}
if frames:
    file,line,func=frames[-1]
    stage["source_file"]=file.replace(".","_").replace("-","_").upper()
    stage["source_line"]=line
    stage["function"]=re.sub("[^A-Z0-9_]","_",func.upper())
cfg=json.loads(Path("/etc/ashare-control/maintenance.json").read_text())
raw=Path(cfg["archive"])/"a-share-backtest/01_raw_data"
inventory={}
for kind in ("balancesheet","income","cashflow","disclosures","stock_basic"):
    p=raw/("financial/"+kind if kind in ("balancesheet","income","cashflow") else kind)
    try:
        items=list(p.iterdir())
        inventory[kind]={"files":sum(x.is_file() for x in items),"manifests":sum(x.name.endswith(".manifest.json") for x in items),"readable":os.access(p,os.R_OK|os.X_OK)}
    except OSError as e:inventory[kind]={"status":type(e).__name__.upper()}
report={"status":"FUNDAMENTAL_BUILD_DIAGNOSIS","formal_backtest_ready":False,"failure":stage,"inventory":inventory}
(out/"report.json").write_text(json.dumps(report),encoding="utf-8")
