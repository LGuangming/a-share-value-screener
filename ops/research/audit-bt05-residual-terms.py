#!/usr/bin/env python3
"""Independent terms audit for non-gap residual actions; report assumptions, never fill nulls."""
from collections import Counter
from pathlib import Path
from datetime import date
from decimal import Decimal,ROUND_HALF_UP
from math import isfinite,isclose
import os,sys,json
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap,bt05_dividend_reconcile as rec
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def nonnegative(v):return type(v) in (int,float) and isfinite(v) and v>=0
def main():
    need(len(sys.argv)==2 and sys.argv[1] in ("null_cash","other_terms"),"fixed review scope")
    mode=sys.argv[1]
    p=Path("/var/lib/ashare-generic-research-work/issue-6839080159/output/residual-action-evidence.json")
    need(sha256(p)=="a6e30970f39800b354681826fd0be1948298b73fcbde908b8c6b842e399b2975","residual evidence identity")
    data=read(p)
    orig=WORK/"settlement-v5/dividend-candidates.json"
    need(sha256(orig)=="805095cb6ba39b8167c9f914e6cc2f0f4d11f6f743a8cd5dc3e28430f24da8ee","original identity")
    doc=read(orig);cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==doc["calendar_sha256"],"calendar identity")
    days=bt04.read_calendar(cal,date.fromisoformat(doc["warmup"]),date.fromisoformat(doc["through"]))
    ix={d:i for i,d in enumerate(days)}
    divrefs={r["day"]:r for r in doc["dividend_inputs"]};raw=Path("/var/lib/ashare-collection-work/dividend")
    cache={};classification=Counter();conditions=Counter();details={};focus={}
    for k,info in data.items():
        priority=info["priority"]
        if mode=="null_cash" and priority!="REVIEW_NULL_CASH_TERMS":continue
        if mode=="other_terms" and priority not in ("REVIEW_PROVIDER_FACTOR_OR_TERMS","REVIEW_SOURCE_DISCLOSURE"):continue
        it=info["inventory"];need(it["gap_sessions"]==0,"non-gap scope")
        code,ds=k.split("_");d=date(int(ds[:4]),int(ds[4:6]),int(ds[6:]))
        if d not in cache:
            h=divrefs[d.isoformat()]
            m,rows=cap.receipt(raw,d)
            need(m["sha256"]==h["data"] and sha256(cap.folder(raw,d)/"manifest.json")==h["receipt"],"raw identity")
            cache[d]=rows
        rows=[r for r in cache[d] if r["ts_code"]==code]
        need(len(rows)==it["raw_rows"],"raw count")
        row,hashes=rec.equivalent_implementation(rows)
        facts={"raw_rows":len(rows),"implemented_versions":len(hashes),"original_classification":info["category"],
            "before_factor":it["before_factor"],"after_factor":it["after_factor"],"prior_close":it["prior_close"]}
        if row is None:
            category="NO_ARCHIVED_DIVIDEND_ROWS" if not rows else "NO_UNIQUE_IMPLEMENTED_TERMS"
        else:
            shares=row["stk_div"];gross=row["cash_div_tax"];cash=row["cash_div"]
            record=cap.parse_day(row["record_date"]);imp=cap.parse_day(row["imp_ann_date"])
            pay=cap.parse_day(row["pay_date"]);listing=cap.parse_day(row["div_listdate"])
            both_null=gross is None and cash is None
            component_values=[row["stk_bo_rate"],row["stk_co_rate"]]
            # Explicitly identify missing components; no field is silently filled.
            known=[v for v in component_values if nonnegative(v)]
            component_match=nonnegative(shares) and ((len(known)==2 and isclose(sum(known),shares,rel_tol=0,abs_tol=1e-8)) or
                (len(known)==1 and any(v is None for v in component_values) and isclose(known[0],shares,rel_tol=0,abs_tol=1e-8)))
            record_ok=ix[d]>0 and record==days[ix[d]-1]
            ann_ok=record is not None and imp is not None and imp<=record
            listing_ok=listing is not None and listing>=d and listing in ix
            facts.update(raw_row_sha256=cap.identity(row),both_cash_fields_null=both_null,
                cash_div_tax=gross,cash_div=cash,stock_div=shares,bonus=row["stk_bo_rate"],conversion=row["stk_co_rate"],
                base_share=row.get("base_share"),record_date_ok=record_ok,implementation_date_ok=ann_ok,
                share_listing_ok=listing_ok,no_payment_date=pay is None,share_components_match_or_redundant_null=component_match)
            for name,ok in (("BOTH_CASH_NULL",both_null),("RECORD_OK",record_ok),("ANNOUNCEMENT_OK",ann_ok),("LISTING_OK",listing_ok),
                ("COMPONENTS_OK",component_match),("NO_PAYMENT_DATE",pay is None)):
                conditions[name]+=int(ok)
            prior=it["prior_close"];f0=it["before_factor"];f1=it["after_factor"]
            hypothetical=both_null and nonnegative(shares) and shares>0 and pay is None
            # Zero gross below is solely a hypothetical reconciliation test, never an accepted amount.
            g=0. if hypothetical else gross
            if all(nonnegative(v) for v in (g,shares,prior,f0,f1)) and 0<=g<prior and f0>.00005 and f1>.00005:
                expected=prior*(1+shares)/(prior-g)
                q=((Decimal(str(prior))-Decimal(str(g)))/(1+Decimal(str(shares)))).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
                observed=f1/f0
                if q>0:
                    rounded=prior/float(q)
                    interval=(f1-.00005)/(f0+.00005)<=rounded<=(f1+.00005)/(f0-.00005)
                    facts.update(hypothetical_zero_cash=hypothetical,expected_ratio=expected,observed_ratio=observed,
                        rounded_ratio=rounded,rounding_interval_match=interval,relative_error_bps=(observed/expected-1)*10000)
                    if hypothetical and interval and record_ok and ann_ok and listing_ok and component_match:
                        category="NULL_CASH_ROUNDING_MATCH_REQUIRES_DISCLOSURE"
                    elif hypothetical:category="NULL_CASH_REQUIRES_TERMS_OR_CAPITAL_BASIS"
                    elif interval:category="EXPLICIT_TERMS_ROUNDING_MATCH_REQUIRES_DATE_REVIEW"
                    else:category="EXPLICIT_TERMS_FACTOR_MISMATCH"
                else:category="INVALID_REFERENCE_PRICE"
            else:category="MISSING_OR_INVALID_NUMERIC_TERMS"
        classification[category]+=1
        details[k]={"classification":category,**facts}
        if code in ("603990.SH","000717.SZ"):
            focus[k]=details[k]
    expected=32 if mode=="null_cash" else 45
    need(len(details)==sum(classification.values())==expected,"review coverage")
    p=OUT/"terms-evidence.json";write_new(p,details)
    write_new(OUT/"report.json",{"status":"RESIDUAL_TERMS_EVIDENCE_NOT_CERTIFIED","formal_backtest_ready":False,
        "reviewed_events":expected,"classification":dict(classification),"conditions":dict(conditions),
        "focus":focus,"detail_sha256":sha256(p),"automatic_release":False,"source_modified":False})
if __name__=="__main__":main()
