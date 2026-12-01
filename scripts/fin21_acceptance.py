"""Compare FIN21 outputs exactly and generate read-only exception diagnostics."""
import argparse
from contextlib import closing
import json
from pathlib import Path
try:
    from . import fin20_archive as a
    from .fin19_standardize import digest
    from .fin21_latest import TABLES
except ImportError:
    import fin20_archive as a
    from fin19_standardize import digest
    from fin21_latest import TABLES

def load(root,approve):
    p=root/"manifest.json"
    if digest(p)!=approve:
        raise ValueError("manifest approval mismatch")
    doc=json.loads(p.read_text())
    if (doc["state"]!="latest_financial_research_staged" or doc["pit_certified"] is not False
        or doc["production_published"] is not False or set(doc["files"])!=set(TABLES)):
        raise ValueError("invalid FIN21 manifest")
    for name,info in doc["files"].items():
        if info["path"]!=name+".parquet":
            raise ValueError("unexpected output path")
        a.check(a.safe(root,info["path"]),info)
    return doc

def compare(base,candidate,base_sha,candidate_sha):
    base,candidate=base.resolve(),candidate.resolve()
    b,c=load(base,base_sha),load(candidate,candidate_sha)
    for key in ("asof","market_date","snapshot_manifest_sha256","market_evidence",
                "formula_version","codes","statistics"):
        if b[key]!=c[key]:
            raise ValueError("baseline identity/statistics mismatch: "+key)
    with closing(a.connection()) as con:
        for name in TABLES:
            p=str(base/b["files"][name]["path"])
            q=str(candidate/c["files"][name]["path"])
            schema=lambda path: con.execute("DESCRIBE SELECT * FROM read_parquet(?)",[path]).fetchall()
            if schema(p)!=schema(q):
                raise ValueError("schema mismatch: "+name)
            if b["files"][name]["rows"]!=c["files"][name]["rows"]:
                raise ValueError("manifest count mismatch: "+name)
            for left,right in ((p,q),(q,p)):
                diff=con.execute("SELECT count(*) FROM (SELECT * FROM read_parquet(?) EXCEPT ALL SELECT * FROM read_parquet(?))",[left,right]).fetchone()[0]
                if diff:
                    raise ValueError(f"row mismatch: {name}: {diff}")
            n=con.execute("SELECT count(*) FROM read_parquet(?)",[p]).fetchone()[0]
            if n!=b["files"][name]["rows"]:
                raise ValueError("actual count mismatch: "+name)
            print("FIN21_COMPARE_PASS",name,n,flush=True)
    load(base,base_sha);load(candidate,candidate_sha)
    print("FIN21_EQUIVALENCE_PASS",flush=True)

def review_period(asof):
    # Calendar-quarter benchmark, not a statutory filing deadline.
    from datetime import date
    d=date.fromisoformat(asof)
    dates=[f"{d.year-1}1231",f"{d.year}0331",f"{d.year}0630",f"{d.year}0930",f"{d.year}1231"]
    return max(p for p in dates if p<=d.strftime("%Y%m%d"))

def diagnose(root,approve,output):
    root,output=root.resolve(),output.resolve()
    a.separate(output,root)
    doc=load(root,approve)
    output.mkdir(parents=True,exist_ok=False)
    with closing(a.connection()) as con:
        for name in TABLES:
            con.execute("CREATE TEMP VIEW "+name+" AS SELECT * FROM read_parquet("+a.literal(root/(name+".parquet"))+")")
        con.execute("""CREATE TEMP TABLE exceptions AS SELECT f.code,f.period,f.comp_type,
            f.selection_status,v.market_status,v.has_price,v.has_daily_basic,v.report_age_days,
            q.outside_tolerance,q.unavailable,
            f.ncav_status,f.roe_ttm_status,f.fcf_ttm_status,
            CASE WHEN NOT v.has_price THEN 'listing_suspension_or_data_gap_unverified'
              WHEN f.period IS NULL OR f.period<? THEN 'review_period'
              ELSE 'not_classified' END diagnostic_hint
            FROM financial_metrics f JOIN valuation_metrics v USING(code)
            JOIN financial_quality q USING(code)
            WHERE v.market_status!='market_inputs_present' OR f.period IS NULL OR
              f.period<? OR f.selection_status!='latest_observed_period' OR q.outside_tolerance>0
              OR q.unavailable>0""",[review_period(doc["asof"]),review_period(doc["asof"])])
        # No inferred listing/ST status. This is an exception worklist only.
        con.execute("COPY (SELECT * FROM exceptions ORDER BY code) TO "+a.literal(output/"exceptions.csv")+" (HEADER, FORMAT CSV)")
        con.execute("""COPY (SELECT code,period,comp_type,metric,status FROM financial_metric_detail
            WHERE status!='ok' ORDER BY code,metric) TO """+a.literal(output/"metric_exceptions.csv")+" (HEADER, FORMAT CSV)")
        con.execute("""COPY (SELECT code,period,comp_type,unnest(check_details) AS detail
            FROM financial_quality WHERE outside_tolerance>0 OR unavailable>0) TO """+a.literal(output/"accounting_checks.parquet")+" (FORMAT PARQUET, COMPRESSION ZSTD)")
    load(root,approve)
    print("FIN21_DIAGNOSTICS",output,flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    c=sub.add_parser("compare")
    for key in ("base","candidate"):
        c.add_argument("--"+key,type=Path,required=True)
        c.add_argument("--"+key+"-sha",required=True)
    d=sub.add_parser("diagnose")
    d.add_argument("--root",type=Path,required=True)
    d.add_argument("--approve",required=True)
    d.add_argument("--output",type=Path,required=True)
    x=p.parse_args()
    if x.command=="compare":
        compare(x.base,x.candidate,x.base_sha,x.candidate_sha)
    else:
        diagnose(x.root,x.approve,x.output)

if __name__=="__main__":
    main()
