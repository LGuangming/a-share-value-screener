#!/usr/bin/env python3
"""Classify settlement feasibility for the 62 unique implemented gap events."""
from collections import Counter
from datetime import date
from decimal import Decimal,ROUND_HALF_UP
from math import isclose,isfinite
from pathlib import Path
import json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def valid(x):return type(x) in (int,float) and isfinite(x) and x>=0
def main():
    p=Path("/var/lib/ashare-generic-research-work/issue-6839384615/output/gap-window-evidence.json")
    q=Path("/var/lib/ashare-generic-research-work/issue-6839080159/output/residual-action-evidence.json")
    need(sha256(p)=="5c3afbb7f7e9b8d35c502269b6a1718ecf836f7c080b383644889dc19c48dc95","gap evidence")
    need(sha256(q)=="a6e30970f39800b354681826fd0be1948298b73fcbde908b8c6b842e399b2975","residual evidence")
    gaps=read(p);residual=read(q)
    original=WORK/"settlement-v5/dividend-candidates.json"
    need(sha256(original)=="805095cb6ba39b8167c9f914e6cc2f0f4d11f6f743a8cd5dc3e28430f24da8ee","original hash")
    doc=read(original);cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==doc["calendar_sha256"],"calendar")
    days=bt04.read_calendar(cal,date.fromisoformat(doc["warmup"]),date.fromisoformat(doc["through"]));sessions=set(days)
    refs={r["day"]:r for r in doc["dividend_inputs"]};raw=Path("/var/lib/ashare-collection-work/dividend")
    by_key={(r["code"],r["ex"]):r for r in doc["events"]}
    classes=Counter();timing=Counter();details={};verified=0
    for key,info in gaps.items():
        if info["classification"] not in ("IMPLEMENTATION_BEFORE_RESUMPTION","IMPLEMENTATION_ON_RESUME_OR_EVENT_DAY"):continue
        it=residual[key]["inventory"];code,ds=key.split("_")
        resume=date(int(ds[:4]),int(ds[4:6]),int(ds[6:]))
        t=str(it["last_trade_date"]);prior=date(int(t[:4]),int(t[4:6]),int(t[6:]))
        need(len(info["events"])==1,"unique event date")
        event=info["events"][0];row=event["row"];ex=date.fromisoformat(event["ex"])
        need(row is not None and row["ts_code"]==code and cap.parse_day(row["ex_date"])==ex,"event grain")
        m,rr=cap.receipt(raw,ex);h=refs[ex.isoformat()]
        need(m["sha256"]==h["data"] and sha256(cap.folder(raw,ex)/"manifest.json")==h["receipt"] and row in rr,"raw identity")
        verified+=1
        record=cap.parse_day(row["record_date"]);imp=cap.parse_day(row["imp_ann_date"])
        pay=cap.parse_day(row["pay_date"]);listing=cap.parse_day(row["div_listdate"])
        shares=row["stk_div"];gross=row["cash_div_tax"];p0=it["prior_close"];f0=it["before_factor"];f1=it["after_factor"]
        other=by_key.get((code,ex.isoformat()))
        separate=ex!=resume and other is not None
        facts={"actual_ex_date":int(ex.strftime("%Y%m%d")),"resume_or_block_date":int(ds),"last_trade_date":it["last_trade_date"],
               "record_date":int(record.strftime("%Y%m%d")) if record else None,
               "record_within_gap":record is not None and prior<=record<ex,"announcement_valid":imp is not None and record is not None and imp<=record,
               "separate_original_event":separate,"separate_original_supported":separate and other["kind"]!="blocked",
               "all_gap_sessions_suspended":it["all_gap_sessions_suspended"],"explicit_gross":gross,"share_rate":shares,
               "pay_before_resume":pay is not None and pay<resume,"shares_list_before_resume":listing is not None and listing<resume}
        for name in ("record_within_gap","announcement_valid","separate_original_event","separate_original_supported","all_gap_sessions_suspended","pay_before_resume","shares_list_before_resume"):
            timing[name]+=int(facts[name])
        if not all(valid(x) for x in (gross,shares,p0,f0,f1)) or not 0<=gross<p0 or f0<=.00005 or f1<=.00005 or gross+shares==0:
            category="MISSING_OR_INVALID_EXPLICIT_TERMS"
        else:
            qprice=((Decimal(str(p0))-Decimal(str(gross)))/(1+Decimal(str(shares)))).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
            match=qprice>0 and (f1-.00005)/(f0+.00005)<=p0/float(qprice)<=(f1+.00005)/(f0-.00005)
            facts["rounding_interval_match"]=match
            if not match:category="FACTOR_RECONCILIATION_REQUIRED"
            elif not facts["record_within_gap"] or not facts["announcement_valid"]:category="RECORD_OR_ANNOUNCEMENT_REVIEW"
            elif not it["all_gap_sessions_suspended"]:category="SUSPENSION_EVIDENCE_INCOMPLETE"
            elif (gross>0 and (pay is None or pay<ex)) or (shares>0 and (listing is None or listing<ex or listing not in sessions)):category="PAYMENT_OR_LISTING_REVIEW"
            elif separate:category="LINK_SEPARATE_EVENT_AVOID_DOUBLE_COUNT"
            elif ex!=resume:category="EX_DATE_INSIDE_GAP_NEEDS_LEDGER"
            else:category="RESUME_DAY_CANDIDATE_NEEDS_LEDGER"
        classes[category]+=1
        details[key]={"classification":category,**facts,"raw_row_sha256":cap.identity(row)}
    need(len(details)==sum(classes.values())==verified==62,"coverage")
    path=OUT/"gap-settlement-feasibility.json";write_new(path,details)
    write_new(OUT/"report.json",{"status":"GAP_SETTLEMENT_FEASIBILITY_NOT_CERTIFIED","formal_backtest_ready":False,
         "reviewed_events":62,"classification":dict(classes),"timing_conditions":dict(timing),
         "detail_sha256":sha256(path),"newly_released_events":0,"automatic_release":False})
if __name__=="__main__":main()
