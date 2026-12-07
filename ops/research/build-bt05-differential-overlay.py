#!/usr/bin/env python3
"""Create two source-documented, isolated differential distribution candidates."""
from pathlib import Path
from datetime import date
from math import isclose
import os,sys,json
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap,bt05_dividend_reconcile as rec
from value_screener.bt05_actions import Actions,provider_document
from value_screener.technical_research import sha256,write_new
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def main():
    base=Path("/var/lib/ashare-generic-research-work/issue-6838783987/output/rounding-candidates.json")
    h="fcc2d28ea29cfcbf3428fc9cddd176db8b335e2054555defa12152c94356a19f"
    doc=provider_document(base,h)
    p=Path("/var/lib/ashare-generic-research-work/issue-6839385172/output/terms-evidence.json")
    need(sha256(p)=="dcf7bf6db8310b0beaaeef1ecfe851091eb80eb2c14128b9e18925e7061730c3","terms evidence")
    terms=read(p)
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==doc["calendar_sha256"],"calendar identity")
    start,end=map(date.fromisoformat,(doc["from"],doc["through"]))
    days=bt04.read_calendar(cal,date.fromisoformat(doc["warmup"]),end)
    refs={r["day"]:r for r in doc["dividend_inputs"]}
    facts={
        "2022-06-30":(165463488,163126188,"2022-051","https://epaper.cs.com.cn/zgzqb/html/2022-06/24/nw.D110000zgzqb_20220624_3-B019.htm"),
        "2023-07-07":(235841478,234804178,"2023-070","https://epaper.cs.com.cn/zgzqb/html/2023-06/30/nw.D110000zgzqb_20230630_5-B036.htm")
    }
    raw=Path("/var/lib/ashare-collection-work/dividend");rows=[];mapping={}
    for r in doc["events"]:
        ds=r["ex"];code=r["code"]
        if code!="603990.SH" or ds not in facts:rows.append(r);continue
        need(r["kind"]=="blocked","blocked scope")
        v=terms[code+"_"+ds.replace("-","")];d=date.fromisoformat(ds)
        m,rr=cap.receipt(raw,d);ref=refs[ds]
        need(m["sha256"]==ref["data"] and sha256(cap.folder(raw,d)/"manifest.json")==ref["receipt"],"raw identity")
        row,hashes=rec.equivalent_implementation([x for x in rr if x["ts_code"]==code])
        need(row is not None and cap.identity(row)==v["raw_row_sha256"],"raw row")
        total,participating,no,url=facts[ds]
        need(row["cash_div"] is None and row["cash_div_tax"] is None and row["pay_date"] in (None,"") and row["stk_div"]==.3 and isclose(row["base_share"]*10000,participating,abs_tol=.01),"distribution basis")
        record=cap.parse_day(row["record_date"]);listing=cap.parse_day(row["div_listdate"]);imp=cap.parse_day(row["imp_ann_date"])
        need(record==days[days.index(d)-1] and listing in days and listing>=d and imp<=record,"dates")
        a={"code":code,"ex":ds,"record":record.isoformat(),"pay":ds,"shares_tradable_on":listing.isoformat(),
            "kind":"cash_bonus_same_day" if listing==d else "cash_bonus_delayed",
            "cash_per_old_share_gross":0.,"cash_per_old_share_net":0.,"share_multiplier":1.3,
            "factor_before":v["before_factor"],"factor_after":v["after_factor"],
            "factor_ratio_expected":1+.3*participating/total,
            "factor_ratio_observed":v["after_factor"]/v["before_factor"],
            "total_capital":total,"participating_capital":participating,"prior_close":v["prior_close"],
            "announcement_no":no,"source_ref":r["source_ref"]+"; "+url,
            "raw_row_sha256":cap.identity(row),"original_blocked_id":r["id"],
            "repair_policy":"documented_differential_share_distribution_not_certified"}
        a["id"]=cap.identity(a);rows.append(a)
        mapping[ds.replace("-","")]={"new_id":a["id"],"expected_factor_ratio":a["factor_ratio_expected"],"observed_factor_ratio":a["factor_ratio_observed"],"investor_share_multiplier":1.3}
    need(len(mapping)==2,"two documented cases")
    fixed=dict(doc,events=rows,counts=dict(doc["counts"],candidate=doc["counts"]["candidate"]+2,blocked=doc["counts"]["blocked"]-2))
    dest=OUT/"differential-candidates.json";write_new(dest,fixed);digest=sha256(dest)
    Actions.load(dest,days,start,end,digest)
    need(sha256(base)==h,"source unchanged")
    write_new(OUT/"report.json",{"status":"DIFFERENTIAL_OVERLAY_VALIDATED_NOT_CERTIFIED","formal_backtest_ready":False,
        "repaired_events":2,"remaining_blocked_events":176,"overlay_sha256":digest,"previous_overlay_sha256":h,
        "mapping":mapping,"loader_validated":True,"source_modified":False})
if __name__=="__main__":main()
