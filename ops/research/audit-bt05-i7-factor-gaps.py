#!/usr/bin/env python3
"""Read-only I7-C follow-up: bridge suspension gaps without assuming settlement."""
import json
import os
import sys
from datetime import date
from pathlib import Path
from collections import Counter

SRC=Path(os.environ["ASHARE_SOURCE_ROOT"])
OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap
from value_screener.technical_research import sha256,write_new

TARGETS={"000088.SZ":"2020-08-19","601015.SH":"2021-07-08","000717.SZ":"2024-11-11"}
RAW=Path("/var/lib/ashare-collection-work/dividend")
def read(p):return json.loads(p.read_text())
def require(ok,msg):
    if not ok:raise ValueError(msg)
def key(d):return d.strftime("%Y%m%d")
def main():
    ref=read(WORK/"i4-v1-delisting-stress/run.json")
    require(ref["run_id"]=="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d","reference identity")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    path=WORK/"settlement-v5/dividend-candidates.json"
    require(sha256(path)==ref["action_input_sha256"],"candidate identity")
    doc=read(path)
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    require(sha256(cal)==doc["calendar_sha256"]==cfg["calendar_sha256"],"calendar identity")
    sessions=bt04.read_calendar(cal,date.fromisoformat(doc["warmup"]),date.fromisoformat(doc["through"]))
    refs={x["partition"]:x for x in doc["market_inputs"]}
    divrefs={x["day"]:x for x in doc["dividend_inputs"]}
    db=bt04.connect(OUT)
    results={}
    try:
        for code,ds in TARGETS.items():
            day=date.fromisoformat(ds);i=sessions.index(day)
            window=sessions[max(0,i-120):i+1]
            market={};events={}
            root=Path(cfg["market"])
            for rel,days in bt04.expected(window).items():
                h=refs[rel.as_posix()];mf=root/rel/"manifest.json"
                require(sha256(mf)==h["market_receipt"],"market receipt changed")
                m=read(mf)
                mp=bt04.output_file(root,mf.parent,m["outputs"]["market"],"market")
                ep=bt04.output_file(root,mf.parent,m["outputs"]["suspension_events"],"suspension_events")
                require(sha256(mp)==h["market"] and sha256(ep)==h["events"],"partition identity")
                for d,c,v,f,valid,ohlcv,n in db.execute('''SELECT trade_date,"close",vol,adj_factor,factor_valid,ohlcv_valid,suspend_event_count FROM read_parquet(?) WHERE ts_code=? AND trade_date BETWEEN ? AND ?''',[str(mp),code,days[0],days[-1]]).fetchall():
                    require(d not in market,"duplicate market row")
                    market[d]={"close":c,"vol":v,"factor":f,"factor_valid":valid,"ohlcv_valid":ohlcv,"event_count":n}
                cols={r[0] for r in db.execute("DESCRIBE SELECT * FROM read_parquet(?)",[str(ep)]).fetchall()}
                if {"ts_code","trade_date"}<=cols:
                    if "suspend_type" in cols:
                        rows=db.execute("SELECT trade_date,suspend_type,count(*) FROM read_parquet(?) WHERE ts_code=? AND trade_date BETWEEN ? AND ? GROUP BY trade_date,suspend_type",[str(ep),code,days[0],days[-1]]).fetchall()
                    else:
                        rows=[(d,None,n) for d,n in db.execute("SELECT trade_date,count(*) FROM read_parquet(?) WHERE ts_code=? AND trade_date BETWEEN ? AND ? GROUP BY trade_date",[str(ep),code,days[0],days[-1]]).fetchall()]
                    for d,t,n in rows:
                        events.setdefault(d,Counter())[{"S":"SUSPEND","R":"RESUME"}.get(t,"OTHER")]+=n
            previous=[d for d in window[:-1] if d in market and market[d]["vol"]>0 and market[d]["factor_valid"] and market[d]["ohlcv_valid"]]
            row={"event_date":int(key(day)),"prior_bar_found":bool(previous),"current_bar":market.get(day),"event_day_suspension_types":dict(events.get(day,{}))}
            if not previous:
                results[code]=row;continue
            p=previous[-1];before=market[p];after=market[day]
            gap=[d for d in window if p<d<day]
            row.update(last_traded_date=int(key(p)),prior_bar=before,gap_sessions=len(gap),
                       gap_sessions_with_event=sum(d in events for d in gap),
                       gap_sessions_without_bar=sum(d not in market for d in gap),
                       factor_ratio=after["factor"]/before["factor"],
                       factor_delta=after["factor"]-before["factor"],
                       gap_suspension_types=dict(sum((events.get(d,Counter()) for d in gap),Counter())))
            counts=Counter();dividend_rows={}
            for d in [*gap,day]:
                ds2=d.isoformat()
                if ds2 not in divrefs:
                    counts["outside_captured_scope"]+=1;continue
                manifest,rows=cap.receipt(RAW,d)
                h=divrefs[ds2]
                require(manifest["sha256"]==h["data"] and sha256(cap.folder(RAW,d)/"manifest.json")==h["receipt"],"dividend receipt changed")
                counts["verified_sessions"]+=1
                for j,r in enumerate(x for x in rows if x["ts_code"]==code):
                    counts["matching_rows"]+=1
                    counts["implemented_rows"]+=int(r["div_proc"]=="实施")
                    if len(dividend_rows)<20:
                        v={"implemented":r["div_proc"]=="实施","sha256":cap.identity(r)}
                        for n in ("record_date","ex_date","pay_date","div_listdate"):
                            v[n]=int(r[n]) if r.get(n) else None
                        for n in ("stk_div","cash_div_tax","cash_div"):
                            v[n]=r.get(n)
                        dividend_rows[key(d)+"_"+str(j)]=v
            row["dividend_scope"]=dict(counts)
            row["dividend_rows"]=dividend_rows
            row["dividend_rows_truncated"]=counts["matching_rows"]>len(dividend_rows)
            results[code]=row
    finally:db.close()
    require(sha256(path)==ref["action_input_sha256"],"candidate changed")
    write_new(OUT/"report.json",{"status":"I7_C_GAP_AUDIT_NOT_CERTIFIED","formal_backtest_ready":False,"results":results})
if __name__=="__main__":main()
