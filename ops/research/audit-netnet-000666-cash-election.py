#!/usr/bin/env python3
"""Audit 000666 cash-election entitlement in immutable Net-Net #232.
No modeled settlement, no simulated fill, no production writes.
"""
from datetime import date
from pathlib import Path
import os,sys,math,json
src=Path(os.environ["ASHARE_SOURCE_ROOT"]);out=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(src/"backend"))
from value_screener import bt04_research as bt04,bt05_research as bt05
from value_screener.technical_research import sha256,write_new
ROOT=Path("/var/lib/ashare-generic-research-work/issue-6863755762/output/netnet_v1")
RID="788b6bdc9095d946617a88b26090ba537755f1ae7cb41b011e4a7f269f7eb838"
CODE="000666.SZ"
DATES=[date(2023,8,31),date(2023,9,22),date(2023,10,12),date(2023,10,13),date(2023,10,16),date(2023,10,19),date(2023,10,26),date(2025,12,31)]
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return bt04.json_file(p)
def main():
    run=read(ROOT/"run.json");summary=read(ROOT/"summary.json")
    need(run["run_id"]==summary["run_id"]==RID==bt05.identity({k:v for k,v in run.items() if k!="run_id"}),"run identity")
    need(sha256(ROOT/"projection.json")=="554575309587a015c072b62eb02e392d194c91de10ce9a767bd4465d3a17cd3d","projection identity")
    records={};prior=None;shares=0;entry=None;months={};actions=[];fills=[];snapshots={}
    for ref in summary["checkpoints"]:
        b,h=bt05.verify_checkpoint(ROOT/ref["file"],RID,prior)
        need(h==ref["sha256"],"checkpoint identity");prior=h
        for rec in b["records"]["netnet_v1"]:
            d=date.fromisoformat(rec["equity"]["day"]);need(d not in records,"duplicate session");records[d]=rec
            for a in rec["corporate_actions"]:
                if a.get("code")!=CODE:continue
                actions.append(a)
                if a["type"]=="ENTITLEMENT":
                    need(shares==a["old_shares"],"entitlement size");shares=a["new_shares"]
                elif a["type"]=="DELISTING_ZERO_RECOVERY_STRESS":shares=0;entry=None
                elif a["type"]!="SHARES_AVAILABLE":raise ValueError("unknown holding action")
            for f in rec["fills"]:
                if f["ts_code"]!=CODE:continue
                fills.append(f)
                if f["side"]=="BUY":
                    need(shares==0,"duplicate buy");shares=f["shares"];entry=d
                elif f["side"]=="SELL":
                    need(shares==f["shares"],"sell size");shares=0;entry=None
                else:raise ValueError("unknown fill")
            if d in DATES:snapshots[d.isoformat()]={"shares":shares,"entry_date":int(entry.strftime("%Y%m%d")) if entry else None}
        state=b["portfolios"]["netnet_v1"];pos=state["holdings"].get(CODE)
        need((pos["size"] if pos else 0)==shares,"monthly holding reconciliation")
        if pos:months[b["month"]]={"shares":shares,"mark":state["marks"][CODE],"entry_price":pos["entry_price"],"share_lock":CODE in state.get("share_locks",{}),"pending_exit":CODE in state["pending"]}
    need(len(records)==1338 and len(snapshots)==len(DATES),"calendar coverage")
    qty=snapshots["2023-09-22"]["shares"]
    need(qty>0,"no registered holding")
    need(all(v["shares"]==qty for k,v in snapshots.items() if k>="2023-09-22"),"shares changed during exercise window")
    need(months["2023-09"]["share_lock"] is False and months["2023-10"]["share_lock"] is False,"share lock")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    work=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
    source=read(work/"settlement-v5/signals/run.json")
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==cfg["calendar_sha256"]==source["calendar_sha256"],"calendar identity")
    sessions=bt04.read_calendar(cal,date.fromisoformat(source["warmup"]),date.fromisoformat(source["end"]))
    db=bt04.connect(out);observed=[];valid_late=0
    try:
        mf,sf,inputs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
        need(inputs==run["inputs"]==source["inputs"],"market identity")
        for i,(_,ds) in enumerate(bt04.expected(sessions).items()):
            if ds[-1]<date(2023,8,1):continue
            for d,close,vol,valid in db.execute("""SELECT trade_date,"close",vol,ohlcv_valid FROM read_parquet(?,hive_partitioning=false)
                WHERE ts_code=? AND trade_date BETWEEN ? AND ? ORDER BY trade_date""",[mf[i],CODE,ds[0],ds[-1]]).fetchall():
                observed.append({"date":d.isoformat(),"close":close,"vol":vol,"valid":valid})
                if d>=date(2023,10,26) and valid and vol>0:valid_late+=1
        need(bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)[2]==inputs,"market drift")
    finally:db.close()
    need(valid_late==0,"post-delist market bars")
    tradable=[r for r in observed if r["valid"] and r["vol"]>0]
    need(tradable,"no observed traded bars")
    last=tradable[-1];mark=months["2025-12"]["mark"]
    # Public source: issuer announcement 2023-64. Price/settlement are conditional;
    # position ledger does not establish real account-level registration eligibility.
    terms={"record_date":"2023-09-22","first_exercise":"2023-10-13","last_exercise":"2023-10-19",
        "first_settlement":"2023-10-16","cash_per_share":9.24,"issuer_last_close":8.97,
        "source":"https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=9568749&stockid=000666"}
    detail={"run_id":RID,"code":CODE,"snapshots":snapshots,"monthly_holding":months,"fills":fills,"actions":actions,
        "observed_bars":observed,"cash_option_terms":terms,"gross_cash_if_all_eligible_and_exercised":qty*9.24,
        "formal_backtest_ready":False}
    p=out/"cash-election-evidence.json";write_new(p,detail)
    write_new(out/"report.json",{"status":"NETNET_CASH_ELECTION_EVIDENCE_NOT_SETTLED","formal_backtest_ready":False,
      "run_id":RID,"record_date_shares":qty,"first_exercise_shares":snapshots["2023-10-13"]["shares"],
      "first_settlement_shares":snapshots["2023-10-16"]["shares"],"final_shares":shares,
      "last_observed_trade":int(last["date"].replace("-","")),"last_observed_close":last["close"],
      "issuer_last_close":8.97,"last_close_matches_issuer":math.isclose(last["close"],8.97,abs_tol=1e-8,rel_tol=0),
      "stale_mark":mark,"stale_mark_value":shares*mark,"gross_election_cash":qty*9.24,
      "gross_cash_minus_stale_mark":qty*9.24-shares*mark,"account_eligibility_certified":False,
      "cash_election_executed":False,"detail_sha256":sha256(p),"api_requests":0})
if __name__=="__main__":main()
