"""P3B: prepare a new financial base after separately approved source additions.

Publishes only immutable raw evidence and a verified local FIN20 archive.
Builds FIN21/H/H2-H3/FIN24-A and a proposed configuration; never changes
the production display pointer or scheduler configuration.
"""
import argparse
import json
import os
from pathlib import Path
from datetime import date
try:
    from . import fin24_production_scheduled as scheduled
    from . import fin24_finance_refresh as rebuild
    from . import fin20_archive as archive
    from . import fin21_latest as latest
    from . import fin21_website_reconcile as website
    from . import fin21_followup as followup
    from . import fin24_financial_reader as reader
except ImportError:
    import fin24_production_scheduled as scheduled
    import fin24_finance_refresh as rebuild
    import fin20_archive as archive
    import fin21_latest as latest
    import fin21_website_reconcile as website
    import fin21_followup as followup
    import fin24_financial_reader as reader

p3=scheduled.daily.p3
s=p3.s
capture=p3.capture

def digest(path):return s.sha(path.read_bytes())

def gate(report):
    stats=report["status_counts"]
    s.require(not any(stats.get(k,0) for k in
        ("value_difference","website_ambiguous_latest","website_only_code")),
        "new base requires reconciliation review")

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--asof",required=True)
    p.add_argument("--capture-work",type=Path)
    p.add_argument("--sealed-sha")
    p.add_argument("--readiness-sha")
    p.add_argument("--execute",action="store_true",required=True)
    x=p.parse_args()
    s.require(os.geteuid()==0 and x.output.is_absolute() and x.output.resolve()==x.output,"private operator output")
    s.require(bool(x.capture_work)==bool(x.sealed_sha) and bool(x.sealed_sha)!=bool(x.readiness_sha),
              "approve a sealed capture or an append-only readiness receipt")
    cfg=scheduled.load_config(x.config)
    raw=cfg["raw"];root=raw.parent.parent
    s.iso(x.asof)
    s.require(x.asof<=capture.today().isoformat(),"future cutoff")
    with p3.pipeline_lock(),capture.archive_lock(root,"pipeline"):
        before=p3.current()
        scheduled.daily.route(before,capture.today().isoformat())
        s.require(before["active_asof"]<x.asof and before["scan_day"]<=x.asof,"cutoff or scan mismatch")
        x.output.mkdir(parents=True,exist_ok=False)
        if x.capture_work:
            doc=s.decode(s.pinned(x.capture_work/"sealed/commit.json",x.sealed_sha))
            s.require(doc["capture_date"]==x.asof and doc["plan"]["config"]["since"]==before["active_asof"],
                      "sealed capture window mismatch")
            capture.publish(root,x.capture_work,x.sealed_sha)
        r=p3.readiness.inspect(cfg["snapshot"],cfg["snapshot_sha"],cfg["weekend"],raw,x.asof)
        receipt=x.output/"readiness.json"
        receipt.write_text(json.dumps(r,indent=2)+"\n")
        sha=digest(receipt)
        if x.readiness_sha:
            s.require(sha==x.readiness_sha,"approved readiness changed")
        report=rebuild.build(cfg["snapshot"],cfg["snapshot_sha"],cfg["weekend"],raw,
                             x.asof,receipt,sha,x.output/"build")
        fin20_sha=report["fin20_sha256"]
        fin20=raw.parent/"financial_snapshots"/("snapshot="+x.asof+"-"+fin20_sha[:16])
        archive.publish(Path(report["fin20"]),raw,Path(report["restored"]),root,fin20_sha)
        base=x.output/"fin21"
        latest.build(fin20,raw,fin20_sha,base,before["scan_day"])
        source_sha=digest(base/"manifest.json")
        export=x.output/"website.csv"
        export.write_text(p3.db((Path(__file__).with_name("fin21_website_export.sql")).read_text())+"\n")
        h=x.output/"reconciliation"
        review=website.reconcile(base,source_sha,export,digest(export),h)
        gate(review)
        h_sha=digest(h/"report.json")
        diag=x.output/"diagnostics"
        followup.build(base,source_sha,h,h_sha,diag)
        projection=x.output/"reader"
        reader.build(base,source_sha,projection)
        next_cfg={"schema":"fin24-production-daily-config-v1",
                  "snapshot":str(fin20),"snapshot_sha":fin20_sha,"weekend":str(cfg["weekend"]),
                  "raw":str(raw),"base":str(base),"source_sha":source_sha,
                  "reader":str(projection),"financial_sha":digest(projection/"financial.json"),
                  "diagnostics":str(diag),"diagnostics_sha":digest(diag/"report.json"),"h_sha":h_sha}
        s.prepare(projection,next_cfg["financial_sha"],source_sha,diag,next_cfg["diagnostics_sha"],h_sha)
        s.require(p3.current()==before,"production state changed during financial preparation")
        scheduled.write(x.output/"proposed-config.json",next_cfg)
        result={"status":"FINANCIAL_BASE_PREPARED_REVIEW_REQUIRED","financial_cutoff":x.asof,
                "market_date":before["scan_day"],"expected_current":before["pointer"],
                "proposed_config_sha256":digest(x.output/"proposed-config.json"),
                "reconciliation_counts":review["status_counts"],"production_pointer_changed":False,
                "financial_freshness_certified":False,"pit_certified":False}
        scheduled.write(x.output/"report.json",result)
        print(json.dumps(result,indent=2))

if __name__=="__main__":
    main()
