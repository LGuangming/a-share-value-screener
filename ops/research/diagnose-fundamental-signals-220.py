#!/usr/bin/env python3
"""Report only bounded diagnostic counters from the failed historical signal build."""
from pathlib import Path
from collections import Counter
import os,json,re
out=Path(os.environ["ASHARE_JOB_OUTPUT"])
root=Path("/var/lib/ashare-generic-research-work/issue-6861565067")
log=root/"run.log"
with log.open("rb") as f:
    f.seek(max(0,log.stat().st_size-65536));lines=f.read().decode("utf8","replace").splitlines()
patterns={"FINANCIAL_EVENT_GRAIN":"financial event grain/date","FINANCIAL_DRIFT":"financial source changed","MARKET_DRIFT":"historical market/security changed","NO_INDUSTRY":"no usable industry metadata","DUPLICATE_UNIVERSE":"duplicate security snapshot","EMPTY_UNIVERSE":"empty financial universe","DUPLICATE_DAY":"duplicate daily observation","FUTURE_DISCLOSURE":"future financial disclosure","NO_ELIGIBLE_DAY":"no eligible security observations on rebalance day","REBALANCE_COVERAGE":"rebalance day coverage","MARKET_CHANGED_AFTER":"market/security changed after signals","NO_STRATEGY_SIGNALS":"no signals for a strategy"}
reason="UNKNOWN"
for key,p in patterns.items():
    if any(p in l for l in lines):reason=key;break
frames=[]
for line in lines:
    m=re.search(r'File "[^"]*/([A-Za-z0-9_-]+\.py)", line (\d+), in ([A-Za-z0-9_<>]+)',line)
    if m:frames.append((m[1],int(m[2]),m[3]))
report={"status":"FUNDAMENTAL_SIGNAL_DIAGNOSIS","formal_backtest_ready":False,"reason":reason,"source_line":frames[-2][1] if len(frames)>1 else 0}
p=root/"output/fundamental-signals.jsonl";counts=Counter();dates=set()
if p.is_file() and not p.is_symlink() and p.stat().st_size<64*1024**2:
    for line in p.open():
        x=json.loads(line);counts[x["strategy_id"]]+=1;dates.add(x["day"])
report.update(net_signals=counts["netnet_v1"],quality_signals=counts["quality_momentum_v0"],signal_dates=len(dates),signal_file_exists=p.is_file(),manifest_exists=(root/"output/fundamental-signals-manifest.json").is_file())
if dates:report["last_signal_day"]=int(max(dates).replace("-",""))
(out/"report.json").write_text(json.dumps(report))
