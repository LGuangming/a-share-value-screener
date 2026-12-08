#!/usr/bin/env python3
"""Prepare full 2026 announcement-window coverage evidence, not collection.
Extend the immutable #224 target plan without modifying it or the live collector.
"""
from collections import Counter,defaultdict
from datetime import date
from calendar import monthrange
from pathlib import Path
import gzip,json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener.technical_research import sha256,write_new
from value_screener.bt05_dividend_capture import identity
ROOT=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-namechange-v1"
PLAN=Path("/var/lib/ashare-generic-research-work/issue-6861834178/output/bounded-namechange-requests.json")
PH="9ea815d1ef7dda3f826ff0deef1e66836d3b4f5c9e96e96b3a15c1aa129ea833"
MH="45e5166003991ee5e134297430b9a1d248154c28f1f7f56af55a5c657a5fd52d"
FIELDS=("ts_code","name","start_date","end_date","ann_date","change_reason")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def main():
    need(sha256(PLAN)==PH,"original plan identity")
    old=read(PLAN);need(old["schema"]=="oos-namechange-bounded-requests-v1" and old["request_count"]==42 and old["fields"]==",".join(FIELDS) and old["formal_backtest_ready"] is False,"original plan scope")
    need(old["requests"][:2]==[
        {"id":"ann-202611","params":{"start_date":"20261101","end_date":"20261130"},"purpose":"OVERLAP_PREFLIGHT"},
        {"id":"ann-202612","params":{"start_date":"20261201","end_date":"20261204"},"purpose":"RECENT_ANNOUNCEMENTS"}],"existing windows")
    mp=ROOT/"snapshot-manifest.json"
    need(sha256(mp)==MH and not os.access(ROOT,os.W_OK),"snapshot identity")
    m=read(mp);need(m["schema"]=="ashare-namechange-snapshot-v1" and m["codes"]==5679 and m["batches"]==284,"snapshot scope")
    files={}
    for r in m["files"]:
        p=ROOT/r["path"]
        need(p.resolve()==p.absolute() and p.is_relative_to(ROOT) and not os.access(p,os.W_OK) and sha256(p)==r["sha256"] and r["path"] not in files,"file identity")
        files[r["path"]]=p
    need(len(files)==568,"snapshot files")
    anchors=defaultdict(set);codes=defaultdict(set);counts=Counter();seen=set();all_rows=0
    for rel,p in sorted(files.items()):
        if not rel.endswith(".json.gz"):continue
        meta=read(files[rel+".manifest.json"])
        need(meta["sha256"]==sha256(p) and meta["bytes"]==p.stat().st_size,"original receipt")
        with gzip.open(p,"rt") as f:batch=json.load(f)
        need([x["ts_code"] for x in batch]==meta["codes"],"batch grain")
        for item in batch:
            c=item["ts_code"];need(c not in seen,"duplicate code");seen.add(c)
            for r in item["namechange"]:
                need(r["ts_code"]==c,"row code");all_rows+=1
                a=str(r.get("ann_date") or "").replace("-","")
                if not a.startswith("2026"):continue
                need(len(a)==8 and a.isdigit() and all(k in r for k in FIELDS),"anchor fields")
                d=date(int(a[:4]),int(a[4:6]),int(a[6:]))
                need(d<=date(2026,12,4),"announcement outside holdout scope")
                key=a[:6];anchors[key].add(identity({k:r[k] for k in FIELDS}));codes[key].add(c);counts[key]+=1
    need(len(seen)==5679 and all_rows==13688 and sum(counts.values())==343,"snapshot row totals")
    need(anchors["202611"]==set(old["overlap_anchor_sha256s"]),"November anchor reconciliation")
    windows=[];month_stats={}
    for month in range(1,13):
        key=f"2026{month:02d}";end=4 if month==12 else monthrange(2026,month)[1]
        params={"start_date":key+"01","end_date":key+f"{end:02d}"}
        windows.append({"id":"ann-"+key,"params":params,
            "reuse_original_plan":month>=11,"known_anchor_sha256s":sorted(anchors[key]),
            "known_rows":counts[key],"known_codes":len(codes[key]),"known_unique_rows":len(anchors[key])})
        month_stats[key]={"known_rows":counts[key],"known_codes":len(codes[key]),"unique_anchors":len(anchors[key]),"reuse_existing_request":month>=11}
    need(sha256(PLAN)==PH and sha256(mp)==MH,"source drift")
    doc={"schema":"oos-namechange-annual-window-plan-v1","source_plan_sha256":PH,"source_snapshot_sha256":MH,
         "fields":",".join(FIELDS),"windows":windows,"new_requests":10,"reused_requests":2,
         "planned_target_history_requests":40,"planned_dividend_requests":23,
         "base_total_requests":75,"budget_limit_assumed":100,"nominal_remaining_requests":25,
         "provider_complete":False,"capture_time_certified":False,"formal_backtest_ready":False,
         "acceptance":["exact_announcement_dates_in_window","reject_response_at_conservative_cap_1000","retain_provider_rows_and_capture_timestamp","require_all_known_anchors_or_explicit_review","empty_window_is_evidence_not_completeness"],
         "limitations":["historical_batch_capture_timestamp_unknown","earlier_announcement_revisions_may_be_missing","provider_permissions_and_window_semantics_unverified","no_claim_of_complete_ST_history","no_online_request"]}
    p=OUT/"annual-namechange-window-plan.json";write_new(p,doc)
    write_new(OUT/"report.json",{"status":"OOS_ANNUAL_NAMECHANGE_WINDOW_PLAN_NOT_CERTIFIED","formal_backtest_ready":False,
        "api_requests":0,"historical_snapshot_rows":all_rows,"known_2026_announcements":sum(counts.values()),
        "known_unique_anchors":sum(map(len,anchors.values())),"announcement_windows":12,"additional_windows":10,
        "reused_windows":2,"target_histories":40,"remaining_dividend_sessions":23,"base_requests":75,"nominal_budget_remaining":25,
        "capture_time_certified":False,"provider_complete":False,"month_stats":month_stats,"annual_plan_sha256":sha256(p)})
if __name__=="__main__":main()
