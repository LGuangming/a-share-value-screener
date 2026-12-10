#!/usr/bin/env python3
"""Project frozen 2026 research-only proxy into a distinct validated web result.
Never synthesize settlement cash, trade records or per-day benchmark values.
"""
import hashlib,json,math
from datetime import date
from pathlib import Path

SCHEMA="ashare-oos-date-proxy-result-v1"
INITIAL=100000
FROZEN="764248d37e0fbfad9da71b09430344ac78df3f7c2d70efdd099d727233dd2549"
FINANCIAL="b8b2a21c734729524f57938d5cc7327f5b4b1127a42a09d60718799aa02c4f18"
CALENDAR_SHA="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a"
LIMITS=("adjusted_price_proxy_not_cash_ledger","provisional_name_candidates_not_certified","industry_snapshot_not_historical","financial_revision_release_not_certified","historical_min_listing_age_execution_gate","fresh_cash_at_selected_start","pre_start_holdings_not_carried","fixed_20_session_rebalance_from_oos_start","no_future_parameter_selection","no_missing_dividend_zero_assumption")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def number(x):
    return type(x) in (float,int) and math.isfinite(x)
def day(x):
    need(type(x) is int and 20260105<=x<=20261128,"date integer")
    return date.fromisoformat(str(x)[:4]+"-"+str(x)[4:6]+"-"+str(x)[6:])
def near(a,b):
    return number(a) and number(b) and math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-9)
def project(report_bytes,equity_bytes,calendar_bytes):
    r=json.loads(report_bytes);eq=json.loads(equity_bytes);cal=json.loads(calendar_bytes)
    need(sha(calendar_bytes)==CALENDAR_SHA,"calendar identity")
    need(r["status"]=="OOS_NETNET_DATE_RANGE_RESEARCH_ONLY" and r["formal_backtest_ready"] is False and r["returns_computed"] is True,"research status")
    need(r["frozen_protocol_sha256"]==FROZEN and r["financial_manifest_sha256"]==FINANCIAL,"frozen sources")
    need(r["source_cutoff"]==20261128 and r["full_holdout"] is False,"coverage boundary")
    need(sha(equity_bytes)==r["equity_detail_sha256"] and eq["formal_backtest_ready"] is False,"equity identity")
    need(set(r["limitations"])==set(LIMITS) and all(r["limitations"][k] is True for k in LIMITS),"limitations")
    start,end=day(r["requested_start"]),day(r["requested_end"])
    need(start<end<=day(20261128),"requested range")
    days=[d for d in cal["sessions"] if start<=date.fromisoformat(d)<=end]
    curve=eq["netnet"];need(20<=len(days)==len(curve)==r["sessions"]<=218,"session count")
    need([v[0] for v in curve]==days and days[0]==day(r["start"]).isoformat() and days[-1]==day(r["end"]).isoformat(),"session coverage")
    peak=prev=INITIAL;dd=0.;monthly={};points=[]
    for d,value in curve:
        need(number(value) and value>0,"equity value")
        peak=max(peak,value);drawdown=value/peak-1;dd=min(dd,drawdown)
        points.append({"day":d,"equity":value,"drawdown":drawdown})
        month=d[:7]
        if month not in monthly:monthly[month]=[prev,value]
        else:monthly[month][1]=value
        prev=value
    need(near(curve[0][1],INITIAL),"fresh cash")
    m=r["netnet"]
    need(near(m["total_return"],prev/INITIAL-1) and near(m["annualized_return"],(prev/INITIAL)**(252/len(days))-1) and near(m["max_drawdown"],dd),"reconcile metrics")
    for k in ("buys","closed_trades","open_positions","blocked_sell_attempts","stale_mark_count"):
        need(type(m[k]) is int and m[k]>=0,"count "+k)
    need(m["buys"]==m["closed_trades"]+m["open_positions"] and m["open_positions"]<=15,"position counts")
    need(number(m["fees_paid"]) and m["fees_paid"]>=0,"fees")
    need((m["win_rate"] is None and m["closed_trades"]==0) or (m["closed_trades"]>0 and number(m["win_rate"]) and 0<=m["win_rate"]<=1),"win rate")
    need(m["profit_factor"] is None or (number(m["profit_factor"]) and m["profit_factor"]>=0),"profit factor")
    bench=r["market_equal_weight_proxy_return"];need(number(bench) and bench>-1,"benchmark")
    return {"schema":SCHEMA,"strategy_id":"netnet_v1","formal_backtest_ready":False,"requested_start":start.isoformat(),"requested_end":end.isoformat(),"actual_first_day":days[0],"actual_last_day":days[-1],"sessions":len(days),"initial_cash":INITIAL,"holding_sessions":120,"max_positions":15,"stop_loss_rate":None,"source_cutoff":"2026-11-28","metrics":m,"benchmark_total_return":bench,"equity":points,"monthly":[{"month":k,"return":v[1]/v[0]-1} for k,v in monthly.items()],"limitations":list(LIMITS),"source_report_sha256":sha(report_bytes),"source_equity_sha256":sha(equity_bytes),"calendar_sha256":CALENDAR_SHA,"frozen_protocol_sha256":FROZEN,"financial_manifest_sha256":FINANCIAL}
