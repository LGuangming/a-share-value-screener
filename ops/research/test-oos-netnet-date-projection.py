#!/usr/bin/env python3
"""Replay actual VPS receipts, reject manipulated metrics and preserve dates."""
import json,os,sys
from pathlib import Path
# Generic worker invokes Python in isolated mode; explicitly load reviewed source.
sys.path.insert(0,str(Path(os.environ["ASHARE_SOURCE_ROOT"])/"ops/research"))
from oos_netnet_date_projection import project,sha

BASE=Path("/var/lib/ashare-generic-research-work")
CAL=(BASE/"issue-6865644336/source/backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json").read_bytes()
OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
cases=[
    (6889986002,"4690aa35a31d195ac568a70a4d7332729c86dbd04997c56cac8b75ab5d2ca183",102,-.032582545,-.11471746850435616),
    (6890054779,"f46aa5d6bdca0905e16b2ff0ab7cc1da85b28ef46fa2253b77eb7671d6dcd02e",218,-.08481527375657705,-.1132162889133369),
]
results={}
def rejects(r,e):
    try:project(r,e,CAL)
    except (ValueError,KeyError,TypeError):return
    raise AssertionError("invalid projection accepted")
for issue,digest,sessions,ret,dd in cases:
    root=BASE/f"issue-{issue}/output"
    r=(root/"report.json").read_bytes();e=(root/"proxy-equity.json").read_bytes()
    assert sha(e)==digest
    p=project(r,e,CAL);m=p["metrics"]
    assert p["sessions"]==sessions and abs(m["total_return"]-ret)<1e-9 and abs(m["max_drawdown"]-dd)<1e-9
    assert all("cash" not in v and "positions" not in v for v in p["equity"])
    assert "trades" not in p and "holdings" not in p
    d=json.loads(r);d["netnet"]["total_return"]+=.01;rejects(json.dumps(d).encode(),e)
    d=json.loads(r);d["formal_backtest_ready"]=True;rejects(json.dumps(d).encode(),e)
    d=json.loads(r);d["limitations"]["provisional_name_candidates_not_certified"]=False;rejects(json.dumps(d).encode(),e)
    d=json.loads(r);d["requested_start"]=20260106;rejects(json.dumps(d).encode(),e)
    rejects(r,e+b" ")
    target=OUT/f"projection-{sessions}.json"
    target.write_text(json.dumps(p,allow_nan=False,separators=(",",":"))+"\n")
    results[f"case_{sessions}"]={"sessions":sessions,"total_return":m["total_return"],"max_drawdown":m["max_drawdown"],"projection_sha256":sha(target.read_bytes()),"negative_tests_passed":5}
(OUT/"report.json").write_text(json.dumps({"status":"OOS_DATE_PROXY_PROJECTION_PASS","formal_backtest_ready":False,"cases":results},allow_nan=False)+"\n")
