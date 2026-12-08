#!/usr/bin/env python3
"""Freeze bounded namechange requests and overlap anchors, with zero API calls."""
from pathlib import Path
from collections import Counter
import gzip,json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener.technical_research import sha256,write_new
from value_screener.bt05_dividend_capture import identity
BASE=Path("/var/lib/ashare-generic-research-work/issue-6861522535/output")
ROOT=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-namechange-v1"
FIELDS=("ts_code","name","start_date","end_date","ann_date","change_reason")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def main():
    p=BASE/"namechange-refresh-plan.json";h="dd1aa011cc0c22e79b6669bc437ff1510bb451f00f43239e9693439afb8ff63d"
    need(sha256(p)==h,"plan identity");plan=read(p)
    codes=sorted(set(plan["target_codes"])|set(plan["limit_review_codes"]))
    need(len(codes)==40 and len(plan["missing_codes"])==23 and len(plan["limit_review_codes"])==1,"target scope")
    mp=ROOT/"snapshot-manifest.json";mh="45e5166003991ee5e134297430b9a1d248154c28f1f7f56af55a5c657a5fd52d"
    need(sha256(mp)==mh,"name snapshot")
    snap=read(mp);anchors=set();by_code=Counter()
    for f in snap["files"]:
        if not f["path"].endswith(".json.gz"):continue
        q=ROOT/f["path"];need(q.resolve()==q.absolute() and q.is_relative_to(ROOT) and sha256(q)==f["sha256"],"raw batch")
        with gzip.open(q,"rt") as fp:rows=json.load(fp)
        for obj in rows:
            for r in obj["namechange"]:
                a=str(r.get("ann_date") or "").replace("-","")
                if "20261101"<=a<="20261123":
                    need(all(k in r for k in FIELDS),"anchor field")
                    anchors.add(identity({k:r[k] for k in FIELDS}));by_code[obj["ts_code"]]+=1
    need(anchors,"overlap preflight requires nonempty known rows")
    requests=[{"id":"ann-202611","params":{"start_date":"20261101","end_date":"20261130"},"purpose":"OVERLAP_PREFLIGHT"},
              {"id":"ann-202612","params":{"start_date":"20261201","end_date":"20261204"},"purpose":"RECENT_ANNOUNCEMENTS"}]
    requests.extend({"id":c,"params":{"ts_code":c},"purpose":"TARGET_HISTORY"} for c in codes)
    doc={"schema":"oos-namechange-bounded-requests-v1","source_plan_sha256":h,"source_snapshot_sha256":mh,
        "fields":",".join(FIELDS),"requests":requests,"overlap_anchor_sha256s":sorted(anchors),"overlap_anchor_rows":len(anchors),
        "request_count":42,"provider_complete":False,"formal_backtest_ready":False}
    out=OUT/"bounded-namechange-requests.json";write_new(out,doc)
    write_new(OUT/"report.json",{"status":"OOS_NAMECHANGE_REQUESTS_PREPARED_NOT_CERTIFIED","formal_backtest_ready":False,
        "target_codes":40,"missing_codes":23,"announcement_requests":2,"planned_requests":42,
        "overlap_anchor_rows":len(anchors),"overlap_anchor_codes":len(by_code),
        "limit_review_code_keys":{c:True for c in plan["limit_review_codes"]},"request_plan_sha256":sha256(out),
        "api_requests":0,"provider_complete":False})
if __name__=="__main__":main()
