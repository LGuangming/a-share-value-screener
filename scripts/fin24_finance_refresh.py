"""FIN24-D10C: refresh finance only when independently approved source additions exist.

This is source-level incremental routing, not row-level metric recalculation.
A changed input set triggers the established full FIN19/V6/V7/FIN20 build
and restore in a new private work directory. No source writes or publication.
"""
import argparse
from datetime import date,datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo
try:
    from . import fin24_daily_readiness as readiness
    from . import fin24_daily_capture_contract as capture
    from . import fin19_standardize as ledger
    from . import fin19_metrics as metrics
    from . import fin19_quality as quality
    from . import fin20_archive as archive
    from . import fin24_postgres_sync as s
except ImportError:
    import fin24_daily_readiness as readiness
    import fin24_daily_capture_contract as capture
    import fin19_standardize as ledger
    import fin19_metrics as metrics
    import fin19_quality as quality
    import fin20_archive as archive
    import fin24_postgres_sync as s

def validate_additions(report,raw):
    s.require(report["decision"]=="NEW_RAW_FILES_REVIEW","no eligible append-only source change")
    additions=report["old_raw_delta"]["added"]
    s.require(bool(additions),"no added sources")
    day=date.fromisoformat(s.iso(report["target_market_day"]))
    cutoff=date.fromisoformat(s.iso(report["financial_cutoff"]))
    s.require(day>cutoff,"target financial cutoff must advance")
    legacy={x for x in additions if x.startswith("financial/")}
    daily=set(additions)-legacy
    s.require(all(x.startswith(capture.ROOT+"/") for x in daily),
        "new disclosure or unknown source requires separate evidence review")
    markers=sorted(x for x in legacy if x.endswith(".manifest.json"))
    payloads={x for x in legacy if x.endswith(".jsonl.gz")}
    s.require(len(markers)+len(payloads)==len(legacy) and
        {x.removesuffix(".manifest.json") for x in markers}=={x.removesuffix(".jsonl.gz") for x in payloads},
        "incomplete added financial pairs")
    for rel in markers:
        m=s.decode(archive.safe(raw,rel).read_bytes())
        timestamp=datetime.fromisoformat(m["captured_at_utc"])
        s.require(timestamp.tzinfo is not None and timestamp.astimezone(ZoneInfo("Asia/Shanghai")).date()==day,
            "new financial source not captured on target day")
        s.require(timestamp<=datetime.now(ZoneInfo("UTC")),"future capture timestamp")
    consumed=set()
    for rel in sorted(x for x in daily if x.endswith("/commit.json")):
        path=archive.safe(raw,rel)
        doc=s.decode(path.read_bytes())
        relative=capture.validate_commit(path,doc)
        s.require(path.parent==raw/relative and doc["capture_date"]==day.isoformat(),"daily capture date/path mismatch")
        s.require(datetime.fromisoformat(doc["captured_at_utc"])<=datetime.now(ZoneInfo("UTC")),"future capture timestamp")
        files={rel,*[(relative/info["file"]).as_posix() for info in doc["files"].values()]}
        s.require(files<=daily and not files&consumed,"incomplete or duplicate daily capture additions")
        consumed.update(files)
        markers.append(rel)
    s.require(consumed==daily and bool(markers),"uncommitted daily source additions")
    return markers

def build(snapshot,sha,weekend,raw,target,receipt,receipt_sha,output):
    snapshot,weekend,raw,output=(p.resolve() for p in (snapshot,weekend,raw,output))
    archive.separate(output,snapshot,weekend,raw)
    approved=s.decode(s.pinned(receipt,receipt_sha))
    current=readiness.inspect(snapshot,sha,weekend,raw,target)
    s.require(approved==current,"approved input readiness changed")
    markers=validate_additions(current,raw)
    output.mkdir(parents=True,exist_ok=False)
    ledger.build(weekend,raw,output/"ledger",date.fromisoformat(target))
    metrics.build(output/"ledger",output/"metrics")
    quality.build(output/"ledger",output/"metrics",raw,output/"quality")
    archive.build(output/"ledger",output/"metrics",output/"quality",weekend,raw,output/"fin20")
    archive.restore(output/"fin20",raw,output/"restored")
    s.require(readiness.inspect(snapshot,sha,weekend,raw,target)==approved,"source inventory changed during build")
    fin20_sha=s.sha((output/"fin20/manifest.json").read_bytes())
    report={"status":"STAGED_RESTORE_VERIFIED_REVIEW_REQUIRED","financial_cutoff":target,
        "previous_fin20_sha":sha,"readiness_receipt_sha":receipt_sha,"new_source_manifests":markers,
        "fin20":str(output/"fin20"),"fin20_sha256":fin20_sha,"restored":str(output/"restored"),
        "financial_source_coverage_certified":False,"financial_rebuild_scope":"full_on_verified_source_change",
        "local_publication_performed":False,"production_published":False,"pit_certified":False}
    (output/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("snapshot","weekend","raw","receipt","output"):p.add_argument("--"+k,type=Path,required=True)
    for k in ("snapshot-sha","market-day","receipt-sha"):p.add_argument("--"+k,required=True)
    x=p.parse_args()
    build(x.snapshot,x.snapshot_sha,x.weekend,x.raw,x.market_day,x.receipt,x.receipt_sha,x.output)
if __name__=="__main__":main()
