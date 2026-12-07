#!/usr/bin/env python3
"""Read-only 2026 research inputs inventory; never infer sessions from weekdays."""
from collections import Counter
from datetime import date
from pathlib import Path
import json,os,sys,re
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def inventory(root):
    found={}
    for p in sorted(root.glob("year=2026/month=*/day=*/manifest.json")):
        match=re.fullmatch(r"year=2026/month=(\d{2})/day=(2026\d{4})/manifest.json",p.relative_to(root).as_posix())
        if not match:continue
        ds=match[2]
        d=date(int(ds[:4]),int(ds[4:6]),int(ds[6:]))
        need(d.month==int(match[1]) and d not in found,"invalid partition grain")
        need(p.resolve()==p.absolute(),"symlink manifest")
        found[d]=p
    return found
def main():
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    market,security=Path(cfg["market"]),Path(cfg["security"])
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==cfg["calendar_sha256"],"calendar identity")
    cd=read(cal)
    expected=[date.fromisoformat(x) for x in cd["sessions"] if x.startswith("2026-")]
    m=inventory(market);s=inventory(security);common=sorted(m.keys()&s.keys())
    valid=[];failed={};db=bt04.connect(OUT)
    try:
        for d in common:
            try:
                _,_,refs=bt04.receipts(db,market,security,[d])
                valid.append(d)
            except (ValueError,KeyError,TypeError,OSError):
                failed[d.isoformat().replace("-","")]="PARTITION_VALIDATION_FAILED"
    finally:db.close()
    raw=Path("/var/lib/ashare-collection-work/dividend")
    # Only audit dates with actual manifests or a separately supplied calendar.
    # Raw capture completeness and BT03 coverage are different checks.
    raw_days=set()
    for p in raw.glob("year=2026/month=*/day=*/manifest.json"):
        v=p.parent.name.removeprefix("day=")
        if re.fullmatch(r"2026\d{4}",v):
            raw_days.add(date(int(v[:4]),int(v[4:6]),int(v[6:])))
    union=sorted(set(expected)|set(m)|set(s)|raw_days)
    div_ok=[];div_bad=0
    for d in union:
        if d not in raw_days:continue
        try:
            need(cap.receipt(raw,d) is not None,"missing raw dividend receipt");div_ok.append(d)
        except (ValueError,KeyError,TypeError,OSError):
            div_bad+=1
    covered=sorted(set(valid)&set(div_ok))
    def bounds(ds):
        return {"count":len(ds),"first":int(min(ds).strftime("%Y%m%d")) if ds else None,
                "last":int(max(ds).strftime("%Y%m%d")) if ds else None}
    doc={"status":"OOS_2026_READINESS_INVENTORY_NOT_CERTIFIED","formal_backtest_ready":False,
         "market":bounds(m),"security":bounds(s),"paired_validated":bounds(valid),
         "raw_dividend_validated":bounds(div_ok),"all_three_available":bounds(covered),
         "calendar_2026":bounds(expected),"calendar_declared_through":int(cd["to"].replace("-","")),
         "market_only":len(set(m)-set(s)),"security_only":len(set(s)-set(m)),
         "paired_validation_failures":len(failed),"dividend_validation_failures":div_bad,
         "calendar_missing_market":len(set(expected)-set(m)),
         "calendar_missing_security":len(set(expected)-set(s)),
         "calendar_missing_dividend":len(set(expected)-set(div_ok)),
         "independent_calendar_required":not bool(expected),"oos_performance_run":False}
    write_new(OUT/"coverage-detail.json",{"market":sorted(x.isoformat() for x in m),"security":sorted(x.isoformat() for x in s),
             "paired":sorted(x.isoformat() for x in valid),"dividend":sorted(x.isoformat() for x in div_ok),"failed":failed})
    doc["detail_sha256"]=sha256(OUT/"coverage-detail.json")
    write_new(OUT/"report.json",doc)
if __name__=="__main__":main()
