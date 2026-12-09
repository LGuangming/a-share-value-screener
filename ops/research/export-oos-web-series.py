#!/usr/bin/env python3
"""Return the accepted 2026 price-proxy equity curves for read-only website display."""
import json,os,sys,math
from pathlib import Path
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener.technical_research import sha256,write_new
BASE=Path("/var/lib/ashare-generic-research-work")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def main():
    report={"status":"OOS_WEB_SERIES_RECONCILED","formal_backtest_ready":False}
    for name,issue,h,count,keys,last in (
        ("ma",6887462108,"21ddcda21b32c8a688b99c93c4bf6ea0e84e4a893babfa08ad155489cbfee9c9",223,("original","frozen"),"2026-12-04"),
        ("netnet",6889004676,"f46aa5d6bdca0905e16b2ff0ab7cc1da85b28ef46fa2253b77eb7671d6dcd02e",218,("netnet",),"2026-11-27")):
        root=BASE/f"issue-{issue}/output"
        p=root/"proxy-equity.json";r=json.loads((root/"report.json").read_text())
        need(sha256(p)==h==r["equity_detail_sha256"] and r["formal_backtest_ready"] is False and r["sessions"]==count,"receipt identity")
        doc=json.loads(p.read_text());curves={}
        for k in keys:
            rows=doc[k]
            need(len(rows)==count and rows[0][0]=="2026-01-05" and rows[-1][0]==last,"date boundary")
            series={d.replace("-",""):v for d,v in rows}
            need(len(series)==count and list(series)==sorted(series) and all(math.isfinite(v) and v>=0 for v in series.values()),"curve grain")
            peak=100000.;dd=0.
            for _,v in rows:
                peak=max(peak,v);dd=min(dd,v/peak-1)
            metrics=r["frozen_v2" if k=="frozen" else k]
            need(abs(rows[-1][1]/100000-1-metrics["total_return"])<1e-9 and abs(dd-metrics["max_drawdown"])<1e-9,"curve reconciliation")
            months={}
            for day,value in series.items():
                months.setdefault("M"+day[:6],{})["D"+day]=value
            curves[k]=months
        report[name]={"equity_detail_sha256":h,"sessions":count,"series":curves}
    write_new(OUT/"report.json",report)
if __name__=="__main__":main()
