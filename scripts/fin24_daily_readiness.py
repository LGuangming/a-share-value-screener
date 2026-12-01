"""FIN24-D10A: audit append-only financial inputs and committed market readiness.

Never relabel an old financial cutoff, use website DB rows as source evidence,
call the provider, or activate a snapshot. Source differences are file-level,
not proof of newly disclosed reports. Output is an inspection receipt only.
"""
import argparse
from contextlib import closing
from datetime import date
import json
from pathlib import Path
try:
    from . import fin19_standardize as f
    from . import fin20_archive as a
    from . import fin21_latest as latest
    from . import fin24_postgres_sync as s
except ImportError:
    import fin19_standardize as f
    import fin20_archive as a
    import fin21_latest as latest
    import fin24_postgres_sync as s

def index(items):
    out={}
    for item in items:
        path=item["path"]
        s.require(path not in out,"duplicate evidence path")
        out[path]={k:item[k] for k in ("bytes","sha256")}
    return out

def delta(before,after):
    return {"added":sorted(after.keys()-before.keys()),
        "missing":sorted(before.keys()-after.keys()),
        "changed":sorted(k for k in before.keys()&after.keys() if before[k]!=after[k]),
        "unchanged":sum(before[k]==after[k] for k in before.keys()&after.keys())}

def source_inventory(weekend,raw):
    current={};new_weekend={}
    for klass,api,path,size,digest,mp,mh,lines,rows in f.sources(weekend,raw):
        f.check_file(path,size,digest)
        info=a.file_info(mp)
        s.require(info["sha256"]==mh,"source manifest changed")
        if klass=="weekend":
            new_weekend["01_raw_data/financial_weekend/archive/"+path.name]={"bytes":size,"sha256":digest}
        else:
            for p,i in ((path,{"bytes":size,"sha256":digest}),(mp,info)):
                key=p.relative_to(raw).as_posix()
                s.require(key not in current or current[key]==i,"conflicting source file")
                current[key]=i
    for name in ("manifest.json","missing.csv","unfinished.csv"):
        new_weekend["01_raw_data/financial_weekend/"+name]=a.file_info(weekend/name)
    return current,new_weekend

def inspect(snapshot,approval,weekend,raw,target):
    snapshot,weekend,raw=(p.resolve() for p in (snapshot,weekend,raw))
    target=date.fromisoformat(s.iso(target))
    original=s.decode(s.pinned(snapshot/"manifest.json",approval))
    doc=a.manifest(snapshot)
    s.require(doc==original and snapshot.parent==raw.parent/"financial_snapshots" and
        snapshot.name=="snapshot="+doc["asof"]+"-"+approval[:16],"unpublished source")
    old=index(doc["existing_raw_references"])
    w=index(x for x in doc["evidence_files"] if x["path"].startswith("01_raw_data/financial_weekend/"))
    for key,info in w.items():a.check(a.safe(snapshot,key),info)
    now,wnow=source_inventory(weekend,raw)
    d=delta(old,now);wd=delta(w,wnow)
    marker=raw/"_incremental/market"/("year="+str(target.year))/("day="+target.strftime("%Y%m%d")+".json")
    market={"status":"NOT_READY","trade_date":target.isoformat()}
    if marker.exists():
        with closing(a.connection()) as con:
            evidence=latest.market_views(con,raw,target)
        market={"status":"VERIFIED","trade_date":target.isoformat(),"evidence":evidence}
    cutoff=date.fromisoformat(s.iso(doc["asof"]))
    immutable_conflict=bool(d["missing"] or d["changed"] or wd["missing"] or wd["changed"] or wd["added"])
    decision=("BLOCK_SOURCE_CHANGE" if immutable_conflict else
        "NEW_RAW_FILES_REVIEW" if d["added"] else
        "REUSE_PINNED_FIN20" if cutoff>=target else "FINANCE_CUTOFF_OLDER")
    # Verify bytes again before returning to avoid a receipt from mixed generations.
    s.pinned(snapshot/"manifest.json",approval)
    s.require(source_inventory(weekend,raw)==(now,wnow),"raw inventory changed during inspection")
    return {"state":"fin24-d10-source-readiness-v1","snapshot":str(snapshot),
        "snapshot_sha256":approval,"financial_cutoff":doc["asof"],"target_market_day":target.isoformat(),
        "old_raw_delta":d,"weekend_delta":wd,"market":market,"decision":decision,
        "raw_inventory_sha256":s.sha(s.canonical(now).encode()),
        "weekend_inventory_sha256":s.sha(s.canonical(wnow).encode()),
        "added_raw_evidence":{k:now[k] for k in d["added"]},
        "full_history_rebuild_started":False,"source_collection_started":False,
        "production_published":False,"pit_certified":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("snapshot","weekend","raw","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--snapshot-sha",required=True);p.add_argument("--market-day",required=True)
    x=p.parse_args()
    report=inspect(x.snapshot,x.snapshot_sha,x.weekend,x.raw,x.market_day)
    with x.output.open("x") as stream:json.dump(report,stream,indent=2);stream.write("\n")
    print(json.dumps(report,indent=2))
if __name__=="__main__":main()
