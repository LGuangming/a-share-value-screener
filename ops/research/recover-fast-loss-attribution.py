#!/usr/bin/env python3
"""Recover only bounded aggregate metrics from completed attribution job 256."""
import json, os, math, re, hashlib
from pathlib import Path
from datetime import date

p=Path("/var/lib/ashare-generic-research-work/issue-6886548819/output/report.json")
if not p.is_file() or p.is_symlink() or p.stat().st_size>65536:
    raise ValueError("missing or invalid prior report")
raw=p.read_bytes()
r=json.loads(raw)
assert r["status"]=="FAST_LOSS_ATTRIBUTION_RESEARCH_ONLY" and r["formal_backtest_ready"] is False
assert r["audit"]["sessions"]==1338
names={"MA_10_stop5","MA_10_stop5_free","MA_10_none","MA_40_none","MA_40_reverse_rank","NET_20_none","NET_20_free","NET_60_none","NET_120_none","NET_250_none","NET_120_pos10"}
assert set(r["portfolio_results"])==names
metrics=("total_return","annualized_return","max_drawdown","economic_win_rate","economic_profit_factor","closed_trades","fees_paid","stale_mark_count","blocked_sell_attempts")
def numeric(v):
    if v is None:return None
    assert type(v) in (int,float) and math.isfinite(v) and abs(v)<=1e18
    return v
def day(v):
    return int(date.fromisoformat(v).strftime("%Y%m%d"))
portfolios={}
for k,x in r["portfolio_results"].items():
    if x["status"]=="COMPLETED_RESEARCH_ONLY":
        portfolios[k]={"status":x["status"],**{m:numeric(x[m]) for m in metrics}}
    else:
        assert x["status"]=="BLOCKED" and x["reason"] in ("UNSUPPORTED_ACTION","FACTOR_GAP","UNRECONCILED_ACTION","OVERLAPPING_ACTION","DELISTING_CONFLICT","OTHER_VALUE_ERROR")
        portfolios[k]={"status":"BLOCKED","day":day(x["day"]),"reason":x["reason"]}
events={}
for k,x in r["event_returns"].items():
    assert k in {a+"_"+b for a in ("MA","NET") for b in ("top","bottom","random")}
    events[k]={m:numeric(x[m]) for m in ("signals","entered","blocked_entry","unobserved_entry")}
    for h in (5,10,20,60,120,250):
        y=x["h"+str(h)]
        events[k]["h"+str(h)]={m:numeric(y[m]) for m in ("n","exit_blocked","right_censored","mean","raw_mean","win")}
audit={k:numeric(r["audit"][k]) for k in ("rows","factor_missing","eligible_rows","sessions","ma_signal_days","net_signal_days")}
for k in ("financial_signal_manifest_sha256","technical_signal_run_id"):
    assert re.fullmatch(r"[0-9a-f]{64}",r[k])
report={"status":"FAST_LOSS_ATTRIBUTION_RECOVERED","formal_backtest_ready":False,"source_issue":256,"source_report_sha256":hashlib.sha256(raw).hexdigest(),"start":day(r["start"]),"end":day(r["end"]),"audit":audit,"portfolio_results":portfolios,"event_returns":events,"financial_signal_manifest_sha256":r["financial_signal_manifest_sha256"],"technical_signal_run_id":r["technical_signal_run_id"],"limitations":{"adjusted_price_proxy_not_cash_ledger":True,"conditional_on_observed_tradable_endpoints":True,"not_certified":True,"excludes_2026":True}}
# Match bridge's existing scalar-only structured result policy.
def validate(v,depth=0):
    assert depth<=6
    if isinstance(v,dict):
        assert len(v)<=128
        return 1+sum(validate(x,depth+1) for x in v.values())
    if isinstance(v,str):
        assert re.fullmatch(r"[A-Z0-9_]{1,80}|[0-9a-f]{64}",v)
    elif v is not None and type(v) is not bool:numeric(v)
    return 1
assert validate(report)<=1500
encoded=json.dumps(report,allow_nan=False,separators=(",",":"))
assert len(encoded.encode())<=36*1024
with (Path(os.environ["ASHARE_JOB_OUTPUT"])/"report.json").open("x") as f:f.write(encoded)
