#!/usr/bin/env python3
"""BT05-I1: read-only independent ledger and checkpoint audit, no raw trades exported."""
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

ROOT=Path("/var/lib/ashare-research-work/bt05-h1-v3/settlement-v5/portfolio")
def read(p):
    return json.loads(p.read_text())
def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def close(a,b):
    return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-5)
def require(ok,msg):
    if not ok: raise ValueError(msg)

def audit(root=ROOT):
    run=read(root/"run.json")
    summary=read(root/"summary.json")
    rid=run["run_id"]
    require(digest({k:v for k,v in run.items() if k!="run_id"})==rid,"run identity")
    require(summary["run_id"]==rid,"summary identity")
    initial=run["config"]["initial_cash"]
    states={k:dict(cash=initial,shares={},cost={},receivables=0.,fees=0.,turnover=0.,pnl=0.,wins=0,closed=0,
                   profit=0.,loss=0.,peak=initial,worst=0.,last=initial,days=0,years={},holds=Counter(),max_holding=0,
                   dividends=0.,paid=0.,top_losses=[],realized_by_year=defaultdict(float)) for k in run["strategies"]}
    prior=None
    seen=set()
    for ref in summary["checkpoints"]:
        name=ref["file"]
        require(Path(name).name==name and name.startswith("month-"),"checkpoint filename")
        doc=read(root/name); body=doc["body"]
        require(doc["sha256"]==ref["sha256"]==digest(body) and body["previous_hash"]==prior and body["run_id"]==rid,"checkpoint chain")
        prior=doc["sha256"]
        sessions=body["sessions"]
        require(not seen.intersection(sessions) and sessions==sorted(set(sessions)),"session overlap")
        seen.update(sessions)
        for k,s in states.items():
            records=body["records"][k]
            require(len(records)==len(sessions),"record count")
            for day,r in zip(sessions,records):
                e=r["equity"];require(e["day"]==day,"equity date")
                year=day[:4]
                y=s["years"].setdefault(year,{"start_equity":s["last"],"end_equity":s["last"],"peak":s["last"],"max_drawdown":0.,"fees":0.,"trades":0,"realized_pnl":0.})
                # Ex-date entitlements precede fills. Payments follow fills.
                for a in r["corporate_actions"]:
                    if a["type"]=="ENTITLEMENT":
                        c=a["code"]; require(s["shares"].get(c)==a["old_shares"],"entitlement shares")
                        s["shares"][c]=a["new_shares"]
                        s["receivables"]+=a["net_cash_receivable"];s["dividends"]+=a["net_cash_receivable"]
                sells=[]
                for f in r["fills"]:
                    c=f["ts_code"];n=f["shares"];gross=n*f["price"];fee=f["fees"]
                    require(n>0 and fee>=0 and f["price"]>0 and f["day"]==day,"invalid fill")
                    s["fees"]+=fee;s["turnover"]+=gross;y["fees"]+=fee
                    if f["side"]=="BUY":
                        require(c not in s["shares"] and f["signal_day"]<day,"buy timing or duplicate")
                        require(n%run["config"]["lot_size"]==0,"buy lot")
                        s["cash"]-=gross+fee;s["shares"][c]=n;s["cost"][c]=gross+fee
                        require(s["cash"]>=-1e-5,"negative buy cash")
                    elif f["side"]=="SELL":
                        require(s["shares"].pop(c,None)==n,"sell shares")
                        s["cash"]+=gross-fee;sells.append((c,gross-fee,s["cost"].pop(c)))
                    else:raise ValueError("unknown side")
                require(len(sells)==len(r["trades"]),"trade count")
                for (c,proceeds,cost),t in zip(sells,r["trades"]):
                    require(c==t["ts_code"] and t["exit_day"]==day and t["entry_day"]<day,"trade identity")
                    pnl=proceeds-cost+t.get("net_dividend_entitlement",0.)
                    require(close(pnl,t["net_pnl"]),"trade pnl mismatch")
                    s["pnl"]+=pnl;s["closed"]+=1;s["wins"]+=pnl>0
                    s["profit"]+=max(0.,pnl);s["loss"]+=max(0.,-pnl)
                    y["trades"]+=1;y["realized_pnl"]+=pnl
                    held=t["held_sessions"];s["max_holding"]=max(s["max_holding"],held)
                    s["holds"]["over_limit" if held>run["config"]["holding_sessions"] else "within_limit"]+=1
                    if pnl<0:s["top_losses"].append((pnl,c,t["entry_day"],day))
                for a in r["corporate_actions"]:
                    if a["type"]=="PAYMENT":
                        s["cash"]+=a["amount"];s["receivables"]-=a["amount"];s["paid"]+=a["amount"]
                require(close(s["cash"],e["cash"]),"daily cash mismatch")
                require(close(s["receivables"],r["dividend_receivable"]),"daily receivable mismatch")
                require(len(s["shares"])==e["positions"] if "positions" in e else len(s["shares"])==e["open_positions"],"daily position count")
                equity=e["equity"];s["peak"]=max(s["peak"],equity);s["worst"]=min(s["worst"],equity/s["peak"]-1)
                y["peak"]=max(y["peak"],equity);y["max_drawdown"]=min(y["max_drawdown"],equity/y["peak"]-1)
                y["end_equity"]=equity;s["last"]=equity;s["days"]+=1
            cp=body["portfolios"][k]
            require(close(s["cash"],cp["cash"]) and close(s["fees"],cp["total_fees"]) and close(s["turnover"],cp["turnover"]),"checkpoint cash or costs")
            require(s["shares"]=={c:p["size"] for c,p in cp["holdings"].items()},"checkpoint holdings")
            marked=s["cash"]+s["receivables"]+sum(n*cp["marks"][c] for c,n in s["shares"].items())
            require(close(marked,s["last"]) and close(s["last"],cp["last_equity"]),"month-end NAV")
    out={}
    for k,s in states.items():
        m=summary["results"][k]["metrics"]
        require(s["days"]==m["completed_sessions"]==summary["sessions"],"session count")
        require(close(s["last"]/initial-1,m["total_return"]) and close(s["worst"],m["max_drawdown"]),"return/drawdown")
        require(s["closed"]==m["closed_trades"] and close(s["fees"],m["fees_paid"]),"summary trades/fees")
        if s["closed"]:require(close(s["wins"]/s["closed"],m["win_rate"]),"win rate")
        if s["loss"]:require(close(s["profit"]/s["loss"],m["profit_factor"]),"profit factor")
        out[k]={"ending_equity":s["last"],"realized_net_pnl":s["pnl"],"open_and_unrealized_residual":s["last"]-initial-s["pnl"],
                "closed_trades":s["closed"],"overholding":dict(s["holds"]),"max_closed_holding_sessions":s["max_holding"],
                "blocked_sell_attempts":m["blocked_sell_attempts"],"stale_mark_count":m["stale_mark_count"],
                "years":{y:{**{a:b for a,b in v.items() if a!="peak"},"return":v["end_equity"]/v["start_equity"]-1} for y,v in s["years"].items()},
                "largest_closed_losses_sum":sum(x[0] for x in sorted(s["top_losses"])[:10])}
    return {"status":"I1_LEDGER_CHECK_PASS","formal_backtest_ready":False,"run_id":rid,"sessions":summary["sessions"],"results":out,
            "limitations":["daily price and tradeability evidence not independently replayed","blocked-sell reasons require I2 market join","fee assumptions not certified"]}
if __name__=="__main__":
    print(json.dumps(audit(),indent=2,ensure_ascii=False,allow_nan=False))
