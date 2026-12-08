#!/usr/bin/env python3
"""Inspect only the blocked Net-Net event and retained source receipts."""
import json,os,sys,re
from pathlib import Path
src=Path(os.environ["ASHARE_SOURCE_ROOT"]);out=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(src/"backend"))
from value_screener.technical_research import sha256,write_new
from value_screener import bt05_actions,bt04_research as bt04
from datetime import date
root=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
p=root/"settlement-v5/dividend-candidates.json"
reference=bt04.json_file(Path("/var/lib/ashare-generic-research-work/issue-6863070857/output/netnet_v1/run.json"))
h=reference["action_input_sha256"];doc=bt05_actions.provider_document(p,h)
code="600708.SH";day="2024-07-25"
events=[x for x in doc["events"] if x["code"]==code and x["ex"]==day]
assert len(events)==1 and events[0]["kind"]=="blocked"
event=events[0]
reason=event["reason"].upper()
assert re.fullmatch("[A-Z_]+",reason)
cfg=bt04.json_file(Path("/etc/ashare-control/h1-v5.json"))
cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
source=bt04.json_file(root/"settlement-v5/signals/run.json")
sessions=bt04.read_calendar(cal,date.fromisoformat(source["warmup"]),date.fromisoformat(source["end"]))
d=date.fromisoformat(day);prev=sessions[sessions.index(d)-1]
db=bt04.connect(out)
try:
    mf,sf,inputs=bt04.receipts(db,Path(cfg["market"]),Path(cfg["security"]),sessions)
    assert inputs==source["inputs"]==doc["market_inputs"]
    paths=[mf[i] for i,(_,ds) in enumerate(bt04.expected(sessions).items()) if prev in ds or d in ds]
    rows=db.execute('SELECT trade_date,"close",adj_factor,ohlcv_valid,factor_valid FROM read_parquet(?,hive_partitioning=false) WHERE ts_code=? AND trade_date IN (?,?) ORDER BY trade_date',[paths,code,prev,d]).fetchall()
finally:db.close()
bars={f"day_{x[0].strftime('%Y%m%d')}":{"close":x[1],"factor":x[2],"ohlcv_valid":x[3],"factor_valid":x[4]} for x in rows}
write_new(out/"report.json",{"status":"NETNET_ACTION_EVIDENCE","formal_backtest_ready":False,"candidate_sha256":h,"candidate_id":event["id"],"reason":reason,"code":600708,"day":20240725,"bars":bars})
