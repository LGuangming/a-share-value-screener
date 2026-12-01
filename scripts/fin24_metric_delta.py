"""FIN24-D10E: per-company FIN19 metric reuse/recalculation, research only.

Reuse only byte-equivalent normalized statement version grids, including their
ledger IDs. Recompute whole company histories when a source or eligible period
changes (TTM, prior-year comparatives, quarter differences). This output is not
a FIN20 publication input until separately validated and integrated.
"""
from collections import Counter
from contextlib import closing
from datetime import date
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import time
try:
    from . import fin19_metrics as m
    from . import fin19_quality as q
    from . import fin20_archive as a
    from . import fin24_postgres_sync as s
except ImportError:
    import fin19_metrics as m
    import fin19_quality as q
    import fin20_archive as a
    import fin24_postgres_sync as s

TABLES=("field_groups","period_selection","metrics","provider_checks")

def open_ledger(root,approval):
    s.pinned(root/"manifest.json",approval)
    db,doc,hashes=q.open_verified(root,"financial.sqlite3","ledger_sha256","ledger_bytes",
                           "standardized_staging_not_pit_certified",2)
    if hashes[str(root/"manifest.json")]!=approval:
        db.close();raise ValueError("ledger manifest changed after approval")
    return db,doc,hashes

def open_metrics(root,approval,ledger,ledger_sha):
    s.pinned(root/"manifest.json",approval)
    db,doc,hashes=q.open_verified(root,"metrics.sqlite3","metrics_sha256","metrics_bytes",
                                 "financial_metrics_research_not_pit_certified",1)
    if (hashes[str(root/"manifest.json")]!=approval or doc["input_ledger_sha256"]!=ledger["ledger_sha256"] or
        doc["input_manifest_sha256"]!=ledger_sha or doc["asof"]!=ledger["asof"] or doc["formula_version"]!=m.VERSION):
        db.close()
        raise ValueError("baseline metric provenance mismatch")
    return db,doc,hashes

def fingerprints(db,cutoff):
    """Statement versions include exact payload hash, normalized flags and ID.
    Include codes even when no type-1 rows, as in the full metric builder.
    Non-statement indicators are separate quality dependencies, not V6 metrics.
    """
    codes=set()
    for api in m.FIELDS:
        codes.update(r[0] for r in db.execute("SELECT DISTINCT code FROM versions WHERE api=?",(api,)) if m.mainboard(r[0]))
    hashes={code:hashlib.sha256() for code in codes}
    for row in db.execute("""SELECT code,api,period,comp_type,end_type,candidate_date,id,row_hash,flags
        FROM versions WHERE api IN ('balancesheet','income','cashflow') AND report_type='1'
        AND period>='20180101' AND period<=? ORDER BY code,api,period,comp_type,end_type,candidate_date,id""",(cutoff,)):
        if row[0] in hashes:
            hashes[row[0]].update(s.canonical([*row,bool(row[5] and row[5]>cutoff)]).encode()+b"\n")
    return {c:h.hexdigest() for c,h in hashes.items()}

def partitions(before,after):
    unchanged=sorted(k for k in before.keys()&after.keys() if before[k]==after[k])
    changed=sorted(k for k in before.keys()&after.keys() if before[k]!=after[k])
    return unchanged,changed,sorted(after.keys()-before.keys()),sorted(before.keys()-after.keys())

def normalized(db,code,table):
    """Group IDs can differ across independently built sidecars.
    Compare exact natural group identities, never erase raw version IDs.
    """
    groups={r[0]:list(r[1:]) for r in db.execute(
        "SELECT id,api,code,period,comp_type,end_type,candidate_date FROM field_groups WHERE api IN ('balancesheet','income','cashflow') AND code=?",(code,))}
    def walk(obj):
        if isinstance(obj,list):return [walk(x) for x in obj]
        if isinstance(obj,dict):
            return {k:(groups[v] if v is not None else None) if k in ("group_id","provider_group_id") else walk(v) for k,v in obj.items()}
        return obj
    clause=" AND api IN ('balancesheet','income','cashflow')" if table in ("field_groups","period_selection") else ""
    cursor=db.execute("SELECT * FROM "+table+" WHERE code=?"+clause,(code,))
    cols=[x[0] for x in cursor.description]
    result=[]
    for row in cursor:
        r=dict(zip(cols,row))
        if table=="field_groups":r.pop("id")
        if table=="period_selection" and r["group_id"] is not None:r["group_id"]=groups[r["group_id"]]
        for key in ("inputs","version_ids","decisions"):
            if key in r:r[key]=walk(json.loads(r[key]))
        result.append(s.canonical(r))
    return sorted(result)

def equivalent(candidate,reference,codes):
    for code in codes:
        for table in TABLES:
            s.require(normalized(candidate,code,table)==normalized(reference,code,table),
                      "full reference mismatch: "+code+" "+table)

def build(old_ledger,old_sha,old_metrics,metrics_sha,new_ledger,new_sha,output,reference=None,reference_sha=None):
    paths=[p.resolve() for p in (old_ledger,old_metrics,new_ledger,output)]
    old_ledger,old_metrics,new_ledger,output=paths
    a.separate(output,old_ledger,old_metrics,new_ledger)
    s.require((reference is None)==(reference_sha is None),"reference path and approval must be paired")
    if reference is not None:
        reference=reference.resolve()
        a.separate(output,reference)
    started=time.perf_counter()
    from contextlib import ExitStack
    with ExitStack() as stack:
        src0,doc0,h0=open_ledger(old_ledger,old_sha);stack.callback(src0.close)
        src1,doc1,h1=open_ledger(new_ledger,new_sha);stack.callback(src1.close)
        base,base_doc,hb=open_metrics(old_metrics,metrics_sha,doc0,old_sha);stack.callback(base.close)
        s.require(date.fromisoformat(doc0["asof"])<=date.fromisoformat(doc1["asof"]),"financial cutoff moved backward")
        old=fingerprints(src0,doc0["asof"].replace("-",""))
        new=fingerprints(src1,doc1["asof"].replace("-",""))
        same,changed,added,removed=partitions(old,new)
        s.require(bool(new) and len(old)==base_doc["codes"],"base universe mismatch")
        s.require(set(r[0] for r in base.execute("SELECT DISTINCT code FROM field_groups"))<=set(old),"base sidecar code mismatch")
        output.parent.mkdir(parents=True,exist_ok=True)
        tmp=Path(tempfile.mkdtemp(prefix=".fin24-metric-delta-",dir=output.parent))
        dbpath=tmp/"metrics.sqlite3"
        with closing(sqlite3.connect(dbpath.as_uri(),uri=True)) as out:
            out.execute("PRAGMA cache_size=-32768")
            out.execute("PRAGMA temp_store=FILE")
            out.executescript(m.SCHEMA)
            out.execute("CREATE TEMP TABLE reusable(code TEXT PRIMARY KEY)")
            out.executemany("INSERT INTO reusable VALUES (?)",[(x,) for x in same])
            out.execute("ATTACH DATABASE ? AS prior",((old_metrics/"metrics.sqlite3").as_uri()+"?mode=ro",))
            reused={}
            for t in TABLES:
                out.execute("INSERT INTO "+t+" SELECT p.* FROM prior."+t+" p JOIN reusable r USING(code)")
                reused[t]=out.execute("SELECT count(*) FROM "+t).fetchone()[0]
            out.commit()
            out.execute("DETACH DATABASE prior")
            counts=Counter()
            for i,code in enumerate(sorted(changed+added),1):
                m.process_code(src1,out,code,doc1["asof"].replace("-",""),counts)
                if i%50==0:out.commit()
            out.commit()
            s.require(out.execute("PRAGMA integrity_check").fetchone()[0]=="ok","delta integrity failure")
            s.require(not out.execute("SELECT 1 FROM metrics WHERE (status='ok')!=(value IS NOT NULL) LIMIT 1").fetchone(),"metric status mismatch")
            s.require(not out.execute("""SELECT 1 FROM period_selection p LEFT JOIN field_groups g ON p.group_id=g.id
                WHERE p.group_id IS NOT NULL AND (g.id IS NULL OR g.code!=p.code OR g.api!=p.api OR g.period!=p.period OR g.comp_type!=p.comp_type) LIMIT 1""").fetchone(),"selection lineage mismatch")
            rows={t:out.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in TABLES}
            s.require(all(set(r[0] for r in out.execute("SELECT DISTINCT code FROM "+t))<=set(new) for t in TABLES),"delta universe mismatch")
            # Exact row comparison for all reused records, including old IDs.
            out.execute("ATTACH DATABASE ? AS prior",((old_metrics/"metrics.sqlite3").as_uri()+"?mode=ro",))
            for t in TABLES:
                lhs="SELECT p.* FROM "+t+" p JOIN reusable r USING(code)"
                rhs="SELECT p.* FROM prior."+t+" p JOIN reusable r USING(code)"
                for l,r in ((lhs,rhs),(rhs,lhs)):
                    s.require(out.execute("SELECT count(*) FROM ("+l+" EXCEPT "+r+")").fetchone()[0]==0,"reused row mismatch")
            out.execute("DETACH DATABASE prior")
            verified=False
            if reference is not None:
                ref,rd,hr=open_metrics(reference,reference_sha,doc1,new_sha);stack.callback(ref.close)
                s.require(rd["codes"]==len(new),"reference universe mismatch")
                equivalent(out,ref,sorted(new))
                s.require(all(rows[t]==ref.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in TABLES),"reference row count mismatch")
                verified=True
                hb.update(hr)
        for p,h in {**h0,**h1,**hb}.items():
            s.require(m.digest(Path(p))==h,"input changed during delta")
        report={"state":"fin24-d10e-metric-delta-review-v1","formula_version":m.VERSION,
            "old_ledger_manifest_sha256":old_sha,"old_metric_manifest_sha256":metrics_sha,
            "new_ledger_manifest_sha256":new_sha,"old_cutoff":doc0["asof"],"new_cutoff":doc1["asof"],
            "old_codes":len(old),"new_codes":len(new),"reused_codes":len(same),
            "recalculated_codes":len(changed)+len(added),"changed_codes":changed,"added_codes":added,"removed_codes":removed,
            "rows":rows,"reused_rows":reused,"new_rows":{t:rows[t]-reused[t] for t in TABLES},
            "metric_db":a.file_info(dbpath),"full_reference_equivalence":verified,
            "reference_manifest_sha256":reference_sha,"elapsed_seconds":round(time.perf_counter()-started,3),
            "quality_recomputed":False,"eligible_for_fin20_publication":False,
            "production_published":False,"pit_certified":False}
        (tmp/"report.json").write_text(json.dumps(report,indent=2)+"\n")
        s.require(not output.exists(),"output appeared")
        tmp.rename(output)
    print(json.dumps(report,indent=2))
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("old-ledger","old-metrics","new-ledger","output"):p.add_argument("--"+k,type=Path,required=True)
    for k in ("old-sha","metrics-sha","new-sha"):p.add_argument("--"+k,required=True)
    p.add_argument("--reference",type=Path);p.add_argument("--reference-sha")
    x=p.parse_args()
    build(x.old_ledger,x.old_sha,x.old_metrics,x.metrics_sha,x.new_ledger,x.new_sha,x.output,x.reference,x.reference_sha)
if __name__=="__main__":main()
