#!/usr/bin/env python3
"""Extract full-period residual terms, distinguish absent vs conflicting rows and isolate gap evidence."""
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
    p=Path("/var/lib/ashare-generic-research-work/issue-6915639679/output/full-dividend-reconciliation.json")
    h="5caaff5963570ca1c99d9544e4d5c63dff31d6ff32771ef07d9059ff9ef1b303"
    need(sha256(p)==h,"reconciliation identity");d=read(p)
    need(len(d["events"])==2901 and len(d["raw_receipts"])==223 and d["gross_only"] is True,"scope")
    root=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-dividend-223-v1"
    need(sha256(root/"snapshot-manifest.json")=="91a89c0b38e82162185257d5c337981cb142e53cb964da26e2f349f446492cf9","snapshot identity")
    source={}
    for ds,ref in d["raw_receipts"].items():
        day=date.fromisoformat(ds);manifest=cap.folder(root,day)/"manifest.json"
        doc,rows=cap.receipt(root,day)
        need(sha256(manifest)==ref["receipt_sha256"] and doc["sha256"]==ref["data_sha256"],"raw receipt identity")
        source[ds]=rows
    fp=Path("/var/lib/ashare-generic-research-work/issue-6842342192/output/listing-factor-evidence.json")
    need(sha256(fp)=="ef929e7f94cfbe2f737fa5a33eb26a08c573abdc312898a8c0c2b3d01a8196cb","factor identity")
    factors=read(fp)["factor_changes"]
    counts=Counter();nulls=Counter();blocked={};conditional={};details={};classes=Counter();reason_terms=Counter();gap_classes=Counter();prior_residuals=0
    prior_p=Path("/var/lib/ashare-generic-research-work/issue-6861338659/output/partial-dividend-residual-evidence.json")
    need(sha256(prior_p)=="fc2a7a5d6e24a00c743125e8e73d0f64e08b4cd28d9a459467cc97d2cd08d6e4","prior residual identity")
    prior=read(prior_p);need(len(prior)==68,"prior residual scope")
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
            reason=a["reason"].upper();reason_terms[(reason,term)]+=1
            if reason=="MISSING_PRIOR_OR_CURRENT_MARKET_BAR":
                gap_classes["OBSERVED_FACTOR_CHANGE_ACROSS_GAP" if k in factors and factors[k]["category"]=="GAP_FACTOR_CHANGE" else "REQUIRES_BAR_PRESENCE_REVIEW"]+=1
            blocked[k]={"reason":reason,"implemented_rows":len(rows),"terms_class":term,
                        "factor_change":v["factor_change"],"has_prior_factor_transition":k in factors}
        else:
            for x in assumptions:conditional[x.upper()]=conditional.get(x.upper(),0)+1
        details[k]={"classification":cat,"terms_class":term,"raw_rows":rows,"row_hashes":hashes,
                    "selected_raw_row":selected,"factor_evidence":factors.get(k),"candidate":a}
    need(counts=={"BLOCKED":41,"CONDITIONAL_FIELDS_NOT_RELEASED":115},"residual count")
    need(all(details[k]==v for k,v in prior.items()),"prior residual detail drift")
    reason_breakdown={}
    for (reason,term),n in sorted(reason_terms.items()):reason_breakdown.setdefault(reason,{})[term]=n
    targets={k:{"reason":v["reason"],"source_terms_class":v["terms_class"]} for k,v in blocked.items()}
    target_path=OUT/"blocked-disclosure-review-targets.json"
    write_new(target_path,{"schema":"oos-dividend-blocked-review-targets-v1","formal_backtest_ready":False,"source_reconciliation_sha256":h,"targets":targets})
    need(sha256(p)==h,"source unchanged")
    out=OUT/"full-dividend-residual-evidence.json";write_new(out,details)
    write_new(OUT/"report.json",{"status":"OOS_FULL_DIVIDEND_RESIDUAL_TERMS_NOT_CERTIFIED",
      "formal_backtest_ready":False,"residual_events":156,"prior_residuals_reconciled":68,"blocked_reason_terms":reason_breakdown,"gap_classes":dict(gap_classes),"review_targets_sha256":sha256(target_path),"classification":dict(counts),
      "terms_classes":dict(classes),"null_fields":dict(nulls),"conditional_assumptions":conditional,
      "blocked_events":blocked,"detail_sha256":sha256(out),"released_events":0,"api_requests":0})
if __name__=="__main__":
    try:main()
    except Exception as e:
        import traceback,re
        traceback.print_exc()
        frame=traceback.extract_tb(e.__traceback__)[-1]
        reason=re.sub("[^A-Z0-9_]","_",str(e).upper())[:72] if type(e) is ValueError and re.fullmatch("[A-Za-z0-9 _-]{1,72}",str(e)) else "CHECK_LOCAL_LOG"
        write_new(OUT/"report.json",{"status":"OOS_RESIDUAL_AUDIT_BLOCKED","formal_backtest_ready":False,"exception":type(e).__name__.upper(),"source_line":frame.lineno,"reason":reason,"released_events":0,"api_requests":0})
