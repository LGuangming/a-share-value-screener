"""FIN24-D10: build a review-only next-session bundle from pinned inputs.

No production connection, collection, publication, or automatic approval.
Requires a newer, separately verified FIN20 cutoff and same-day legacy evidence.
"""
import argparse
from datetime import date
import json
from pathlib import Path
try:
    from . import fin21_latest as latest
    from . import fin21_website_reconcile as h
    from . import fin21_followup as followup
    from . import fin24_financial_reader as reader
    from . import fin24_postgres_sync as s
except ImportError:
    import fin21_latest as latest
    import fin21_website_reconcile as h
    import fin21_followup as followup
    import fin24_financial_reader as reader
    import fin24_postgres_sync as s

def validate_dates(asof, target, previous, scan):
    dates=[date.fromisoformat(s.iso(x)) for x in (asof,target,previous,scan)]
    cutoff,day,old,legacy=dates
    s.require(old<day<=cutoff,"new committed day must follow active day and not exceed financial cutoff")
    s.require(day==legacy,"legacy scan date mismatch")

def run(a):
    s.require(s.SHA.fullmatch(a.expected_current),"pinned active snapshot required")
    snapshot=a.snapshot.resolve()
    raw=a.raw.resolve()
    out=a.output.resolve()
    s.require(not out.exists() and not out.is_relative_to(raw) and not out.is_relative_to(snapshot)
        and not raw.is_relative_to(out) and not snapshot.is_relative_to(out),"unsafe output")
    fin20=s.decode(s.pinned(snapshot/"manifest.json",a.snapshot_sha))
    capture=s.decode(s.pinned(a.capture_metadata,a.capture_sha))
    s.require(capture.get("schema")=="fin24-d-legacy-v1","invalid legacy capture identity")
    s.require(capture.get("website_export_sha256")==a.website_sha,"website export not bound to capture metadata")
    validate_dates(fin20["asof"],a.market_day,a.previous_market_day,capture["scan_date"])
    s.pinned(a.website,a.website_sha)
    observations=h.read_website(a.website)
    s.require(any(f=="close_cny" and d==a.market_day and n==1 and v is not None
        for (_,f),(d,v,n) in observations.items()),"no aligned market evidence")
    out.mkdir(parents=True,exist_ok=False)
    latest.build(snapshot,raw,a.snapshot_sha,out/"latest",a.market_day)
    fsha=s.sha((out/"latest/manifest.json").read_bytes())
    result=h.reconcile(out/"latest",fsha,a.website,a.website_sha,out/"review")
    hsha=s.sha((out/"review/report.json").read_bytes())
    followup.build(out/"latest",fsha,out/"review",hsha,out/"diagnostics")
    dsha=s.sha((out/"diagnostics/report.json").read_bytes())
    m=reader.build(out/"latest",fsha,out/"reader")
    rsha=m["files"]["financial.json"]["sha256"]
    meta,rows=s.prepare(out/"reader",rsha,fsha,out/"diagnostics",dsha,hsha)
    s.require(meta["market_date"]==a.market_day and meta["snapshot_id"]!=a.expected_current,"unexpected new identity")
    counts=result["status_counts"]
    blocked=sum(counts.get(k,0) for k in ("value_difference","website_ambiguous_latest","website_only_code"))
    descriptor={"schema":"fin24-d-update-v1","reader":str(out/"reader"),"diagnostics":str(out/"diagnostics"),
        "financial_sha":rsha,"source_sha":fsha,"diagnostics_sha":dsha,"h_sha":hsha,
        "expected_current":a.expected_current,"activate_shadow":False}
    (out/"proposed-update.json").write_text(json.dumps(descriptor,indent=2)+"\n")
    report={"status":"REVIEW_REQUIRED" if blocked else "READY_FOR_REVIEW","snapshot":meta,"codes":len(rows),
        "previous_market_day":a.previous_market_day,"legacy_scan_date":capture["scan_date"],
        "legacy_capture_metadata_sha":a.capture_sha,"website_sha":a.website_sha,"reconciliation_counts":counts,
        "blocking_cells":blocked,"proposed_descriptor_sha":s.sha((out/"proposed-update.json").read_bytes()),
        "approval_created":False,"production_published":False}
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("snapshot","raw","website","capture-metadata","output"):p.add_argument("--"+k,type=Path,required=True)
    for k in ("snapshot-sha","website-sha","capture-sha","market-day","previous-market-day","expected-current"):
        p.add_argument("--"+k,required=True)
    a=p.parse_args()
    print(json.dumps(run(a),indent=2))
if __name__=="__main__":main()
