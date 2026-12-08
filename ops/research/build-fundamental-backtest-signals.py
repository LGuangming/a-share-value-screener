#!/usr/bin/env python3
"""Read-only actual historical signal build for Net-Net and quality momentum."""
import json,os,sys
from pathlib import Path
src=Path(os.environ["ASHARE_SOURCE_ROOT"]);out=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(src/"backend"))
from value_screener import bt04_research as bt04
from value_screener import fundamental_backtest_signals as signals
from value_screener.technical_research import write_new,sha256
from value_screener.archive_paths import RAW_PREFIX
work=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
cfg=json.loads(Path("/etc/ashare-control/h1-v5.json").read_text())
snapshot=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"fundamental-financial-v1"
raw=snapshot/"raw"
manifest=bt04.json_file(snapshot/"manifest.json")
signals.require(manifest["schema"]=="fundamental-financial-snapshot-v1" and manifest["formal_backtest_ready"] is False,"financial snapshot identity")
signals.require(signals.fd.source_identity(raw)==manifest["files"],"financial snapshot hash mismatch")
cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
signals.require(sha256(cal)==cfg["calendar_sha256"],"calendar identity")
contract=bt04.json_file(work/"settlement-v5/signals/run.json")
signals.require(sha256(cal)==contract["calendar_sha256"],"signal calendar identity")
db=bt04.connect(out)
try:
    report=signals.build(db,raw,Path(cfg["market"]),Path(cfg["security"]),cal,contract,out,snapshot.parent/"fundamental-industry-v1/industry.json")
    write_new(out/"report.json",report)
finally:db.close()
