#!/usr/bin/env python3
"""Extract exact residual dividend terms and classify strictly diagnostic rounding matches."""
from collections import Counter
from datetime import date
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
import json,os,sys,math
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_dividend_capture as cap,bt05_dividend_reconcile as rec
from value_screener.technical_research import sha256,write_new
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def main():
    p=Path("/var/lib/ashare-generic-research-work/issue-6861166057/output/partial-dividend-reconciliation.json")
    h="b5522f3f39bd4031c9e4668fb699b07bae57c4171fe581008e3240cd45e73855"
    need(sha256(p)==h,"reconciliation identity");d=read(p)
    need(len(d["events"])==841 and len(d["raw_receipts"])==100 and d["gross_only"] is True,"scope")
    root=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-dividend-100-v1"
    source={}
    for ds,ref in d["raw_receipts"].items():
        day=date.fromisoformat(ds);manifest=cap.folder(root,day)/"manifest.json"
        doc,rows=cap.receipt(root,day)
        need(sha256(manifest)==ref["receipt_sha256"] and doc["sha256"]==ref["data_sha256"],"raw receipt identity")
        source[ds]=rows
    fp=Path("/var/lib/ashare-generic-research-work/issue-6842342192/output/listing-factor-evidence.json")
    need(sha256(fp)=="ef929e7f94cfbe2f737fa5a33eb26a08c573abdc312898a8c0c2b3d01a8196cb","factor identity")
    factors=read(fp)["factor_changes"]
    counts=Counter();nulls=Counter();blocked={};conditional={};details={};classes=Counter()
    for k,v in sorted(d["events"].items()):
        a=v["candidate"];cat=v["category"]
        if cat=="EXPLICIT_TERMS_RECONCILED_NOT_RELEASED":continue
        need(cat in ("BLOCKED","CONDITIONAL_FIELDS_NOT_RELEASED"),"unexpected category")
        code,ds=a["code"],a["ex"];need(k==code+"_"+ds.replace("-",""),"event grain")
        rows=[r for r in source[ds] if r["ts_code"]==code and r["div_proc"]=="实施"]
        selected,hashes=rec.equivalent_implementation(rows)
        if selected is None:
            term="NO_IMPLEMENTED_ROW" if not rows else "CONFLICTING_IMPLEMENTED_ROWS"
        else:
            shares=selected.get("stk_div");cash=selected.get("cash_div_tax")
            for field in ("stk_div","stk_bo_rate","stk_co_rate","cash_div","cash_div_tax","record_date","pay_date","div_listdate","imp_ann_date","base_share"):
                if selected.get(field) is None or selected.get(field)=="":nulls[field]+=1
            if selected.get("cash_div") is None and cash is None:
                term="BOTH_CASH_FIELDS_NULL"
            elif cash is None:term="GROSS_CASH_NULL"
            elif shares is None:term="TOTAL_SHARE_FIELD_NULL"
            else:term="EXPLICIT_CASH_AND_SHARE_FIELDS"
        counts[cat]+=1;classes[term]+=1
        assumptions=a.get("field_assumptions",[])
        if cat=="BLOCKED":
            blocked[k]={"reason":a["reason"].upper(),"implemented_rows":len(rows),"terms_class":term,
                        "factor_change":v["factor_change"],"has_prior_factor_transition":k in factors}
        else:
            for x in assumptions:conditional[x.upper()]=conditional.get(x.upper(),0)+1
        details[k]={"classification":cat,"terms_class":term,"raw_rows":rows,"row_hashes":hashes,
                    "selected_raw_row":selected,"factor_evidence":factors.get(k),"candidate":a}
    need(counts=={"BLOCKED":12,"CONDITIONAL_FIELDS_NOT_RELEASED":56},"residual count")
    need(sha256(p)==h,"source unchanged")
    out=OUT/"partial-dividend-residual-evidence.json";write_new(out,details)
    write_new(OUT/"report.json",{"status":"OOS_PARTIAL_DIVIDEND_RESIDUAL_TERMS_NOT_CERTIFIED",
      "formal_backtest_ready":False,"residual_events":68,"classification":dict(counts),
      "terms_classes":dict(classes),"null_fields":dict(nulls),"conditional_assumptions":conditional,
      "blocked_events":blocked,"detail_sha256":sha256(out),"released_events":0,"api_requests":0})
if __name__=="__main__":main()
