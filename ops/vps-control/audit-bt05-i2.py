#!/usr/bin/env python3
"""I2: independently replay recorded holdings against pinned daily execution evidence.
Read-only to original outputs; bounded monthly parquet reads, no network."""
import json,sys,math
from pathlib import Path
from collections import Counter,defaultdict
from datetime import date
from tempfile import TemporaryDirectory
from importlib.util import spec_from_file_location,module_from_spec

HERE=Path(__file__).resolve().parent
spec=spec_from_file_location("i1",HERE/"audit-bt05-i1.py")
i1=module_from_spec(spec);spec.loader.exec_module(i1)
ROOT=i1.ROOT
WORK=ROOT.parent.parent
def require(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def main():
    config=read(Path("/etc/ashare-control/h1-v5.json"))
    sys.path.insert(0,config["backend"])
    import duckdb
    from value_screener import bt04_research as bt04
    from value_screener.technical_research import sha256
    run=read(ROOT/"run.json");summary=read(ROOT/"summary.json")
    signals=read(ROOT.parent/"signals"/"run.json")
    i1.audit(ROOT)
    calendar=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    require(sha256(calendar)==signals["calendar_sha256"],"calendar digest")
    sessions=bt04.read_calendar(calendar,date.fromisoformat(signals["warmup"]),date.fromisoformat(signals["end"]))
    cfg=run["config"];initial=cfg["initial_cash"]
    st={k:dict(hold={},marks={},pending=set(),locks={},cash=initial,receivable=0.,blocked=Counter(),stale=0,per_code=Counter(),last_bar={},last_traded={},index=-1,fees=0.,fills=0) for k in run["strategies"]}
    with TemporaryDirectory(dir=WORK/"scratch",prefix="i2-") as td:
        db=duckdb.connect(str(Path(td)/"audit.duckdb"),config={"threads":"1","memory_limit":"384MB","temp_directory":td})
        try:
            mf,sf,ids=bt04.receipts(db,Path(config["market"]),Path(config["security"]),sessions)
            require(ids==run["inputs"]==signals["inputs"],"market/security inputs")
            refs={r["file"]:r for r in summary["checkpoints"]}
            for (rel,days),mp in zip(bt04.expected(sessions).items(),mf):
                month=days[0].strftime("%Y-%m");name="month-"+month+".json"
                require(name in refs,"missing checkpoint")
                cp=read(ROOT/name)["body"]
                records={k:dict(zip(cp["sessions"],cp["records"][k])) for k in st}
                # Scan the month once; at most opening holdings plus all monthly fills.
                codes=sorted({c for s in st.values() for c in s["hold"]}|{f["ts_code"] for k in st for r in records[k].values() for f in r["fills"]})
                market=defaultdict(dict)
                if codes:
                    for row in db.execute("""SELECT trade_date,ts_code,open,"close",vol,up_limit,down_limit,limits_valid,ohlcv_valid,suspend_event_count
                         FROM read_parquet(?,hive_partitioning=false) WHERE trade_date BETWEEN ? AND ? AND ts_code IN (SELECT unnest(?::VARCHAR[]))""",[mp,days[0],days[-1],codes]).fetchall():
                        market[row[0]][row[1]]=row[2:]
                for day in days:
                    ds=day.isoformat()
                    if ds<run["start"] or ds>run["end"]:continue
                    rows=market.get(day,{})
                    def reason(c,side):
                        b=rows.get(c)
                        if b is None:return "missing_market_bar"
                        o,cl,v,u,d,lim,valid,ev=b
                        require(valid and ev is not None and ev>=0,"invalid evidence")
                        if ev>0:return "suspension_event"
                        if v<=0:return "zero_volume"
                        if cfg["strict_tradeability"] and (not lim or u is None or d is None):return "missing_limit_evidence"
                        if side=="sell" and lim and d is not None and o<=d+1e-7:return "open_at_down_limit"
                        if side=="buy" and lim and u is not None and o>=u-1e-7:return "open_at_up_limit"
                        return None
                    fee=next(x for x in reversed(run["fee_periods"]) if x["start"]<=ds)
                    for k,s in st.items():
                        r=records[k][ds];s["index"]+=1;idx=s["index"]
                        for c in list(s["locks"]):
                            if s["locks"][c]<=ds:del s["locks"][c]
                        for a in r["corporate_actions"]:
                            if a["type"]=="ENTITLEMENT":
                                c=a["code"];h=s["hold"][c]
                                require(h["shares"]==a["old_shares"],"action shares")
                                h["shares"]=a["new_shares"];h["dividend"]+=a["net_cash_receivable"]
                                s["receivable"]+=a["net_cash_receivable"]
                                if a["shares_tradable_on"]>ds:s["locks"][c]=a["shares_tradable_on"]
                        sold={f["ts_code"] for f in r["fills"] if f["side"]=="SELL"}
                        due={c for c,h in s["hold"].items() if idx-h["index"]>=cfg["holding_sessions"] or c in s["pending"]}
                        require(sold<=due,"unexpected exit")
                        for c in due:
                            why="share_lock" if c in s["locks"] else reason(c,"sell")
                            if why:
                                require(c not in sold,"blocked sale filled")
                                s["blocked"][why]+=1;s["per_code"][c]+=1
                            else:require(c in sold,"eligible due sale missing")
                        for f in r["fills"]:
                            c=f["ts_code"];side=f["side"].lower();b=rows[c];o,cl,v,u,d,lim,valid,ev=b
                            require(reason(c,side) is None,"untradable fill")
                            expected=o*(1+fee["slippage_rate"] if side=="buy" else 1-fee["slippage_rate"])
                            if lim:expected=min(expected,u) if side=="buy" and u is not None else max(expected,d) if side=="sell" and d is not None else expected
                            require(math.isclose(expected,f["price"],rel_tol=1e-10,abs_tol=1e-8),"fill price")
                            n=f["shares"];gross=n*f["price"]
                            cost=max(fee["min_commission"],gross*fee["commission_rate"])+gross*(fee["transfer_rate"]+(fee["sell_tax_rate"] if side=="sell" else 0))
                            require(math.isclose(cost,f["fees"],rel_tol=1e-10,abs_tol=1e-8),"fill fee")
                            s["fees"]+=cost;s["fills"]+=1
                            if side=="sell":
                                require(s["hold"][c]["shares"]==n,"sell shares")
                                del s["hold"][c];s["marks"].pop(c);s["pending"].discard(c);s["cash"]+=gross-cost
                            else:
                                require(c not in s["hold"],"duplicate buy")
                                s["cash"]-=gross+cost;s["hold"][c]={"shares":n,"cost":gross,"buy_fee":cost,"dividend":0.,"index":idx,"entry_day":ds}
                                s["marks"][c]=f["price"]
                        for a in r["corporate_actions"]:
                            if a["type"]=="PAYMENT":s["cash"]+=a["amount"];s["receivable"]-=a["amount"]
                        nav=s["cash"]+s["receivable"]
                        for c,h in s["hold"].items():
                            b=rows.get(c)
                            if b is None:s["stale"]+=1
                            else:
                                o,cl,v,u,d,lim,valid,ev=b
                                s["marks"][c]=cl;s["last_bar"][c]=ds
                                if v>0 and ev==0:
                                    s["last_traded"][c]=ds
                                    if cfg["stop_loss_rate"] is not None and cl*h["shares"]+h["dividend"]<=h["cost"]*(1-cfg["stop_loss_rate"]):s["pending"].add(c)
                            nav+=h["shares"]*s["marks"][c]
                        require(math.isclose(nav,r["equity"]["equity"],rel_tol=1e-10,abs_tol=1e-5),"daily NAV "+ds+" "+k)
            _,_,checked=bt04.receipts(db,Path(config["market"]),Path(config["security"]),sessions)
            require(checked==ids,"inputs changed")
        finally:db.close()
    out={}
    for k,s in st.items():
        m=summary["results"][k]["metrics"]
        require(sum(s["blocked"].values())==m["blocked_sell_attempts"],"blocked sells reconciliation")
        require(s["stale"]==m["stale_mark_count"],"stale count reconciliation")
        positions=[]
        for c,h in sorted(s["hold"].items()):
            val=h["shares"]*s["marks"][c]
            positions.append({"code":c,"entry_day":h["entry_day"],"held_sessions":s["index"]-h["index"],"shares":h["shares"],"entry_cost_including_fee":h["cost"]+h["buy_fee"],"mark":s["marks"][c],"market_value":val,"net_dividend_entitlement":h["dividend"],"unrealized_net_pnl_before_exit_fee":val-h["cost"]-h["buy_fee"]+h["dividend"],"last_market_bar":s["last_bar"].get(c),"last_traded_bar":s["last_traded"].get(c),"blocked_sell_attempts":s["per_code"][c]})
        out[k]={"daily_nav_reconciled":True,"fills_checked":s["fills"],"blocked_sell_reasons":dict(s["blocked"]),"stale_marks":s["stale"],"ending_positions":positions,"cash":s["cash"],"receivable":s["receivable"]}
    print(json.dumps({"status":"I2_MARKET_LEDGER_PASS","formal_backtest_ready":False,"results":out,"limitations":["same source snapshot not independent vendor","no delisting settlement assumption","buy signal eligibility/ranking not audited by I2","fee assumptions not certified"]},indent=2,allow_nan=False))
if __name__=="__main__":main()
