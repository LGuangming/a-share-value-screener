#!/usr/bin/env python3
"""Inventory approved existing collection/research roots, no requests or data writes."""
from collections import Counter,defaultdict
from datetime import date
from pathlib import Path
import json,os,re,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener.technical_research import sha256,write_new
ROOTS={"COLLECTION":Path("/var/lib/ashare-collection-work"),"RESEARCH":Path(os.environ["ASHARE_RESEARCH_INPUT"])}
# Only metadata names under research and collection roots; never enumerate secrets or file contents.
PAT=re.compile(r"(?:day=)?(2026\d{4}|2026-\d{2}-\d{2})")
def day_name(name):
    m=PAT.fullmatch(name)
    if not m:return None
    raw=m[1].replace("-","")
    try:return date(int(raw[:4]),int(raw[4:6]),int(raw[6:]))
    except ValueError:return None
def main():
    groups={};detail={};counts=Counter()
    for label,root in ROOTS.items():
        if not root.is_dir():continue
        # Bound traversal; no symlink traversal or unrelated filesystem probing.
        for top in sorted(root.iterdir()):
            if not top.is_dir() or top.is_symlink():continue
            if not re.search(r"market|security|daily|archive|bt03|dividend|calendar|raw|stock|update|collect|finance",top.name,re.I):continue
            paths=defaultdict(set);manifest_count=0;visited=0
            for folder,dirs,files in os.walk(top,followlinks=False):
                rel=Path(folder).relative_to(top);visited+=1
                if visited>30000:break
                dirs[:]=[d for d in dirs if not (Path(folder)/d).is_symlink() and not d.startswith(".")]
                if len(rel.parts)>=6:dirs.clear()
                if any(re.fullmatch(r"(?:year=)?20(?:20|21|22|23|24|25)",p) for p in rel.parts):
                    dirs.clear();continue
                d=next((day_name(p) for p in reversed(rel.parts) if day_name(p)),None)
                if d is None:continue
                names=set(files)
                if "manifest.json" in names or "receipt.json" in names:
                    paths["MANIFEST"].add(d);manifest_count+=1
                for f in names:
                    for kind in ("daily_basic","adj_factor","stk_limit","suspend_d","suspension_events","daily","market","security","dividend","trade_cal"):
                        if re.match(rf"^{kind}(?:[._-]|$)",f):
                            paths[kind.upper()].add(d)
                paths["DATED_DIRECTORY"].add(d)
            if not paths:continue
            key=f"{label}_{len(groups)+1:02d}"
            groups[key]={"manifest_count":manifest_count,"directories_scanned":visited,"scan_limited":visited>30000,
                "date_coverage":{k:{"days":len(ds),"first":int(min(ds).strftime("%Y%m%d")),"last":int(max(ds).strftime("%Y%m%d"))} for k,ds in paths.items() if ds}}
            detail[key]={"root":str(top),"dates":{k:sorted(d.isoformat() for d in ds) for k,ds in paths.items()}}
            for k in paths:counts[k]+=1
    out=OUT/"archive-discovery.json";write_new(out,detail)
    # Names of known data directories may be returned only as metadata via numbered groups.
    write_new(OUT/"report.json",{"status":"EXISTING_2026_ARCHIVE_DISCOVERY_NOT_CERTIFIED","formal_backtest_ready":False,
        "groups_found":len(groups),"groups":groups,"archive_types":dict(counts),"detail_sha256":sha256(out),
        "api_requests":0,"source_modified":False})
if __name__=="__main__":main()
