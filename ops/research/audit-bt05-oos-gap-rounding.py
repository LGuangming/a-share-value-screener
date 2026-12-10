#!/usr/bin/env python3
"""Inspect price continuity and explicit distribution terms; never release settlement."""
from collections import Counter,defaultdict
from datetime import date
from decimal import Decimal,ROUND_HALF_UP
from math import isfinite
from pathlib import Path
import json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"]);INPUT=Path(os.environ["ASHARE_RESEARCH_INPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04,bt05_dividend_capture as cap,bt05_dividend_reconcile as rec
from value_screener.technical_research import sha256,write_new
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def valid(v):return type(v) in (int,float) and isfinite(v) and v>=0
def main():
    p=Path("/var/lib/ashare-generic-research-work/issue-6915866178/output/full-dividend-residual-evidence.json")
    need(sha256(p)=="048cb4f9adcc80751f9cd2dc6b6fb4773a6ae5f1693e2f2d5e5531c6acfae384","residual identity")
    residual=read(p);blocked={k:v for k,v in residual.items() if v["classification"]=="BLOCKED"}
    need(len(residual)==156 and len(blocked)==41,"scope")
    gap={k:v for k,v in blocked.items() if v["candidate"]["reason"]=="missing_prior_or_current_market_bar"}
    ratio={k:v for k,v in blocked.items() if v["candidate"]["reason"]=="factor_ratio_not_reconciled"}
    need(len(gap)==15 and len(ratio)==16,"reason scope")
    codes=sorted({k.split("_")[0] for k in blocked})
    root=Path("/var/lib/ashare-generic-research-work/issue-6841906624/output")
    idxp=root/"market-build-receipts.json";need(sha256(idxp)=="115590a2eb08684dde5fe5a013a98310bd572f824e7bbc5864e181bb8332370a","market index")
    idx=read(idxp);cal=SRC/"backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json"
    need(sha256(cal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","calendar")
    days=[date.fromisoformat(x) for x in read(cal)["sessions"]];need(len(days)==223 and set(idx)=={d.isoformat() for d in days},"calendar scope")
    prior=read(INPUT/"bt05-h1-v3/i4-v1-delisting-stress/run.json")
    need(prior["run_id"]=="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d","history run")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"));oldroot=Path(cfg["market"]);ref=next(x for x in prior["inputs"] if x["partition"]=="year=2025/month=12")
    marker=oldroot/"year=2025/month=12/manifest.json";need(sha256(marker)==ref["market_receipt"],"history receipt")
    old=read(marker);oldfile=bt04.output_file(oldroot,marker.parent,old["outputs"]["market"],"market");need(sha256(oldfile)==ref["market"],"history market")
    db=bt04.connect(OUT);bars=defaultdict(dict)
    def load(file,expected=None):
        for c,d,close,factor,fok,ook,events in db.execute('SELECT ts_code,trade_date,"close",adj_factor,factor_valid,ohlcv_valid,suspend_event_count FROM read_parquet(?,hive_partitioning=false) WHERE ts_code IN (SELECT unnest(?::VARCHAR[]))',[str(file),codes]).fetchall():
            need(d not in bars[c] and (expected is None or d==expected) and fok and ook and valid(close) and close>0 and valid(factor) and factor>0,"bar validity")
            bars[c][d]={"close":close,"factor":factor,"suspend_event_count":events}
    try:
        load(oldfile)
        for d in days:
            mroot=root/"market";p=mroot/f"year=2026/month={d.month:02d}/day={d:%Y%m%d}/manifest.json"
            need(sha256(p)==idx[d.isoformat()],"market receipt")
            m=read(p);load(bt04.output_file(mroot,p.parent,m["outputs"]["market"],"market"),d)
    finally:db.close()
    raw=INPUT/"oos-2026-dividend-223-v1";need(sha256(raw/"snapshot-manifest.json")=="91a89c0b38e82162185257d5c337981cb142e53cb964da26e2f349f446492cf9","raw snapshot")
    full=Path("/var/lib/ashare-generic-research-work/issue-6915639679/output/full-dividend-reconciliation.json")
    need(sha256(full)=="5caaff5963570ca1c99d9544e4d5c63dff31d6ff32771ef07d9059ff9ef1b303","full reconciliation")
    refs=read(full)["raw_receipts"];terms={}
    for d in days:
        m,rows=cap.receipt(raw,d);r=refs[d.isoformat()]
        need(m["sha256"]==r["data_sha256"] and sha256(cap.folder(raw,d)/"manifest.json")==r["receipt_sha256"],"raw identity")
        grouped=defaultdict(list)
        for row in rows:
            if row["ts_code"] in codes and row["div_proc"]=="实施":grouped[row["ts_code"]].append(row)
        terms[d]=grouped
    gaps={};gc=Counter();links=0
    for key,v in gap.items():
        a=v["candidate"];c=a["code"];d=date.fromisoformat(a["ex"])
        before=max((x for x in bars[c] if x<d),default=None)
        after=min((x for x in bars[c] if x>=d),default=None)
        window=[x for x in days if (before is None or x>before) and (after is None or x<=after)]
        items=[]
        for x in window:
            rows=terms[x].get(c,[])
            if not rows:continue
            row,hashes=rec.equivalent_implementation(rows)
            k=c+"_"+x.strftime("%Y%m%d")
            items.append({"ex":x.isoformat(),"raw_row_hashes":hashes,"selected_row":row,"linked_residual":k if k in blocked else None})
        if before is None or after is None:category="WINDOW_ENDPOINT_UNAVAILABLE"
        elif any(x["selected_row"] is None for x in items):category="CONFLICTING_IMPLEMENTATION"
        elif len(items)>1:category="MULTIPLE_IMPLEMENTATION_DATES"
        elif not items:category="NO_IMPLEMENTED_DIVIDEND_IN_WINDOW"
        elif items[0]["ex"]==after.isoformat():category="IMPLEMENTATION_ON_NEXT_OBSERVED_BAR"
        else:category="IMPLEMENTATION_BEFORE_NEXT_OBSERVED_BAR"
        gc[category]+=1
        pair=None
        if after and after!=d:
            k=c+"_"+after.strftime("%Y%m%d")
            if k in gap:pair=k;links+=1
        gaps[key]={"classification":category,"previous_observed_date":before.isoformat() if before else None,"next_observed_date":after.isoformat() if after else None,
                   "previous_bar":bars[c].get(before),"next_bar":bars[c].get(after),"window_sessions":len(window),"missing_market_sessions":[x.isoformat() for x in window if x not in bars[c]],"possible_linked_resume_event":pair,"implementation_dates":items,
                   "suspension_proven":False,"automatic_release":False}
    ratios={};rc=Counter()
    for key,v in ratio.items():
        a=v["candidate"];c=a["code"];d=date.fromisoformat(a["ex"]);before=max((x for x in bars[c] if x<d),default=None)
        old=bars[c].get(before);new=bars[c].get(d);r=v["selected_raw_row"];need(old is not None and new is not None and r is not None,"ratio terms")
        cash=r["cash_div_tax"];shares=r["stk_div"];p0=old["close"];f0=old["factor"];f1=new["factor"]
        need(valid(cash) and valid(shares) and cash<p0,"explicit terms")
        exact=(Decimal(str(p0))-Decimal(str(cash)))/(Decimal(1)+Decimal(str(shares)))
        rounded=exact.quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
        obs=f1/f0
        if rounded<=0 or f0<=.00005 or f1<=.00005:category="ROUNDING_INTERVAL_UNAVAILABLE"
        else:
            expected=p0/float(rounded);lo=(f1-.00005)/(f0+.00005);hi=(f1+.00005)/(f0-.00005)
            if f0==f1 and float(rounded)==p0 and shares==0 and cash>0:category="SUBTICK_CASH_CANDIDATE"
            elif lo<=expected<=hi:category="TICK_ROUNDING_COMPATIBLE"
            else:category="UNRECONCILED_AFTER_TICK_ROUNDING"
        rc[category]+=1
        ratios[key]={"classification":category,"prior_date":before.isoformat(),"prior_close":p0,"gross_cash_per_share":cash,"share_rate":shares,"factor_before":f0,"factor_after":f1,"ratio_observed":obs,"theoretical_ex_price":float(exact),"rounded_ex_price":float(rounded),"raw_row_sha256":cap.identity(r),"automatic_release":False}
    need(len(gaps)==15 and len(ratios)==16,"review coverage")
    out=OUT/"gap-and-rounding-evidence.json";write_new(out,{"gap":gaps,"rounding":ratios})
    write_new(OUT/"report.json",{"status":"OOS_GAP_ROUNDING_EVIDENCE_NOT_CERTIFIED","formal_backtest_ready":False,"gap_events":15,"rounding_events":16,"gap_classification":dict(gc),"rounding_classification":dict(rc),"possible_linked_resume_events":links,"gap_event_classes":{k:x["classification"] for k,x in gaps.items()},"rounding_event_classes":{k:x["classification"] for k,x in ratios.items()},"detail_sha256":sha256(out),"released_events":0,"api_requests":0,"suspension_proven":False})
if __name__=="__main__":
    try:main()
    except Exception as e:
        import traceback
        traceback.print_exc()
        write_new(OUT/"report.json",{"status":"OOS_GAP_ROUNDING_AUDIT_BLOCKED","formal_backtest_ready":False,"exception":type(e).__name__.upper(),"source_line":traceback.extract_tb(e.__traceback__)[-1].lineno,"released_events":0,"api_requests":0})
