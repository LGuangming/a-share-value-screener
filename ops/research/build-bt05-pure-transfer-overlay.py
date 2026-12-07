#!/usr/bin/env python3
"""Source-documented pure capitalization transfers; never blanket-impute null cash."""
from pathlib import Path
from datetime import date
from decimal import Decimal,ROUND_HALF_UP
from math import isclose
import os,sys,json
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap,bt05_dividend_reconcile as rec
from value_screener.bt05_actions import Actions,provider_document
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
FACTS={
"000803.SZ_20230713":(.4,342083401,"https://static.cninfo.com.cn/finalpage/2023-07-06/1217217565.PDF"),
"600308.SH_20230529":(.4,1083478697,"https://epaper.cs.com.cn/zgzqb/html/2023-05/23/nw.D110000zgzqb_20230523_5-B005.htm"),
"600326.SH_20230808":(.3,None,"https://epaper.cs.com.cn/zgzqb/html/2023-08/01/nw.D110000zgzqb_20230801_2-B024.htm"),
"600606.SH_20220802":(.1,12776562104,"https://epaper.cs.com.cn/zgzqb/html/2022-07/26/nw.D110000zgzqb_20220726_4-B043.htm"),
"600998.SH_20231012":(.4,2792065467,"https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=10105876; https://epaper.cs.com.cn/zgzqb/html/2023-10/20/nw.D110000zgzqb_20231020_4-A22.htm"),
"601518.SH_20230629":(.4,1350395121,"https://epaper.cs.com.cn/zgzqb/html/2023-06/21/nw.D110000zgzqb_20230621_8-B009.htm")
}
def main():
    base=Path("/var/lib/ashare-generic-research-work/issue-6839918664/output/differential-candidates.json")
    bh="b7735131e808c9e03a4430c8bae566dad6d77cfa3950787f58ef92e2410a4806"
    doc=provider_document(base,bh)
    p=Path("/var/lib/ashare-generic-research-work/issue-6839385172/output/terms-evidence.json")
    need(sha256(p)=="dcf7bf6db8310b0beaaeef1ecfe851091eb80eb2c14128b9e18925e7061730c3","terms identity")
    terms=read(p);need(set(FACTS)=={k for k,v in terms.items() if v["classification"]=="NULL_CASH_ROUNDING_MATCH_REQUIRES_DISCLOSURE"},"scope")
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==doc["calendar_sha256"],"calendar")
    start,end=map(date.fromisoformat,(doc["from"],doc["through"]))
    days=bt04.read_calendar(cal,date.fromisoformat(doc["warmup"]),end)
    refs={r["day"]:r for r in doc["dividend_inputs"]};raw=Path("/var/lib/ashare-collection-work/dividend")
    rows=[];mapping={}
    for r in doc["events"]:
        code,ds=r["code"],r["ex"];key=code+"_"+ds.replace("-","")
        if key not in FACTS:rows.append(r);continue
        need(r["kind"]=="blocked","blocked scope")
        v=terms[key];d=date.fromisoformat(ds);rate,capital,url=FACTS[key]
        m,rr=cap.receipt(raw,d);ref=refs[ds]
        need(m["sha256"]==ref["data"] and sha256(cap.folder(raw,d)/"manifest.json")==ref["receipt"],"raw identity")
        row,hashes=rec.equivalent_implementation([x for x in rr if x["ts_code"]==code])
        need(row is not None and cap.identity(row)==v["raw_row_sha256"] and row["stk_div"]==rate,"terms identity")
        need(row["cash_div"] is None and row["cash_div_tax"] is None and row["pay_date"] in (None,""),"no cash fields")
        if capital is not None:need(isclose(row["base_share"]*10000,capital,rel_tol=0,abs_tol=.01),"capital basis")
        record=cap.parse_day(row["record_date"]);listing=cap.parse_day(row["div_listdate"]);imp=cap.parse_day(row["imp_ann_date"])
        need(record==days[days.index(d)-1] and listing in days and listing>=d and imp<=record,"event dates")
        need(v["share_components_match_or_redundant_null"] and v["rounding_interval_match"],"source reconciliation")
        p0=v["prior_close"];f0=v["before_factor"];f1=v["after_factor"]
        q=(Decimal(str(p0))/(1+Decimal(str(rate)))).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
        need(q>0 and (f1-.00005)/(f0+.00005)<=p0/float(q)<=(f1+.00005)/(f0-.00005),"rounded ratio")
        a={"code":code,"ex":ds,"record":record.isoformat(),"pay":ds,"shares_tradable_on":listing.isoformat(),
            "kind":"cash_bonus_same_day" if listing==d else "cash_bonus_delayed","cash_per_old_share_gross":0.,"cash_per_old_share_net":0.,
            "share_multiplier":1+rate,"factor_before":f0,"factor_after":f1,"factor_ratio_expected":1+rate,"factor_ratio_observed":f1/f0,
            "source_ref":r["source_ref"]+"; "+url,"raw_row_sha256":cap.identity(row),"original_blocked_id":r["id"],
            "repair_policy":"disclosed_pure_capitalization_cent_rounding_not_certified"}
        a["id"]=cap.identity(a);rows.append(a);mapping[key]={"old_id":r["id"],"new_id":a["id"]}
    need(len(mapping)==6,"coverage")
    fixed=dict(doc,events=rows,counts=dict(doc["counts"],candidate=doc["counts"]["candidate"]+6,blocked=doc["counts"]["blocked"]-6))
    dest=OUT/"pure-transfer-candidates.json";write_new(dest,fixed);h=sha256(dest)
    Actions.load(dest,days,start,end,h)
    need(sha256(base)==bh,"original unchanged")
    write_new(OUT/"report.json",{"status":"DISCLOSED_PURE_TRANSFER_OVERLAY_NOT_CERTIFIED","formal_backtest_ready":False,
         "repaired_events":6,"remaining_blocked_events":170,"overlay_sha256":h,"previous_overlay_sha256":bh,"mapping":mapping,"loader_validated":True,"source_modified":False})
if __name__=="__main__":main()
