#!/usr/bin/env python3
"""Export exact public security/date keys for disclosure follow-up (no raw text export)."""
from pathlib import Path
import json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener.technical_research import sha256,write_new
p=Path("/var/lib/ashare-generic-research-work/issue-6839385172/output/terms-evidence.json")
if sha256(p)!="dcf7bf6db8310b0beaaeef1ecfe851091eb80eb2c14128b9e18925e7061730c3":raise ValueError("terms identity")
data=json.loads(p.read_text())
groups={}
for k,v in data.items():
    groups.setdefault(v["classification"],{})[k]={"record_date_verified":v["record_date_ok"],"raw_row_sha256":v["raw_row_sha256"],
         "stock_div":v["stock_div"],"base_share":v["base_share"],"prior_close":v["prior_close"],
         "observed_ratio":v["observed_ratio"],"expected_ratio":v["expected_ratio"]}
if len(data)!=32 or len(groups.get("NULL_CASH_ROUNDING_MATCH_REQUIRES_DISCLOSURE",{}))!=6:raise ValueError("scope")
write_new(OUT/"report.json",{"status":"DISCLOSURE_REVIEW_KEYS_NOT_CERTIFIED","formal_backtest_ready":False,"reviewed_events":32,"groups":groups})
