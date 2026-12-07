#!/usr/bin/env python3
"""Reconcile residual blocked universe to original immutable evidence."""
from collections import Counter
from pathlib import Path
import json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener.technical_research import sha256,write_new
from value_screener.bt05_actions import provider_document
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def main():
    p=Path("/var/lib/ashare-generic-research-work/issue-6810957512/output/action-inventory.json")
    q=Path("/var/lib/ashare-generic-research-work/issue-6811345358/output/implementation-reconciliation.json")
    overlay=Path("/var/lib/ashare-generic-research-work/issue-6838783987/output/rounding-candidates.json")
    need(sha256(p)=="c8a15769ac2cb8ff22c9e6fbf15536692efa04736a3f208bd3b423affabb231c","inventory")
    need(sha256(q)=="ff810ca9602e3e6b026140c844ab69eebef6a231c7ac8acb8db232cefdd785fa","detail")
    h="fcc2d28ea29cfcbf3428fc9cddd176db8b335e2054555defa12152c94356a19f"
    doc=provider_document(overlay,h);inv=read(p);rec=read(q)
    blocked={r["code"]+"_"+r["ex"].replace("-",""):r for r in doc["events"] if r["kind"]=="blocked"}
    need(len(blocked)==178 and blocked.keys()<=inv.keys(),"residual scope")
    c=Counter();years=Counter();priorities=Counter();details={};focus={}
    for k,r in blocked.items():
        it=inv[k];need(r["id"]==it["candidate_id"],"residual identity")
        rr=rec.get(k)
        category=rr["classification"] if rr else it["classification"]
        c[category]+=1;years[r["ex"][:4]]+=1
        priority=("DOCUMENTED_GAP_OR_RIGHTS" if it["gap_sessions"] else "REVIEW_NULL_CASH_TERMS" if "NULL_CASH" in category else
                  "REVIEW_PROVIDER_FACTOR_OR_TERMS" if "MISMATCH" in category or "ONE_TICK" in category or "FACTOR_CHANGE" in category else "REVIEW_SOURCE_DISCLOSURE")
        priorities[priority]+=1
        details[k]={"category":category,"priority":priority,"inventory":it,"implementation":rr}
        if r["code"] in ("603990.SH","000717.SZ","000088.SZ","601015.SH"):
            focus[k]={"category":category,"priority":priority,"factor_ratio":it["factor_ratio"],"gap_sessions":it["gap_sessions"]}
    need(sum(c.values())==178,"classification coverage")
    out=OUT/"residual-action-evidence.json";write_new(out,details)
    write_new(OUT/"report.json",{"status":"RESIDUAL_ACTION_INVENTORY_NOT_CERTIFIED","formal_backtest_ready":False,
        "blocked_events":len(blocked),"unique_securities":len({r["code"] for r in blocked.values()}),
        "classification":dict(c),"by_year":dict(years),"review_priority":dict(priorities),"focus_events":focus,
        "detail_sha256":sha256(out),"automatic_release":False})
if __name__=="__main__":main()
