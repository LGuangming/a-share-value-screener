#!/usr/bin/env python3
"""Inspect only explicitly known archive paths; permission failures are reported, not bypassed."""
from collections import Counter
from datetime import date
from pathlib import Path
import json,os,re,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener.technical_research import sha256,write_new
RAW=Path("/opt/ashare/archive/a-share-backtest/01_raw_data")
cfg=json.loads(Path("/etc/ashare-control/h1-v5.json").read_text())
def scan(root,kind):
    days=set();manifests=set();markers=set();errors=Counter();files={}
    for month in range(1,13):
        folder=root/f"month={month:02d}" if kind!="MARKER" else root
        try:
            entries=sorted(folder.iterdir())
        except PermissionError:errors["PERMISSION_DENIED"]+=1;continue
        except FileNotFoundError:errors["MISSING_DIRECTORY"]+=1;continue
        for p in entries:
            if p.is_symlink():errors["SYMLINK_SKIPPED"]+=1;continue
            m=re.fullmatch(r"day=(2026\d{4})(\.parquet|\.manifest\.json|\.json)?",p.name)
            if not m:continue
            ds=m[1];ext=m[2]
            try:d=date(int(ds[:4]),int(ds[4:6]),int(ds[6:]))
            except ValueError:errors["INVALID_DATE"]+=1;continue
            if kind!="MARKER" and d.month!=month:errors["MONTH_MISMATCH"]+=1;continue
            try:
                if kind=="MARKER" and ext==".json" and p.is_file():
                    markers.add(d)
                elif kind=="RAW":
                    if ext==".parquet" and p.is_file() and p.stat().st_size>0:days.add(d)
                    elif ext==".manifest.json" and p.is_file():manifests.add(d)
                elif ext is None and p.is_dir() and (p/"manifest.json").is_file():
                    manifests.add(d)
            except PermissionError:errors["PERMISSION_DENIED"]+=1
        if kind=="MARKER":break
    def stats(ds):
        return {"count":len(ds),"first":int(min(ds).strftime("%Y%m%d")) if ds else None,"last":int(max(ds).strftime("%Y%m%d")) if ds else None}
    return {"data_files":stats(days),"manifest_files":stats(manifests),"paired_files":stats(days&manifests),"markers":stats(markers),
            "access_issues":dict(errors)},{"data":days,"manifest":manifests,"marker":markers}
def main():
    roots={k.upper():(RAW/k/"year=2026","RAW") for k in ("daily_prices","daily_basic","adj_factor","stk_limit","suspend_d")}
    roots["INCREMENTAL_MARKET"]=(RAW/"_incremental/market/year=2026","MARKER")
    roots["STANDARD_MARKET"]=(Path(cfg["market"])/"year=2026","STANDARD")
    roots["STANDARD_SECURITY"]=(Path(cfg["security"])/"year=2026","STANDARD")
    roots["DIVIDEND"]=(Path("/var/lib/ashare-collection-work/dividend/year=2026"),"STANDARD")
    results={};detail={};sets={}
    for label,(path,kind) in roots.items():
        results[label],sets[label]=scan(path,kind)
        detail[label]={k:sorted(d.isoformat() for d in ds) for k,ds in sets[label].items()}
    common=set.intersection(*(sets[k]["data"]&sets[k]["manifest"] for k in ("DAILY_PRICES","DAILY_BASIC","ADJ_FACTOR","STK_LIMIT")))
    marker=sets["INCREMENTAL_MARKET"]["marker"]
    p=OUT/"known-archive-coverage.json";write_new(p,detail)
    write_new(OUT/"report.json",{"status":"KNOWN_ARCHIVE_METADATA_INVENTORY_NOT_CERTIFIED","formal_backtest_ready":False,
        "sources":results,"four_raw_datasets_paired_days":len(common),"marker_days_missing_four_raw_pairs":len(marker-common),
        "permission_denied_sources":sum("PERMISSION_DENIED" in r["access_issues"] for r in results.values()),
        "detail_sha256":sha256(p),"api_requests":0,"source_modified":False,"content_validated":False})
if __name__=="__main__":main()
