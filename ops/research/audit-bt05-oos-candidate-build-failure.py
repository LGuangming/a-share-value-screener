#!/usr/bin/env python3
"""Diagnose candidate builder failure and report verified OOS evidence coverage."""
from pathlib import Path
from collections import Counter
from datetime import date,datetime
import json,os,re,sys,hashlib
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_dividend_capture as cap
from value_screener.technical_research import sha256,write_new
def main():
    base=Path("/var/lib/ashare-generic-research-work/issue-6849839063")
    p=base/"run.log"
    if p.is_symlink() or p.stat().st_size>4*1024**2:raise ValueError("Invalid diagnostic log")
    raw=p.read_bytes();log=raw.decode("utf-8",errors="replace")
    types=("BinderException","ParserException","IOException","CatalogException","InvalidInputException","ConversionException","PermissionError","FileNotFoundError","ValueError","KeyError","TypeError","AssertionError","AttributeError","RuntimeError","MemoryError","IndexError","NotImplementedException")
    err="UNKNOWN"
    for line in reversed(log.splitlines()):
        for t in types:
            if re.match(r"^(?:_?duckdb\.)?"+t+r":",line):
                err=t.upper();break
        if err!="UNKNOWN":break
    lines=re.findall(r'File "[^"]*/build-bt05-oos-namechange-candidates\.py", line (\d+)',log)
    sig={"CSV":"read_csv","COPY":"COPY","BINDER":"Binder Error","CONVERSION":"Conversion Error","PERMISSION":"Permission denied","PARAMETER":"parameter","MISSING_COLUMN":"not found","DAILY_RECONCILIATION":"daily classification reconciliation","SNAPSHOT_ACCESS":"snapshot identity/read-only","FILE_IDENTITY":"file identity","CODE_RECONCILIATION":"code classification reconciliation","GRAIN":"sidecar grain or certification"}
    audit=Path("/var/lib/ashare-generic-research-work/issue-6843881309/output/namechange-coverage-detail.json")
    if sha256(audit)!="93dea5efeaf3cc2a0bc91fa9ab38a46f4ada978bdc8480c62ea8c9574e68f566":raise ValueError("Audit identity mismatch")
    d=json.loads(audit.read_text());missing=d["missing_codes"]
    if len(missing)!=23 or len(set(missing))!=23:raise ValueError("Missing-code reconciliation")
    unresolved={c:v for c,v in d["by_code"].items() if any(k not in ("NORMAL_NAME_CANDIDATE","RISK_NAME_CANDIDATE") for k in v)}
    dates=[int(datetime.fromisoformat(t).date().strftime("%Y%m%d")) for t in d["source_year_manifest_timestamps"].values()]
    # Use exactly the already-audited 2026 trading-day keys.
    sessions=sorted(date.fromisoformat(x) for x in d["by_day"])
    if len(sessions)!=223:raise ValueError("Session count mismatch")
    root=Path("/var/lib/ashare-collection-work/dividend")
    div=Counter();records=empty=0
    for day in sessions:
        try:
            # Explicit stat catches permission errors rather than treating them as absent receipts.
            (cap.folder(root,day)/"manifest.json").stat()
            got=cap.receipt(root,day)
            if got is None:div["MISSING"]+=1
            else:
                doc,rows=got;div["VALIDATED"]+=1;records+=len(rows);empty+=int(doc["empty_response"])
        except FileNotFoundError:div["MISSING"]+=1
        except (PermissionError,ValueError,KeyError,TypeError,OSError) as e:div[type(e).__name__.upper()]+=1
    targets=OUT/"refresh-targets.json"
    write_new(targets,{"missing_codes":missing,"unresolved_codes":unresolved,"source_year_manifest_timestamps":d["source_year_manifest_timestamps"],"capture_time_certified":False})
    write_new(OUT/"report.json",{"status":"OOS_CANDIDATE_BUILD_FAILURE_DIAGNOSIS","formal_backtest_ready":False,"failed_issue_id":6849839063,"error_type":err,"source_line":int(lines[-1]) if lines else None,
       "signatures":{k:True for k,v in sig.items() if v.lower() in log.lower()},"log_sha256":hashlib.sha256(raw).hexdigest(),
       "missing_code_keys":{c:True for c in missing},"unresolved_code_count":len(unresolved),"refresh_targets_sha256":sha256(targets),
       "publish_date_min":min(dates,default=None),"publish_date_max":max(dates,default=None),"capture_time_certified":False,
       "dividend_receipts":dict(div),"dividend_rows":records,"dividend_empty_sessions":empty,"api_requests":0})
if __name__=="__main__":main()
