#!/usr/bin/env python3
"""Inspect all archived dividend receipts inside residual suspension windows, without imputing settlement."""
from collections import Counter
from pathlib import Path
from datetime import date
from math import isfinite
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
def parse(n):
    s=str(n);return date(int(s[:4]),int(s[4:6]),int(s[6:]))
def main():
    p=Path("/var/lib/ashare-generic-research-work/issue-6839080159/output/residual-action-evidence.json")
    need(sha256(p)=="a6e30970f39800b354681826fd0be1948298b73fcbde908b8c6b842e399b2975","residual evidence identity")
    data=read(p)
    orig=WORK/"settlement-v5/dividend-candidates.json"
    need(sha256(orig)=="805095cb6ba39b8167c9f914e6cc2f0f4d11f6f743a8cd5dc3e28430f24da8ee","original identity")
    doc=read(orig);cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==doc["calendar_sha256"],"calendar")
    sessions=bt04.read_calendar(cal,date.fromisoformat(doc["warmup"]),date.fromisoformat(doc["through"]))
    ix={d:i for i,d in enumerate(sessions)}
    divrefs={r["day"]:r for r in doc["dividend_inputs"]}
    raw=Path("/var/lib/ashare-collection-work/dividend")
    cache={};summary=Counter();details={};focus={};gaps=Counter()
    for k,info in data.items():
        if info["priority"]!="DOCUMENTED_GAP_OR_RIGHTS":continue
        it=info["inventory"];d=parse(it["event_date"]);prev=parse(it["last_trade_date"])
        need(prev<d and ix[d]-ix[prev]-1==it["gap_sessions"],"gap interval")
        code=k.split("_")[0];window=sessions[ix[prev]+1:ix[d]+1]
        gaps["total_gap_sessions"]+=len(window)-1
        events=[];missing=0;nonimpl=0;conflict=0;equivalent=0;internal=0;resume=0
        for day in window:
            h=divrefs.get(day.isoformat())
            if h is None:missing+=1;continue
            if day not in cache:
                result=cap.receipt(raw,day)
                need(result is not None,"missing frozen receipt")
                m,rows=result
                need(m["sha256"]==h["data"] and sha256(cap.folder(raw,day)/"manifest.json")==h["receipt"],"dividend identity")
                by={}
                for row in rows:by.setdefault(row["ts_code"],[]).append(row)
                cache[day]=by
            rows=cache[day].get(code,[])
            if not rows:continue
            impl=[r for r in rows if r["div_proc"]=="实施"]
            nonimpl+=len(rows)-len(impl)
            if not impl:continue
            row,hashes=rec.equivalent_implementation(rows)
            internal+=int(day<d);resume+=int(day==d)
            conflict+=int(row is None);equivalent+=int(row is not None)
            events.append({"ex":day.isoformat(),"hashes":hashes,"row":row})
        if missing:category="INCOMPLETE_WINDOW"
        elif conflict:category="CONFLICTING_IMPLEMENTATION_WITHIN_WINDOW"
        elif internal and resume:category="MULTIPLE_EVENT_DATES_IN_WINDOW"
        elif internal:category="IMPLEMENTATION_BEFORE_RESUMPTION"
        elif resume:category="IMPLEMENTATION_ON_RESUME_OR_EVENT_DAY"
        elif nonimpl:category="NO_IMPLEMENTED_TERMS_NONIMPLEMENTED_ROWS"
        else:category="NO_DIVIDEND_ROWS_IN_ENTIRE_WINDOW"
        summary[category]+=1
        row={"classification":category,"gap_sessions":it["gap_sessions"],"verified_window_sessions":len(window)-missing,
            "missing_capture_sessions":missing,"internal_implementation_dates":internal,"event_day_implementation_dates":resume,
            "equivalent_dates":equivalent,"conflicting_dates":conflict,"nonimplemented_rows":nonimpl,
            "all_gap_sessions_suspended":it["all_gap_sessions_suspended"],"original_candidate_id":it["candidate_id"],"events":events}
        details[k]=row
        if code in ("000088.SZ","601015.SH"):
            focus[k]={n:v for n,v in row.items() if n not in ("events","original_candidate_id")}
    need(len(details)==101 and sum(summary.values())==101,"scope")
    p=OUT/"gap-window-evidence.json";write_new(p,details)
    write_new(OUT/"report.json",{"status":"GAP_WINDOW_EVIDENCE_NOT_CERTIFIED","formal_backtest_ready":False,
        "events_reviewed":101,"classification":dict(summary),"unique_archive_sessions_verified":len(cache),
        "gap_sessions_sum":gaps["total_gap_sessions"],"focus":focus,"detail_sha256":sha256(p),
        "automatic_release":False,"source_modified":False})
if __name__=="__main__":main()
