#!/usr/bin/env python3
"""Read the failed batch audit log locally; export only typed diagnostics."""
import json,os,re
from pathlib import Path
from hashlib import sha256
root=Path("/var/lib/ashare-generic-research-work/issue-6838784381")
out=Path(os.environ["ASHARE_JOB_OUTPUT"])
p=root/"run.log"
if p.is_symlink() or p.stat().st_size>4*1024**2:
    raise ValueError("Invalid diagnostic log")
raw=p.read_bytes()
log=raw.decode("utf-8",errors="replace")
types=("BinderException","ParserException","OutOfMemoryException","IOException","CatalogException","InvalidInputException","ConversionException","PermissionError","FileNotFoundError","ValueError","KeyError","TypeError","AssertionError","AttributeError","RuntimeError","MemoryError","IndexError")
error="UNKNOWN"
for line in reversed(log.splitlines()):
    for t in types:
        if re.match(r"^(?:_?duckdb\.)?"+t+r":",line):
            error=t.upper()
            break
    if error!="UNKNOWN":break
line_numbers=re.findall(r'File "[^"]*/audit-bt05-existing-2026-archives\.py", line (\d+)',log)
signatures={"BINDER_ERROR":"Binder Error","PARSER_ERROR":"Parser Error","COLUMN_NOT_FOUND":"not found in FROM clause",
            "AMBIGUOUS_COLUMN":"Ambiguous reference","RESERVED_ALIAS":"syntax error at or near",
            "OUT_OF_MEMORY":"Out of Memory","MARKET_IDENTITY":"market identity","BLOCKED_COUNT":"blocked count",
            "DIVIDEND_IDENTITY":"dividend identity","CALENDAR_IDENTITY":"calendar identity",
            "CANDIDATE_IDENTITY":"candidate identity","DUPLICATE_BAR":"duplicate bar","PERMISSION_DENIED":"Permission denied","ROOT_ITERATION":"iterdir","ROOT_TRAVERSAL":"os.walk","INVALID_DATE":"day is out of range","OUTPUT_VALIDATION":"report.json",
            "EVENT_IDENTITY":"event identity","MISSING_FACTOR":"factor","INVALID_PARTITION":"Invalid partition",
            "SUSPENSION_TYPE":"suspend_type","SUSPENSION_COUNT":"suspend_event_count","MISSING_KEY":"KeyError"}
report={"status":"ARCHIVE_DISCOVERY_FAILURE_DIAGNOSIS","formal_backtest_ready":False,"failed_issue_id":6838784381,
        "error_type":error,"source_line":int(line_numbers[-1]) if line_numbers else None,
        "signatures":{k:True for k,v in signatures.items() if v.lower() in log.lower()},
        "log_bytes":len(raw),"log_sha256":sha256(raw).hexdigest()}
with (out/"report.json").open("x") as f:json.dump(report,f,allow_nan=False)
