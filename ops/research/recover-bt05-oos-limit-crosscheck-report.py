#!/usr/bin/env python3
"""Recover the finished OOS limit cross-check from a rejected report envelope.
Revalidate existing report/detail/plan and shorten nested keys; no recomputation.
"""
from collections import Counter
from pathlib import Path
import json,os,re,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener.technical_research import sha256,write_new
BASE=Path("/var/lib/ashare-generic-research-work/issue-6861522535/output")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):
    need(p.is_file() and p.resolve()==p.absolute(),"original artifact missing or symlink")
    return json.loads(p.read_text())
def main():
    rp=BASE/"report.json";dp=BASE/"namechange-limit-crosscheck.json";pp=BASE/"namechange-refresh-plan.json"
    rh=sha256(rp);r=read(rp);d=read(dp);p=read(pp)
    need(r["status"]=="OOS_NAMECHANGE_LIMIT_CROSSCHECK_NOT_CERTIFIED" and r["formal_backtest_ready"] is False,"source scope")
    need(sha256(dp)==r["detail_sha256"] and sha256(pp)==r["refresh_plan_sha256"],"artifact identity")
    need(len(d["daily"])==223 and sum(sum(x.values()) for x in d["daily"].values())==710764,"daily scope")
    counts=Counter()
    for x in d["daily"].values():counts.update(x)
    need(dict(counts)==r["classification"] and dict(d["post_publish"])==r["post_publish_rows"],"classification totals")
    need(len(d["review"])==r["limit_review_rows"] and len({k.split("_")[0] for k in d["review"]})==r["limit_review_codes"],"review scope")
    need(p["schema"]=="oos-namechange-refresh-plan-v1" and len(p["target_codes"])==39 and len(p["missing_codes"])==23 and len(set(p["target_codes"]))==39 and set(p["missing_codes"])<=set(p["target_codes"]),"refresh scope")
    need(set(p["limit_review_codes"])=={k.split("_")[0] for k in d["review"]},"review-code reconciliation")
    need(p["provider_preflight_required"] is True and p["capture_time_certified"] is False and r["st_certified_rows"]==0,"certification boundary")
    nested={};invalid_keys=[]
    for k,v in sorted(counts.items()):
        period,state,band=k.split(".")
        nested.setdefault(period,{}).setdefault(state,{})[band]=v
        if len(k)>64:invalid_keys.append(k)
    # Keep full detail local. Export only a compact count summary and hash-bound plan.
    review_reasons=Counter(v["reason"] for v in d["review"].values())
    union=set(p["target_codes"])|set(p["limit_review_codes"])
    need(sha256(rp)==rh and sha256(dp)==r["detail_sha256"] and sha256(pp)==r["refresh_plan_sha256"],"source changed")
    result={"status":"OOS_LIMIT_CROSSCHECK_REPORT_RECOVERED_NOT_CERTIFIED","formal_backtest_ready":False,
        "source_issue_id":6861522535,"original_report_sha256":rh,"detail_sha256":r["detail_sha256"],
        "refresh_plan_sha256":r["refresh_plan_sha256"],"mainboard_rows":710764,"sessions":223,
        "classification":nested,"post_publish_rows":r["post_publish_rows"],"review_reasons":dict(review_reasons),
        "unresolved_codes":39,"missing_codes":23,"limit_review_rows":r["limit_review_rows"],"limit_review_codes":r["limit_review_codes"],
        "combined_review_codes":len(union),"original_overlong_key_count":len(invalid_keys),
        "original_max_key_length":max(map(len,counts),default=0),"st_certified_rows":0,"api_requests":0,"source_modified":False}
    write_new(OUT/"report.json",result)
if __name__=="__main__":main()
