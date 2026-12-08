#!/usr/bin/env python3
"""Reconcile Net-Net result and attribute stale marks / blocked exits to exact holdings."""
import json,os,sys,importlib.util
from pathlib import Path
from datetime import date
from collections import Counter,defaultdict
src=Path(os.environ["ASHARE_SOURCE_ROOT"]);out=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(src/"backend"))
from value_screener import bt04_research as bt04,bt05_research as bt05
from value_screener.bt05_portfolio import _tradable
from value_screener.backtest_engine import BacktestConfig
from value_screener.technical_research import sha256,write_new
root=Path("/var/lib/ashare-generic-research-work/issue-6864481332/output/netnet_v1")
rid="6f0deda7be8a0961f27aff2e2688c71d4eaea4544af6e21abff853cb00303d50"
def need(ok,msg):
    if not ok:raise ValueError(msg)
spec=importlib.util.spec_from_file_location("exporter",src/"ops/research/validate-fundamental-publication.py")
exp=importlib.util.module_from_spec(spec);spec.loader.exec_module(exp)
result=exp.select_run("netnet_v1",rid,root)
need(sha256(root/"summary.json")=="cbe5ff6f148a207b3c94fb1f314d2da6710f8b4bb8c70b49fa5b97d854f60619","summary identity")
need(result["metrics"]["delisting_settlements"]==1 and result["metrics"]["economic_exits"]==284,"settlement count")
need(any("cash_election" in x for x in result["limitations"]),"missing cash-election limitation")
run=bt04.json_file(root/"run.json");summary=bt04.json_file(root/"summary.json")
config=BacktestConfig(**run["config"])
need(config.stop_loss_rate is None,"unexpected stop policy")
records={};prior=None
for ref in summary["checkpoints"]:
    body,h=bt05.verify_checkpoint(root/ref["file"],rid,prior)
    need(h==ref["sha256"],"checkpoint hash")
    for record in body["records"]["netnet_v1"]:
        day=date.fromisoformat(record["equity"]["day"])
        need(day not in records,"duplicate day")
        records[day]=record
    prior=h
work=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
cfg=bt04.json_file(Path("/etc/ashare-control/h1-v5.json"))
source=bt04.json_file(work/"settlement-v5/signals/run.json")
cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
need(sha256(cal)==source["calendar_sha256"]==cfg["calendar_sha256"],"calendar identity")
sessions=bt04.read_calendar(cal,date.fromisoformat(source["warmup"]),date.fromisoformat(source["end"]))
elections=[]
positions={};marks=Counter();blocks=Counter();reasons=Counter();missing=Counter();first={};last={}
ages={};locks={};idx=-1
db=bt04.connect(out)
try:
    mf,sf,inputs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
    need(inputs==run["inputs"]==source["inputs"],"market identity")
    for i,(_,ds) in enumerate(bt04.expected(sessions).items()):
        for day,bars,eligible,factors in bt05.partition_days(db,mf[i],sf[i],ds,ages,source["technical_config"]["min_listing_sessions"]):
            if day not in records:continue
            idx+=1;rec=records[day]
            for action in rec["corporate_actions"]:
                code=action["code"]
                if action["type"]=="SHARES_AVAILABLE":locks.pop(code,None)
                elif action["type"]=="ENTITLEMENT":
                    need(code in positions,"entitlement without holding")
                    positions[code][1]=action["new_shares"]
                    if action["shares_tradable_on"]>day.isoformat():locks[code]=action["shares_tradable_on"]
                elif action["type"]=="DELISTING_ZERO_RECOVERY_STRESS":positions.pop(code);locks.pop(code,None)
            sales={f["ts_code"] for f in rec["fills"] if f["side"]=="SELL"}
            for code,(entered,shares) in positions.items():
                if idx-entered<config.holding_sessions:continue
                if code in sales:continue
                b=bars.get(code)
                reason="SHARE_LOCK" if code in locks else "NO_BAR" if b is None else "SUSPENDED" if b.suspended else "NOT_TRADABLE" if not _tradable(b,config,"sell") else "UNEXPLAINED"
                blocks[code]+=1;reasons[reason]+=1
                if reason=="NO_BAR":missing[code]+=1
            for fill in rec["fills"]:
                code=fill["ts_code"]
                if fill["side"]=="SELL":positions.pop(code);locks.pop(code,None)
                elif fill["side"]=="BUY":
                    need(code not in positions,"duplicate holding")
                    positions[code]=[idx,fill["shares"]]
                else:raise ValueError("unknown fill")
            for code in positions:
                if code not in bars:
                    marks[code]+=1;first.setdefault(code,day);last[code]=day
            for event in rec["corporate_actions"]:
                if event["type"]=="CASH_ELECTION_SCENARIO":
                    code=event["code"];need(code=="000666.SZ" and day==date(2023,10,16) and positions[code][1]==event["shares"]==1800 and event["cash_received"]==16632 and event["fees_assumed_zero"] is True,"cash election evidence");positions.pop(code);locks.pop(code,None);elections.append(event)
            need(len(positions)==rec["equity"]["positions"],"position count")
    _,_,after=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
    need(after==inputs,"market drift")
finally:db.close()
need(idx+1==1338 and sum(marks.values())==result["metrics"]["stale_mark_count"] and sum(blocks.values())==result["metrics"]["blocked_sell_attempts"] and not reasons["UNEXPLAINED"],"stale or blocked exit reconciliation")
universe=bt04.json_file(work.parent/"fundamental-financial-v1/raw/stock_basic/stock_basic_snapshot.json")
meta={x["ts_code"]:x for x in universe["records"]}
def numday(s):return int(str(s).replace("-","")) if s and str(s).replace("-","").isdigit() else None
codes=sorted(set(marks)|set(blocks),key=lambda c:(-marks[c],-blocks[c],c))
top={}
for i,c in enumerate(codes[:10]):
    row=meta.get(c,{})
    top[f"stock_{i}"]={"number":int(c[:6]),"exchange":c[-2:],"stale":marks[c],"blocked_sells":blocks[c],"no_bar_sells":missing[c],"first_stale":numday(first.get(c)),"last_stale":numday(last.get(c)),"listed_status":row.get("list_status") or "UNKNOWN","delist_date":numday(row.get("delist_date")),"final_holding":c in positions}
need(len(elections)==1 and "000666.SZ" not in positions,"cash election removal")
need(all(meta.get(c,{}).get("list_status")!="D" or numday(meta[c].get("delist_date")) is not None and numday(meta[c]["delist_date"])>20251231 for c in positions),"unresolved delisted final holding")
write_new(out/"projection.json",result)
write_new(out/"report.json",{"cash_election_count":len(elections),"cash_election_cash":elections[0]["cash_received"],"projection_sha256":sha256(out/"projection.json"),"status":"NETNET_CASH_ELECTION_RECONCILED_RESEARCH_ONLY","formal_backtest_ready":False,"run_id":rid,"publication_validated":True,"sessions":1338,"monthly_records":len(result["monthly"]),"trades":len(result["trades"]),"stale_marks":sum(marks.values()),"blocked_sells":sum(blocks.values()),"affected_stocks":len(codes),"blocked_reasons":dict(reasons),"top_affected":top})
