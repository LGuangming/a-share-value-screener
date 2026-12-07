#!/usr/bin/env python3
"""Verify checkpoint chains and audit concentration in the frozen risk-qualified portfolio."""
from pathlib import Path
import json,os,sys
from math import isclose
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_research as bt05
from value_screener.bt05_concentration import concentration
from value_screener.technical_research import sha256,write_new
STRATEGY="oversold_reversion_v0"
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def main():
    folder=Path("/var/lib/ashare-generic-research-work/issue-6812246758/output/density10_cap40")
    run=read(folder/"run.json");summary=read(folder/"summary.json")
    rid="a2445b83ea651d15f655e9ca9d7f655bc9281d7bf35849107e2a5941768b474a"
    need(run["run_id"]==summary["run_id"]==rid==bt05.identity({k:v for k,v in run.items() if k!="run_id"}),"run identity")
    need(run["min_reversal_signals"]==10 and run["exposure_cap"]==.4 and run["config"]["holding_sessions"]==10 and run["config"]["max_positions"]==5 and run["config"]["stop_loss_rate"] is None,"frozen policy")
    need(summary["sessions"]==1338 and summary["rows_seen_including_warmup"]==4529503 and summary["formal_backtest_ready"] is False,"coverage")
    curve=[];pnl=[];previous=None;state=None
    for item in summary["checkpoints"]:
        body,h=bt05.verify_checkpoint(folder/item["file"],rid,previous)
        need(h==item["sha256"],"checkpoint identity");previous=h
        for record in body["records"][STRATEGY]:
            e=record["equity"];curve.append((e["day"],e["equity"]))
            pnl.extend(t["net_pnl"] for t in record["trades"])
            pnl.extend(a["net_pnl"] for a in record["corporate_actions"] if a["type"]=="DELISTING_ZERO_RECOVERY_STRESS")
        state=body["portfolios"][STRATEGY]
    m=summary["results"][STRATEGY]["metrics"];initial=run["config"]["initial_cash"]
    need(len(curve)==m["completed_sessions"]==1338 and len(pnl)==m["economic_exits"]==193,"economic exits")
    result=concentration(initial,curve,pnl)
    need(isclose(result["total_return"],m["total_return"],abs_tol=1e-10) and isclose(result["max_drawdown"],m["max_drawdown"],abs_tol=1e-10),"NAV metrics")
    need(isclose(result["gross_realized_profit"],state["profit"]+state["delisting_profit"],abs_tol=1e-6) and isclose(result["gross_realized_loss"],state["loss"]+state["delisting_loss"],abs_tol=1e-6),"realized P&L")
    need(isclose(result["realized_net_pnl"],state["profit"]-state["loss"]+state["delisting_pnl"],abs_tol=1e-6),"net realized P&L")
    open_pnl=sum(p["size"]*(state["marks"][k]-p["entry_price"])-p["buy_commission"]+state["dividend_credit"].get(k,0.) for k,p in state["holdings"].items())
    need(isclose(open_pnl,result["nav_gain_less_realized_pnl"],rel_tol=0,abs_tol=.02),"open position P&L reconciliation")
    detail=OUT/"concentration-detail.json";write_new(detail,{"curve":curve,"realized_economic_pnls":pnl,"statistics":result})
    report={"status":"RETURN_CONCENTRATION_NOT_CERTIFIED","formal_backtest_ready":False,"reference_run_id":rid,
        "sessions":len(curve),"closed_trade_pnl_reconciled":True,"open_position_pnl_reconciled":True,
        "open_position_pnl":open_pnl,"counterfactual_backtest":False,"ex_post_selection":True,
        "detail_sha256":sha256(detail),**result}
    # Monthly values stay in the full hashed artifact; aggregate receipt is bounded.
    report.pop("monthly_returns")
    write_new(OUT/"report.json",report)
if __name__=="__main__":main()
