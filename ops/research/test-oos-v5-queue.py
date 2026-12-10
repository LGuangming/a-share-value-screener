#!/usr/bin/env python3
"""Exercise real V5 worker receipt, publication, and legacy request identity."""
import hashlib,importlib.util,json,os,tempfile
from pathlib import Path
from unittest.mock import patch
src=Path(os.environ["ASHARE_SOURCE_ROOT"])
out=Path(os.environ["ASHARE_JOB_OUTPUT"])
spec=importlib.util.spec_from_file_location("consumer",src/"ops/vps-control/backtest-parameter-consumer.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
actual=Path("/var/lib/ashare-generic-research-work/issue-6913838292/output")
p={"strategy_id":"netnet_v1","initial_cash":100000,"holding_sessions":120,"max_positions":15,"exposure_cap_percent":100,"stop_loss_percent":None,"min_reversal_signals":None,"start_date":"2026-04-01","end_date":"2026-09-30"}
assert m.validate(p)==p and m.arguments(p)==["run","2026-04-01","2026-09-30"]
assert m.engine_identity(p)==(m.NETNET_OOS_PROFILE,m.NETNET_OOS_REVISION)
historic=dict(p,start_date="2024-01-01",end_date="2024-12-31")
assert m.job_id(historic)=="4743ca562c189be4a9f174c48fa303a6c5846ce960a8df0b52134d3a03a54c7c"
for change in ({"initial_cash":200000},{"holding_sessions":119},{"max_positions":14},{"stop_loss_percent":5},{"exposure_cap_percent":80},{"start_date":"2025-12-01"},{"end_date":"2026-11-30"},{"start_date":"2026-02-30"},{"strategy_id":"quality_momentum_v0"}):
    try:m.validate(dict(p,**change))
    except (ValueError,KeyError):pass
    else:raise AssertionError("accepted invalid request")
rid=m.verify_report(actual,p)
assert rid=="04150c65f62e7615aaef21dafe0e953ca4add6206e2898a17e61bbe8ab875bdb"
job=m.job_id(p)
with tempfile.TemporaryDirectory(dir=out) as tmp:
    root=Path(tmp)
    for k in ("requests","statuses","work","results"):(root/k).mkdir()
    req={"schema":m.SCHEMA,"profile":m.NETNET_OOS_PROFILE,"engine_revision":m.NETNET_OOS_REVISION,"job_id":job,"parameters":p,"args":m.arguments(p),"submitted_at":"2026-12-10T06:00:00Z","formal_backtest_ready":False}
    (root/"requests"/(job+".json")).write_text(json.dumps(req))
    def runner(engine,python,research,work,p):
        for k in ("report.json","engine-report.json","proxy-equity.json","oos-date-result.json"):
            (work/k).write_bytes((actual/k).read_bytes())
    assert m.consume(root,src,src,src,runner=runner)=="COMPLETED"
    doc=json.loads((root/"results"/(job+".json")).read_text())
    assert doc["run_id"]==rid and doc["result"]["sessions"]==125 and doc["result"]["schema"]=="ashare-oos-date-proxy-result-v1"
    assert m.consume(root,src,src,src,runner=runner)=="IDLE"
    assert doc["result"]["metrics"]["total_return"]==0.015340773626551618
    assert doc["result"]["metrics"]["max_drawdown"]==-0.0648145566936893
    with patch.object(m.subprocess,"run") as execute:
        m.execute(src,Path("/usr/bin/python3"),src,root,p,src,src,src,src)
        args=execute.call_args.args[0]
        assert args[-3:]==[str(src/m.NETNET_OOS_ENTRY),"2026-04-01","2026-09-30"]
    bad=root/"work"/job/"oos-date-result.json"
    bad.write_bytes(bad.read_bytes()+b" ")
    try:m.verify_report(bad.parent,p)
    except ValueError:pass
    else:raise AssertionError("tampered result accepted")
(out/"report.json").write_text(json.dumps({"status":"OOS_V5_QUEUE_REPLAY_PASS","formal_backtest_ready":False,"job_id":job,"projection_sha256":rid,"sessions":125,"negative_requests":9,"historical_identity_preserved":True,"duplicate_not_rerun":True,"tampered_projection_rejected":True,"dispatch_verified":True})+"\n")
