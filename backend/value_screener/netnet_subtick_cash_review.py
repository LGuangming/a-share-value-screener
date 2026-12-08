"""Explicit source-backed correction of one small cash dividend. Research only.

The published 2024-046 distribution announcement is independent evidence.
Never relax the generic factor gate or modify the original provider ledger.
"""
from datetime import date
from .bt05_actions import Action,Actions
from .technical_research import sha256

CODE="600708.SH"
RECORD=date(2024,7,24)
EX=date(2024,7,25)
FACTOR=12.7267
GROSS=.005
CANDIDATE_SHA="805095cb6ba39b8167c9f914e6cc2f0f4d11f6f743a8cd5dc3e28430f24da8ee"
CANDIDATE_ID="64150d9c315ec9a995c09e1851971f42a3993d8aed6141c953f688aa86b3f348"
ANNOUNCEMENT="https://bre600708.com/uploads/2024071983444.pdf"
POLICY="issuer_documented_sub_tick_cash_dividend_exact_event_only_not_certified"

def need(ok,msg):
    if not ok:raise ValueError(msg)

def overlay(actions,provider,provider_hash,evidence,sessions):
    need(provider_hash==CANDIDATE_SHA==evidence["candidate_sha256"],"cash correction candidate digest")
    matches=[r for r in provider["events"] if r["code"]==CODE and r["ex"]==EX.isoformat()]
    need(len(matches)==1 and matches[0]["id"]==CANDIDATE_ID==evidence["candidate_id"] and matches[0]["kind"]=="blocked" and matches[0]["reason"]=="factor_ratio_not_reconciled","cash correction candidate identity")
    need(evidence["status"]=="NETNET_ACTION_EVIDENCE" and evidence["formal_backtest_ready"] is False and evidence["reason"]=="FACTOR_RATIO_NOT_RECONCILED" and evidence["code"]==600708 and evidence["day"]==20240725,"cash correction evidence status")
    need(EX in sessions and sessions[sessions.index(EX)-1]==RECORD,"cash correction calendar")
    for key,close in (("day_20240724",1.74),("day_20240725",1.76)):
        bar=evidence["bars"][key]
        need(bar["close"]==close and bar["factor"]==FACTOR and bar["factor_valid"] is True and bar["ohlcv_valid"] is True,"cash correction adjacent market evidence")
    need(CODE in actions.blocked.get(EX,set()) and CODE not in actions.by_ex.get(EX,{}),"cash correction blocked event")
    tax=provider["withholding_assumption"]
    need(type(tax) in (float,int) and 0<=tax<=1,"cash correction withholding")
    event=Action(CODE,RECORD,EX,EX,GROSS*(1-tax),1.,FACTOR,FACTOR,ANNOUNCEMENT+"#page=1")
    events=[a for day in actions.by_ex.values() for a in day.values()]+[event]
    blocked=[(d,c) for d,codes in actions.blocked.items() for c in codes if (d,c)!=(EX,CODE)]
    result=Actions(events,blocked)
    need(sum(map(len,result.by_ex.values()))==sum(map(len,actions.by_ex.values()))+1 and sum(map(len,result.blocked.values()))==sum(map(len,actions.blocked.values()))-1,"cash correction cardinality")
    return result
