#!/usr/bin/env python3
"""Build candidate-only OOS action ledgers under explicit fixed tax scenarios."""
from collections import Counter
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from math import isclose
import json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_dividend_capture as cap
from value_screener.bt05_actions import Actions,provider_document
from value_screener.technical_research import sha256,write_new
REFS={"294":[6915639679,"5caaff5963570ca1c99d9544e4d5c63dff31d6ff32771ef07d9059ff9ef1b303"],"297":[6915866178,"048cb4f9adcc80751f9cd2dc6b6fb4773a6ae5f1693e2f2d5e5531c6acfae384"],"299":[6917227289,"769f7a8e4c82d5a4578c1cf33f00502c279b1aa2d6a5f0c77db12889eecb9960"]}
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def source(n,name):
    i,h=REFS[str(n)];p=Path(f"/var/lib/ashare-generic-research-work/issue-{i}/output")/name
    need(sha256(p)==h,"source hash mismatch")
    return p,read(p)
def main():
    p,full=source(294,"full-dividend-reconciliation.json")
    q,res=source(297,"full-dividend-residual-evidence.json")
    z,rounding=source(299,"gap-and-rounding-evidence.json")
    need(len(full["events"])==2901 and len(res)==156 and len(rounding["rounding"])==16 and full["gross_only"] is True,"input scope")
    cal=SRC/"backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json"
    need(sha256(cal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","calendar hash")
    days=[date(2025,12,31)]+[date.fromisoformat(x) for x in read(cal)["sessions"]]
    need(len(days)==224 and days==sorted(set(days)),"calendar scope")
    prev={d:p for p,d in zip(days,days[1:])}
    candidates={};repaired={};rejected={};counts=Counter()
    for k,e in sorted(full["events"].items()):
        a=e["candidate"];c=a["code"];d=date.fromisoformat(a["ex"])
        need(k==c+"_"+d.strftime("%Y%m%d") and d in prev,"event grain")
        cls=e["category"];counts[cls]+=1
        if cls=="EXPLICIT_TERMS_RECONCILED_NOT_RELEASED":
            need(k not in res and not a.get("field_assumptions"),"explicit scope")
            candidates[k]=dict(a);continue
        need(k in res and res[k]["candidate"]==a,"residual identity")
        v=rounding["rounding"].get(k)
        if v is None or v["classification"]!="SUBTICK_CASH_CANDIDATE":
            continue
        r=res[k]["selected_raw_row"]
        need(cls=="BLOCKED" and a["reason"]=="factor_ratio_not_reconciled" and not e["factor_change"],"repair scope")
        need(r is not None and cap.identity(r)==v["raw_row_sha256"],"selected row identity")
        gross=r["cash_div_tax"];shares=r["stk_div"];close=v["prior_close"];before=v["factor_before"];after=v["factor_after"]
        record=cap.parse_day(r["record_date"]);pay=cap.parse_day(r["pay_date"]);imp=cap.parse_day(r["imp_ann_date"])
        price=(Decimal(str(close))-Decimal(str(gross))).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
        if not (type(gross) in (float,int) and 0<gross<=.005 and gross==v["gross_cash_per_share"] and shares==0 and v["share_rate"]==0 and before==after and close>gross and price==Decimal(str(close)) and record==prev[d] and v["prior_date"]==record.isoformat() and pay is not None and pay>=d and imp is not None and imp<=record and all(r[f] in (None,0) for f in ("stk_bo_rate","stk_co_rate")) and cap.parse_day(r["ex_date"])==d and r["ts_code"]==c):
            rejected[k]="STRICT_TERMS_OR_TIMING_NOT_MET";continue
        repaired[k]=dict(code=c,ex=d.isoformat(),kind="cash_only",record=record.isoformat(),pay=pay.isoformat(),
            shares_tradable_on=None,cash_per_old_share_gross=gross,cash_per_old_share_net=gross,share_multiplier=1.0,
            factor_before=before,factor_after=after,factor_ratio_expected=close/(close-gross),factor_ratio_observed=1.,
            source_ref=a["source_ref"],raw_row_sha256=cap.identity(r),original_blocked_id=cap.identity(a),
            zero_factor_evidence_sha256=sha256(z),prior_close=close,repair_policy="explicit_subcent_cash_unchanged_factor_not_certified")
    need(counts=={"EXPLICIT_TERMS_RECONCILED_NOT_RELEASED":2745,"CONDITIONAL_FIELDS_NOT_RELEASED":115,"BLOCKED":41},"classification")
    need(len(repaired)+len(rejected)==14,"repair coverage")
    results={}
    for label,tax in (("gross",0.),("fixed_tax20",.2)):
        events=[]
        for k,e in sorted(full["events"].items()):
            a=e["candidate"]
            if k in candidates or k in repaired:
                row=dict(candidates[k] if k in candidates else repaired[k])
                row["cash_per_old_share_net"]=row["cash_per_old_share_gross"]*(1-tax)
            else:
                row={"code":a["code"],"ex":a["ex"],"kind":"blocked","source_ref":a["source_ref"],"reason":a.get("reason","conditional_fields_not_reviewed")}
            row["id"]=cap.identity(row);events.append(row)
        supported=len(candidates)+len(repaired)
        doc={"status":"DIVIDEND_CANDIDATES_NOT_REVIEWED","formal_backtest_ready":False,
            "from":days[1].isoformat(),"through":days[-1].isoformat(),"warmup":days[0].isoformat(),
            "calendar_sha256":sha256(cal),"withholding_assumption":tax,"counts":{"candidate":supported,"blocked":len(events)-supported},
            "events":events,"source_reconciliation_sha256":sha256(p),"source_residual_sha256":sha256(q),"source_rounding_sha256":sha256(z),
            "limitations":["fixed_tax_sensitivity_not_actual_tax","not_operator_reviewed","unresolved_events_blocked","no_ST_release","no_portfolio_execution"]}
        dest=OUT/f"oos-action-candidates-{label}.json";write_new(dest,doc);h=sha256(dest)
        provider_document(dest,h)
        actions,actual=Actions.load(dest,days,days[1],days[-1],h)
        need(actual==h and sum(map(len,actions.by_ex.values()))==supported and sum(map(len,actions.blocked.values()))==len(events)-supported,"loader scope")
        results[label]={"candidate_sha256":h,"fixed_withholding":tax,"candidate_events":supported,"blocked_events":len(events)-supported,"loader_validated":True}
    write_new(OUT/"repair-diagnostic.json",{"candidates":repaired,"rejections":rejected})
    write_new(OUT/"report.json",{"status":"OOS_ACTION_CANDIDATE_LEDGERS_NOT_REVIEWED","formal_backtest_ready":False,"explicit_candidates":len(candidates),
        "subtick_candidates":len(repaired),"subtick_rejected":len(rejected),"rejections":rejected,"scenario":results,"conditional_events_blocked":115,
        "operator_reviewed":False,"released_events":0,"portfolio_executed":False,"api_requests":0})
if __name__=="__main__":
    try:main()
    except Exception as e:
        import traceback
        traceback.print_exc()
        write_new(OUT/"report.json",{"status":"OOS_ACTION_CANDIDATE_LEDGER_BLOCKED","formal_backtest_ready":False,"exception":type(e).__name__.upper(),"source_line":traceback.extract_tb(e.__traceback__)[-1].lineno,"released_events":0,"api_requests":0})
