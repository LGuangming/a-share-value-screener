#!/usr/bin/env python3
"""Check 81 zero-factor rejections directly against source bars and terms."""
from collections import Counter,defaultdict
from datetime import date
from decimal import Decimal,ROUND_HALF_UP
from pathlib import Path
import json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap,bt05_dividend_reconcile as rec
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def main():
    inv=Path("/var/lib/ashare-generic-research-work/issue-6810957512/output/action-inventory.json")
    rejection=Path("/var/lib/ashare-generic-research-work/issue-6812246340/output/rejected-events.json")
    need(sha256(inv)=="c8a15769ac2cb8ff22c9e6fbf15536692efa04736a3f208bd3b423affabb231c","inventory identity")
    need(sha256(rejection)=="2c34390d4bddd7d3370b6a1ea3fd38c5dea05d312de137e772dc1080b048c0c4","rejection identity")
    inventory=read(inv);reject=read(rejection)
    need(len(reject)==81 and all(v["reason"]=="ZERO_FACTOR_CHANGE" for v in reject.values()),"scope")
    original=WORK/"settlement-v5/dividend-candidates.json"
    need(sha256(original)=="805095cb6ba39b8167c9f914e6cc2f0f4d11f6f743a8cd5dc3e28430f24da8ee","candidate identity")
    doc=read(original);events={x["id"]:x for x in doc["events"]}
    divrefs={x["day"]:x for x in doc["dividend_inputs"]}
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    need(sha256(cal)==cfg["calendar_sha256"]==doc["calendar_sha256"],"calendar identity")
    days=bt04.read_calendar(cal,date.fromisoformat(doc["warmup"]),date.fromisoformat(doc["through"]))
    ix={d:i for i,d in enumerate(days)}
    codes=sorted({events[v["candidate_id"]]["code"] for v in reject.values()})
    db=bt04.connect(OUT);bars=defaultdict(dict)
    try:
        mf,sf,refs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),days)
        need(refs==doc["market_inputs"],"market identity")
        for mp in mf:
            for code,d,p,f,fok,ok in db.execute('''SELECT ts_code,trade_date,"close",adj_factor,factor_valid,ohlcv_valid
                FROM read_parquet(?) WHERE ts_code IN (SELECT unnest(?::VARCHAR[]))''',[mp,codes]).fetchall():
                need(d not in bars[code],"duplicate bar")
                if fok and ok and f is not None and f>0 and p>0:bars[code][d]=(p,f)
        _,_,checked=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),days)
        need(checked==refs,"source changed")
    finally:db.close()
    summary=Counter();details={};raw=Path("/var/lib/ashare-collection-work/dividend");cache={}
    for k,v in reject.items():
        event=events[v["candidate_id"]];c=event["code"];d=date.fromisoformat(event["ex"]);i=ix[d]
        need(event["kind"]=="blocked" and inventory[k]["candidate_id"]==event["id"],"candidate key")
        if d not in cache:
            m,rr=cap.receipt(raw,d);h=divrefs[event["ex"]]
            need(m["sha256"]==h["data"] and sha256(cap.folder(raw,d)/"manifest.json")==h["receipt"],"raw identity")
            cache[d]=rr
        row,_=rec.equivalent_implementation([r for r in cache[d] if r["ts_code"]==c])
        need(row is not None and cap.parse_day(row["ex_date"])==d,"implementation identity")
        gross=rec.number(row["cash_div_tax"]);shares=rec.number(row["stk_div"])
        prev=bars[c].get(days[i-1]);current=bars[c].get(d)
        need(prev is not None and current is not None,"prior/current bar")
        prior,f0=prev;f1=current[1]
        rounded=((Decimal(str(prior))-Decimal(str(gross)))/(1+Decimal(str(shares)))).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
        observed=f1/f0
        need(abs(f0-inventory[k]["before_factor"])<1e-12 and abs(f1-inventory[k]["after_factor"])<1e-12,"direct factor mismatch")
        changes=[]
        for j in range(max(1,i-5),min(len(days),i+6)):
            before=bars[c].get(days[j-1]);after=bars[c].get(days[j])
            if before and after and abs(after[1]/before[1]-1)>1e-9:
                changes.append({"offset":j-i,"factor_ratio":after[1]/before[1]})
        if abs(observed-1)>1e-9:bucket="NONZERO_FACTOR_DIRECT"
        elif float(rounded)==prior and gross>0 and shares==0:bucket="SUBCENT_CASH_ROUNDS_TO_PRIOR_CLOSE"
        elif changes:bucket="NEARBY_FACTOR_CHANGE"
        else:bucket="ZERO_FACTOR_OTHER"
        summary[bucket]+=1
        details[k]={"classification":bucket,"gross_cash":gross,"share_rate":shares,"prior_close":prior,
            "rounded_reference_price":float(rounded),"factor_before":f0,"factor_after":f1,"observed_ratio":observed,"nearby_changes":changes}
    need(sum(summary.values())==81,"coverage")
    out=OUT/"zero-factor-evidence.json";write_new(out,details)
    write_new(OUT/"report.json",{"status":"ZERO_FACTOR_EVIDENCE_NOT_CERTIFIED","formal_backtest_ready":False,
         "reviewed_events":81,"classification":dict(summary),"detail_sha256":sha256(out),"original_modified":False,
         "automatic_release":False})
if __name__=="__main__":main()
