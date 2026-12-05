#!/usr/bin/env python3
"""I7-C: bounded read-only evidence for the three exact blocked actions."""
import json
import os
import sys
from datetime import date
from pathlib import Path

SRC=Path(os.environ["ASHARE_SOURCE_ROOT"])
OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap
from value_screener import bt05_dividend_reconcile as rec
from value_screener.technical_research import sha256,write_new

TARGETS={"000088.SZ":"2020-08-19","601015.SH":"2021-07-08","000717.SZ":"2024-11-11"}
RAW=Path("/var/lib/ashare-collection-work/dividend")
BASE=WORK/"settlement-v5"
def require(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):
    return json.loads(p.read_text())
def key(d):
    return d.strftime("%Y%m%d")
def number_day(v):
    return int(v.replace("-","")) if v else None
def main():
    ref=read(WORK/"i4-v1-delisting-stress/run.json")
    require(ref["run_id"]=="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d","reference identity")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    calendar=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    candidate=BASE/"dividend-candidates.json"
    require(sha256(candidate)==ref["action_input_sha256"],"candidate identity")
    doc=read(candidate)
    require(sha256(calendar)==doc["calendar_sha256"]==cfg["calendar_sha256"],"calendar identity")
    sessions=bt04.read_calendar(calendar,date.fromisoformat(doc["warmup"]),date.fromisoformat(doc["through"]))
    refs={x["partition"]:x for x in doc["market_inputs"]}
    divrefs={x["day"]:x for x in doc["dividend_inputs"]}
    candidates={(x["code"],x["ex"]):x for x in doc["events"]}
    db=bt04.connect(OUT)
    result={}
    try:
        for code,daystr in TARGETS.items():
            event=candidates[code,daystr]
            require(event["kind"]=="blocked","expected blocked event")
            day=date.fromisoformat(daystr)
            i=sessions.index(day)
            window=sessions[i-5:i+6]
            market={}
            susp={}
            for rel,days in bt04.expected(window).items():
                refpart=refs[rel.as_posix()]
                mr=Path(cfg["market"])
                sr=Path(cfg["security"])
                mf=mr/rel/"manifest.json";sf=sr/rel/"manifest.json"
                require(sha256(mf)==refpart["market_receipt"] and sha256(sf)==refpart["security_receipt"],"partition receipt changed")
                m=read(mf);s=read(sf)
                mp=bt04.output_file(mr,mf.parent,m["outputs"]["market"],"market")
                sp=bt04.output_file(sr,sf.parent,s,"security")
                ep=bt04.output_file(mr,mf.parent,m["outputs"]["suspension_events"],"suspension_events")
                require(sha256(mp)==refpart["market"] and sha256(sp)==refpart["security"] and sha256(ep)==refpart["events"],"partition output changed")
                rows=db.execute('''SELECT m.trade_date,m.open,m."close",m.vol,m.adj_factor,
                   m.factor_valid,m.ohlcv_valid,m.limits_valid,m.suspend_event_count,
                   s.ts_code IS NOT NULL
                   FROM read_parquet(?) m LEFT JOIN read_parquet(?) s USING(ts_code,trade_date)
                   WHERE m.ts_code=? AND m.trade_date BETWEEN ? AND ? ORDER BY m.trade_date''',
                   [str(mp),str(sp),code,days[0],days[-1]]).fetchall()
                for d,o,c,v,f,fok,ok,lok,n,security in rows:
                    require(key(d) not in market,"duplicate bar")
                    market[key(d)]={"present":True,"open":o,"close":c,"vol":v,"factor":f,
                       "factor_valid":fok,"ohlcv_valid":ok,"limits_valid":lok,"suspend_event_count":n,"security_present":security}
                columns={r[0] for r in db.execute("DESCRIBE SELECT * FROM read_parquet(?)",[str(ep)]).fetchall()}
                if {"ts_code","trade_date"}<=columns:
                    rows=db.execute("SELECT trade_date,count(*) FROM read_parquet(?) WHERE ts_code=? AND trade_date BETWEEN ? AND ? GROUP BY trade_date",
                      [str(ep),code,days[0],days[-1]]).fetchall()
                    for d,n in rows:susp[key(d)]=n
            for d in window:
                market.setdefault(key(d),{"present":False})
                market[key(d)]["archived_suspension_event_rows"]=susp.get(key(d),0)
            evidence={"event_date":int(key(day)),"prior_session":int(key(sessions[i-1])),
                "reason":event["reason"].upper(),"candidate_id":event["id"],"market":market}
            try:
                receipt,rows=cap.receipt(RAW,day)
                dr=divrefs[daystr]
                require(receipt["sha256"]==dr["data"] and sha256(cap.folder(RAW,day)/"manifest.json")==dr["receipt"],"raw dividend identity")
                selected=[r for r in rows if r["ts_code"]==code]
                impl=[r for r in selected if r["div_proc"]=="实施"]
                equivalent,hashes=rec.equivalent_implementation(selected)
                evidence.update(dividend_status="VERIFIED_ARCHIVE",raw_rows=len(selected),implemented_rows=len(impl),
                    equivalent_implementation=equivalent is not None,distinct_implementation_hashes=len(hashes),dividend_sha256=dr["data"])
                detail={}
                for j,r in enumerate(selected[:12]):
                    row={"implemented":r["div_proc"]=="实施","row_sha256":cap.identity(r)}
                    for name in ("end_date","ann_date","record_date","ex_date","pay_date","div_listdate","imp_ann_date","base_date"):
                        row[name]=number_day(r.get(name))
                    for name in ("stk_div","stk_bo_rate","stk_co_rate","cash_div","cash_div_tax","base_share"):
                        v=r.get(name)
                        row[name]=v if type(v) in (int,float) else None
                    detail[str(j)]=row
                evidence["dividend_rows"]=detail
                evidence["dividend_rows_truncated"]=len(selected)>12
                if equivalent is not None:
                    prior=market[key(sessions[i-1])]
                    current=market[key(day)]
                    def bar(d,x):
                        return (d,x["factor"],x["close"]) if x["present"] and x["factor_valid"] else None
                    replay=rec.candidate(code,day,bar(sessions[i-1],prior),bar(day,current),selected,doc["withholding_assumption"],"diagnostic")
                    evidence["candidate_replay_kind"]=replay["kind"].upper()
                    if replay["kind"]=="blocked":evidence["candidate_replay_reason"]=replay["reason"].upper()
            except (FileNotFoundError,PermissionError,TypeError):
                evidence["dividend_status"]="ARCHIVE_NOT_ACCESSIBLE"
            result[code]=evidence
    finally:db.close()
    write_new(OUT/"report.json",{"status":"I7_C_EVIDENCE_COLLECTED_NOT_CERTIFIED",
        "formal_backtest_ready":False,"action_candidate_sha256":sha256(candidate),"results":result})
if __name__=="__main__":
    main()
