#!/usr/bin/env python3
"""Reconcile completed quality run and identify exact Net-Net action blocker."""
import json,os,re,sys,importlib.util
from pathlib import Path
src=Path(os.environ["ASHARE_SOURCE_ROOT"]);out=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(src/"backend"))
from value_screener.technical_research import sha256,write_new
root=Path("/var/lib/ashare-generic-research-work/issue-6863070857")
rid="e0c286b8c7c336e6d219df7af40afb9f3415712075dfe73c4db52f08b11ca4f0"
q=root/"output/quality_momentum_v0"
spec=importlib.util.spec_from_file_location("exporter",src/"ops/research/validate-fundamental-publication.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
result=m.select_run("quality_momentum_v0",rid,q)
assert sha256(q/"projection.json")=="297671041cb637d619e0916b8ee8c3384b86c3a463ca2a01b8f14cc4b4f83dfb"
assert result["metrics"]==json.loads((q/"projection.json").read_text())["metrics"]
lines=(root/"run.log").read_text().splitlines()
line=next(x for x in lines if x.startswith("FUNDAMENTAL_PORTFOLIO_BLOCKED netnet_v1 "))
reasons={"UNSUPPORTED_ACTION":"Unsupported corporate action","RIGHTS_STRESS":"Unreconciled documented rights","OVERLAPPING_ACTION":"Overlapping corporate action","FRACTIONAL_OR_UNRECONCILED":"Unreconciled corporate action","FACTOR_GAP":"Corporate action or factor gap","DELISTING_CONFLICT":"Delisting evidence conflicts"}
reason=next((k for k,s in reasons.items() if s in line),"UNKNOWN")
codes=re.findall(r"\b(\d{6})\.(SH|SZ)\b",line)
write_new(out/"report.json",{"status":"FUNDAMENTAL_RESULT_RECONCILIATION","formal_backtest_ready":False,"quality":{"run_id":rid,"sessions":result["sessions"],"trades":len(result["trades"]),"monthly_records":len(result["monthly"]),"metrics":result["metrics"],"publication_validated":True},"netnet":{"status":"EXECUTION_BLOCKED","reason":reason,"day":20240725,"codes":{f"code_{i}":{"number":int(c),"exchange":e} for i,(c,e) in enumerate(codes)}}})
