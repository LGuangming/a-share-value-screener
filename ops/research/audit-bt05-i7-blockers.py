#!/usr/bin/env python3
"""Read-only, bounded, typed diagnostics for the first I7 VPS run."""
import hashlib
import json
import os
from pathlib import Path
import re

ROOT=Path("/var/lib/ashare-generic-research-work/issue-6807194296")
OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
INPUT=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
LABELS=("hold20_pos5_stop05","hold10_pos10_none","hold5_pos5_none")
REASONS=(
    ("Unsupported corporate action while holding; reviewed settlement required","UNSUPPORTED_HELD_ACTION"),
    ("Overlapping corporate action before share availability","OVERLAPPING_SHARE_LOCK"),
    ("Unreconciled corporate action or fractional shares","UNRECONCILED_OR_FRACTIONAL"),
    ("Corporate action or factor gap while holding","FACTOR_GAP"),
    ("Delisting evidence conflicts with holdings or market bar","DELISTING_CONFLICT"),
    ("Invalid execution bar","INVALID_BAR"),
    ("Checkpoint hash or chain mismatch","CHECKPOINT_HASH_MISMATCH"),
    ("Source inputs changed during execution","SOURCE_INPUT_CHANGED"),
)
CODE=re.compile(r"\b\d{6}\.(?:SH|SZ)\b")
DAY=re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")
def read(p,limit=16*1024**2):
    if p.is_symlink() or p.stat().st_size>limit:
        raise ValueError("Unexpected diagnostic file")
    return p.read_bytes()
def main():
    old=json.loads(read(ROOT/"output/report.json"))
    if old["status"]!="I7_PARTIAL_BLOCKED_NOT_CERTIFIED" or old["failed_new_runs"]!=3:
        raise ValueError("Unexpected prior report")
    log=read(ROOT/"run.log").decode("utf-8",errors="replace")
    candidate=json.loads(read(INPUT/"settlement-v5/dividend-candidates.json",64*1024**2))
    events={(e["code"],e["ex"]):e for e in candidate["events"]}
    results={}
    for label in LABELS:
        if old["results"][label]["status"]!="FAILED":
            raise ValueError("Expected failed scenario")
        segment=log.split("I7_START "+label+"\n",1)[1].split("I7_END "+label+" FAILED",1)[0]
        errors=[line for line in segment.splitlines() if line.startswith(("ValueError:","RuntimeError:","AssertionError:","OSError:","KeyError:"))]
        line=errors[-1] if errors else ""
        reason=next((value for prefix,value in REASONS if line.startswith("ValueError: "+prefix)),"UNKNOWN")
        codes=sorted(set(CODE.findall(line)))
        days=DAY.findall(line)
        folder=ROOT/"output/runs"/label
        checkpoints=sorted(folder.glob("month-*.json"))
        result={"reason":reason,"checkpoint_count":len(checkpoints),
                "last_checkpoint_month":int(checkpoints[-1].stem[6:].replace("-","")) if checkpoints else None,
                "event_date":int(days[0].replace("-","")) if days else None,"securities":{}}
        for code in codes[:20]:
            e=events.get((code,days[0])) if days else None
            row={"candidate_present":e is not None}
            if e:
                kind=e.get("kind")
                row["candidate_kind"]={"blocked":"BLOCKED","cash_only":"CASH_ONLY","cash_bonus_same_day":"CASH_BONUS_SAME_DAY","cash_bonus_delayed":"CASH_BONUS_DELAYED"}.get(kind,"OTHER")
                for key in ("factor_before","factor_after","factor_ratio_expected","factor_ratio_observed","share_multiplier","cash_per_old_share_gross"):
                    if type(e.get(key)) in (int,float):
                        row[key]=e[key]
                reasons=("factor_ratio_not_reconciled","missing_prior_or_current_market_bar","no_cash_assumption_factor_not_reconciled","missing_or_conflicting_implemented_dividend")
                if e.get("reason") in reasons:
                    row["candidate_reason"]=e["reason"].upper()
            result["securities"][code]=row
        results[label]=result
    report={"status":"I7_BLOCKER_DIAGNOSTICS_COMPLETED","formal_backtest_ready":False,
            "original_issue_id":6807194296,"original_report_sha256":hashlib.sha256(read(ROOT/"output/report.json")).hexdigest(),"results":results}
    with (OUT/"report.json").open("x") as f:
        json.dump(report,f,allow_nan=False)
if __name__=="__main__":
    main()
