#!/usr/bin/env python3
"""Inspect original terms and cent-rounded reconciliation, without changing evidence."""
from collections import Counter,defaultdict
from decimal import Decimal,ROUND_HALF_UP
from datetime import date
from pathlib import Path
import json,os,sys,math
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]); OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_dividend_capture as cap,bt05_dividend_reconcile as rec
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def main():
    root=Path("/var/lib/ashare-generic-research-work/issue-6810957512/output")
    p=root/"action-inventory.json"
    need(sha256(p)=="c8a15769ac2cb8ff22c9e6fbf15536692efa04736a3f208bd3b423affabb231c","inventory hash")
    inventory=read(p)
    original=WORK/"settlement-v5/dividend-candidates.json"
    ref=read(WORK/"i4-v1-delisting-stress/run.json")
    need(sha256(original)==ref["action_input_sha256"],"original candidate hash")
    doc=read(original)
    refs={r["day"]:r for r in doc["dividend_inputs"]}
    candidates={r["id"]:r for r in doc["events"] if r["kind"]=="blocked"}
    need(len(inventory)==len(candidates)==259,"inventory size")
    cache={};summary=Counter();focus={};details={}
    raw=Path("/var/lib/ashare-collection-work/dividend")
    for key,item in inventory.items():
        if item["classification"] not in ("IMPLEMENTATION_NEEDS_RECONCILIATION","CONFLICTING_IMPLEMENTATION"):continue
        original_row=candidates[item["candidate_id"]]
        code=original_row["code"];ds=original_row["ex"];d=date.fromisoformat(ds)
        need(key==code+"_"+d.strftime("%Y%m%d"),"inventory key mismatch")
        if ds not in cache:
            m,rows=cap.receipt(raw,d);h=refs[ds]
            need(m["sha256"]==h["data"] and sha256(cap.folder(raw,d)/"manifest.json")==h["receipt"],"archive hash")
            cache[ds]=rows
        rows=[r for r in cache[ds] if r["ts_code"]==code]
        row,hashes=rec.equivalent_implementation(rows)
        result={"event_date":int(d.strftime("%Y%m%d")),"raw_versions":len(hashes),"original_reason":item["original_reason"]}
        category="CONFLICTING_TERMS"
        if row is not None:
            result["raw_row_sha256"]=cap.identity(row)
            shares=row.get("stk_div");cash=row.get("cash_div_tax")
            result.update(shares=shares,cash_div_tax=cash,cash_div=row.get("cash_div"),bonus=row.get("stk_bo_rate"),conversion=row.get("stk_co_rate"))
            nullcash=cash is None and row.get("cash_div") is None
            category="MISSING_NUMERIC_TERMS"
            if isinstance(shares,(int,float)) and shares>=0 and (isinstance(cash,(int,float)) or (nullcash and shares>0 and not row.get("pay_date"))):
                gross=0 if nullcash else cash
                prior=item["prior_close"]; observed=item["factor_ratio"]
                if prior and observed and 0<=gross<prior:
                    expected=prior*(1+shares)/(prior-gross)
                    refprice=(Decimal(str(prior))-Decimal(str(gross)))/(1+Decimal(str(shares)))
                    rounded=refprice.quantize(Decimal("0.01"),rounding=ROUND_HALF_UP)
                    if rounded>0:
                        rounded_ratio=prior/float(rounded)
                        # Factor observations have four decimal places; compare their bounded intervals.
                        before=item["before_factor"];after=item["after_factor"]
                        lo=(after-.00005)/(before+.00005) if before>.00005 else 0
                        hi=(after+.00005)/(before-.00005) if before>.00005 else 1e18
                        result.update(expected_ratio=expected,rounded_ratio=rounded_ratio,observed_ratio=observed,
                            relative_error_bps=(observed/expected-1)*10000,rounded_error_bps=(observed/rounded_ratio-1)*10000,
                            null_cash_assumption=nullcash,rounding_interval_match=lo<=rounded_ratio<=hi,
                            record_date=int(row["record_date"]) if row.get("record_date") else None,
                            share_list_date=int(row["div_listdate"]) if row.get("div_listdate") else None)
                        category="UNRECONCILED_TERMS"
                        if item["gap_sessions"]>0:
                            category="GAP_NEEDS_SETTLEMENT"
                        elif lo<=rounded_ratio<=hi:
                            category="CENT_ROUNDING_MATCH_NULL_CASH" if nullcash else "CENT_ROUNDING_MATCH_EXPLICIT_TERMS"
                        else:
                            category="FACTOR_TERMS_MISMATCH_NULL_CASH" if nullcash else "FACTOR_TERMS_MISMATCH_EXPLICIT"
        result["classification"]=category;summary[category]+=1;details[key]=result
        if code in ("603990.SH","000717.SZ"):focus[key]=result
    need(len(details)==217,"implementation review coverage")
    out=OUT/"implementation-reconciliation.json";write_new(out,details)
    write_new(OUT/"report.json",{"status":"IMPLEMENTATION_RECONCILIATION_DIAGNOSTIC_NOT_CERTIFIED","formal_backtest_ready":False,
        "reviewed_events":len(details),"classification":dict(summary),"focus_events":focus,"detail_sha256":sha256(out),
        "original_data_modified":False,"automatic_release":False})
if __name__=="__main__":main()
