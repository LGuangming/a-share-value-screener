#!/usr/bin/env python3
"""Freeze candidate rules and report only data availability for the 2026 holdout.
No 2026 return calculation, no production writes, no provider calls.
"""
import json,os,sys
from datetime import date
from pathlib import Path
from collections import Counter
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
INPUT=Path(os.environ["ASHARE_RESEARCH_INPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04,backtest_financial_daily as fd,fundamental_backtest_signals as fs,bt05_dividend_capture as cap
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def get_status(root):
    try:
        root.stat()
        return "READABLE" if os.access(root,os.R_OK|os.X_OK) else "PERMISSION_DENIED"
    except PermissionError:return "PERMISSION_DENIED"
    except FileNotFoundError:return "MISSING"
def dateint(d):return int(d.strftime("%Y%m%d"))
def main():
    prev=Path("/var/lib/ashare-generic-research-work/issue-6887041540/output/report.json")
    r=read(prev)
    need(r["status"]=="FAST_STRATEGY_V2_DEVELOPMENT" and r["end"]==20251231,"development result")
    need(r["results"]["NET_120_pos15"]["status"]=="COMPLETED_RESEARCH_ONLY","candidate result")
    params=r["parameters"]["NET_120_pos15"]
    need(params=={"exposure_cap":1.0,"holding":120,"positions":15,"rule":"ORIGINAL"},"frozen parameters")
    freeze={"status":"CANDIDATE_FROZEN_BEFORE_OOS_RETURNS","development_through":20251231,
       "oos_start":20260105,"oos_end":20261204,"development_report_sha256":sha256(prev),
       "netnet":{"initial_cash":100000,"holding_sessions":120,"max_positions":15,"exposure_cap":1.0,"stop_loss_rate":None,"rebalance_sessions":20,"signal_rule":"NETNET_V1_UNCHANGED"},
       "ma_comparator":{"initial_cash":100000,"holding_sessions":40,"max_positions":10,"exposure_cap":1.0,"stop_loss_rate":None,"spread_max":.05,"ranking":"ASCENDING_SPREAD","market_filter":"ELIGIBLE_EQUAL_WEIGHT_MA50","not_approved_as_effective":True},
       "no_parameter_selection_on_holdout":True,"formal_backtest_ready":False}
    write_new(OUT/"frozen-candidates.json",freeze)
    cal=Path("/var/lib/ashare-generic-research-work/issue-6865644336/source/backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json")
    need(sha256(cal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","calendar identity")
    days=[date.fromisoformat(s) for s in read(cal)["sessions"]]
    need(len(days)==223 and days[0]==date(2026,1,5) and days[-1]==date(2026,12,4),"calendar scope")
    div={}
    for key,root in (("collection",Path("/var/lib/ashare-collection-work/dividend")),("frozen_223",INPUT/"oos-2026-dividend-223-v1")):
        counts=Counter()
        for day in days:
            try:
                got=cap.receipt(root,day)
                counts["VALIDATED" if got is not None else "MISSING"]+=1
            except (PermissionError,FileNotFoundError,ValueError,KeyError,TypeError) as e:
                counts[type(e).__name__.upper()]+=1
        div[key]={"root_status":get_status(root),**dict(counts)}
    planpath=Path("/var/lib/ashare-generic-research-work/issue-6861834178/output/bounded-namechange-requests.json")
    need(sha256(planpath)=="9ea815d1ef7dda3f826ff0deef1e66836d3b4f5c9e96e96b3a15c1aa129ea833","namechange plan")
    plan=read(planpath);need(len(plan["requests"])==42,"plan count")
    nroot=Path("/var/lib/ashare-collection-work/oos-2026-namechange-refresh-v1")
    name=Counter()
    for req in plan["requests"]:
        folder=nroot/req["id"]
        try:
            p=folder/"receipt.json"
            d=read(p);rows=read(folder/"rows.json")
            need(d["request"]==req and d["plan_sha256"]==sha256(planpath) and d["data_sha256"]==sha256(folder/"rows.json") and d["rows"]==len(rows),"receipt identity")
            name["VERIFIED"]+=1
            if req["id"].startswith("ann-"):name["WINDOW_VERIFIED"]+=1
            else:name["TARGET_VERIFIED"]+=1
        except FileNotFoundError:
            try:
                (folder/"attempt.json").stat();name["UNFINISHED"]+=1
            except FileNotFoundError:name["MISSING"]+=1
            except PermissionError:name["PERMISSION_DENIED"]+=1
        except PermissionError:name["PERMISSION_DENIED"]+=1
        except (KeyError,TypeError,ValueError):name["INVALID"]+=1
    finance={}
    for key,root in (("frozen_history",INPUT/"fundamental-financial-v1/raw"),("current_archive",Path("/opt/ashare/archive/a-share-backtest/01_raw_data"))):
        item={"root_status":get_status(root)}
        try:
            marks=sorted((root/"disclosures").glob("period=*.manifest.json"))
            periods=[int(p.name.split("=")[1].split(".")[0]) for p in marks]
            item["disclosure_periods"]=len(periods);item["latest_disclosure_period"]=max(periods,default=None)
            item["required_2026_periods"]={str(p):p in periods for p in (20251231,20260331,20260630,20260930)}
            if marks:
                _,prov=fd.disclosure_evidence(root)
                item["disclosure_archive_verified"]=True
            else:item["disclosure_archive_verified"]=False
            for kind in ("balancesheet","income","cashflow"):
                item[kind+"_batches"]=len(list((root/"financial"/kind).glob("*.manifest.json")))
        except (ValueError,KeyError,TypeError,PermissionError,FileNotFoundError) as e:item["error"]=type(e).__name__.upper()
        finance[key]=item
    report={"status":"FAST_OOS_DATA_GATE_AND_FREEZE","formal_backtest_ready":False,"frozen_protocol_sha256":sha256(OUT/"frozen-candidates.json"),
      "candidate":freeze["netnet"],"ma_comparator":freeze["ma_comparator"],"sessions":len(days),
      "dividend":div,"namechange":{"root_status":get_status(nroot),"required_requests":42,"annual_additional_windows":10,**dict(name)},
      "financial":finance,"oos_returns_computed":False}
    write_new(OUT/"report.json",report)
if __name__=="__main__":main()
