"""FIN24-D10: build a review-only next-session bundle from pinned inputs.

No production connection, collection, publication, or automatic approval.
Requires a newer, separately verified FIN20 cutoff and same-day legacy evidence.
"""
import argparse
import csv
from decimal import Decimal, InvalidOperation
from datetime import date
import json
import re
from pathlib import Path
try:
    from . import fin24_lab as lab
    from . import fin21_latest as latest
    from . import fin21_website_reconcile as h
    from . import fin21_followup as followup
    from . import fin24_financial_reader as reader
    from . import fin24_postgres_sync as s
except ImportError:
    import fin24_lab as lab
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

def capture_export(capture,approval,output):
    # Derive the H grid from the same repeatable-read capture, not a second live query.
    # Decode original JSON bytes with Decimal to preserve legacy numeric precision.
    meta,rows=lab.read_capture(capture,approval)
    codes=sorted(p["ts_code"] for p,_ in rows["stocks"])
    def exact(raw):
        return json.loads(raw,parse_float=Decimal)["row"]
    quotes={p["ts_code"]:exact(raw) for p,raw in rows["daily_prices"]}
    finance={}
    cutoff=meta["observed_at"]
    from datetime import datetime
    from zoneinfo import ZoneInfo
    day=datetime.fromisoformat(cutoff).astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
    for p,raw in rows["financial_reports"]:
        if p["report_type"]!="1" or p["kind"] not in ("income","cashflow") or not p["end_date"]<=p["disclosed_at"]<=day:
            continue
        k=(p["ts_code"],p["kind"])
        key=(p["end_date"],p["disclosed_at"])
        if k not in finance or key>(finance[k]["end_date"],finance[k]["disclosed_at"]):
            finance[k]=exact(raw)
    def number(x):
        if x is None or isinstance(x,bool):return None
        try:
            text=str(x).strip()
            if not re.fullmatch(r"[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?",text):return None
            d=Decimal(text)
            return str(d) if d.is_finite() else None
        except (InvalidOperation,ValueError):return None
    with output.open("x",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(h.HEADER)
        for code in codes:
            m=quotes.get(code)
            i=finance.get((code,"income"));c=finance.get((code,"cashflow"))
            for field,key,row,raw in (
                ("close_cny","close",m,False),("market_cap_cny","market_cap_yuan",m,False),
                ("provider_pb","pb",m,False),("provider_pe_ttm","pe_ttm",m,True),
                ("revenue_ytd","revenue",i,True),("parent_profit_ytd","n_income_attr_p",i,True),
                ("net_profit_ytd","n_income",i,True),("operating_cashflow_ytd","n_cashflow_act",c,True)):
                obs=(row.get("trade_date") or row.get("end_date")) if row else None
                val=number((row["raw"] if raw else row).get(key)) if row else None
                w.writerow((code,field,obs,val,int(row is not None)))
    return {**meta,"capture_sha256":approval,"website_export_sha256":s.sha(output.read_bytes())}

def run(a):
    s.require(s.SHA.fullmatch(a.expected_current),"pinned active snapshot required")
    snapshot=a.snapshot.resolve()
    raw=a.raw.resolve()
    out=a.output.resolve()
    s.require(not out.exists() and not out.is_relative_to(raw) and not out.is_relative_to(snapshot)
        and not raw.is_relative_to(out) and not snapshot.is_relative_to(out),"unsafe output")
    fin20=s.decode(s.pinned(snapshot/"manifest.json",a.snapshot_sha))
    s.require(date.fromisoformat(fin20["asof"])>=date.fromisoformat(a.market_day),"FIN20 cutoff precedes target day")
    out.mkdir(parents=True,exist_ok=False)
    website=out/"website.csv"
    capture=capture_export(a.capture,a.capture_sha,website)
    website_sha=capture["website_export_sha256"]
    (out/"capture-metadata.json").write_text(json.dumps(capture,indent=2)+"\n")
    validate_dates(fin20["asof"],a.market_day,a.previous_market_day,capture["scan_date"])
    observations=h.read_website(website)
    s.require(any(f=="close_cny" and d==a.market_day and n==1 and v is not None
        for (_,f),(d,v,n) in observations.items()),"no aligned market evidence")
    latest.build(snapshot,raw,a.snapshot_sha,out/"latest",a.market_day)
    fsha=s.sha((out/"latest/manifest.json").read_bytes())
    result=h.reconcile(out/"latest",fsha,website,website_sha,out/"review")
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
        "legacy_capture_sha":a.capture_sha,"website_sha":website_sha,"reconciliation_counts":counts,
        "blocking_cells":blocked,"proposed_descriptor_sha":s.sha((out/"proposed-update.json").read_bytes()),
        "approval_created":False,"production_published":False}
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("snapshot","raw","capture","output"):p.add_argument("--"+k,type=Path,required=True)
    for k in ("snapshot-sha","capture-sha","market-day","previous-market-day","expected-current"):
        p.add_argument("--"+k,required=True)
    a=p.parse_args()
    print(json.dumps(run(a),indent=2))
if __name__=="__main__":main()
