"""FIN24-P3C bounded daily market refresh entry point.

Latest successful production scan + committed archive + fresh disclosure plan required.
No new financial events: rehearsal then optional apply. Events or source drift
are a hard block requiring the approved financial refresh path. Never silently
advance the financial cutoff. No timer installed by this command.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from datetime import datetime
from zoneinfo import ZoneInfo

try:
    from . import fin24_production_refresh as p3
except ImportError:
    import fin24_production_refresh as p3
s=p3.s
capture=p3.capture

def route(state, today):
    s.require(state["db"]=="ashare" and state["user"]=="postgres" and state["owner"]=="fin24_display_owner",
              "production identity")
    day=s.iso(state["scan_day"]);active=s.iso(state["active_day"])
    cutoff=s.iso(state["active_asof"])
    s.require(s.SHA.fullmatch(state["pointer"]) and active<=day<=today and cutoff<=today,
              "invalid production dates or pointer")
    if active==day:return "ALREADY_CURRENT"
    return "REFRESH"

def worker_credentials():
    # Read Compose's resolved worker environment without echoing secrets.
    command=["docker","compose","-p","ashare","--env-file","../config/.env",
             "-f","compose.yaml","-f","compose.loopback.yaml","--profile","worker",
             "config","--format","json"]
    data=s.decode(subprocess.check_output(command,cwd="/opt/ashare/app",stderr=subprocess.DEVNULL))
    env=data["services"]["worker"]["environment"]
    s.require(isinstance(env.get("TUSHARE_TOKEN"),str) and bool(env["TUSHARE_TOKEN"]),
              "official Tushare token unavailable")
    os.environ["TUSHARE_TOKEN"]=env["TUSHARE_TOKEN"]
    os.environ["TUSHARE_API_SOURCE"]="official"

def run(x):
    with p3.pipeline_lock():
        state=p3.current()
        today=datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        decision=route(state,today)
        if decision!="REFRESH":
            return {"status":decision,"active_day":state["active_day"],"scan_day":state["scan_day"]}
        day=state["scan_day"];cutoff=state["active_asof"]
        x.output.mkdir(parents=True,exist_ok=False)
        archive=x.raw.resolve().parent.parent
        root,work=capture.workspace(archive,x.output/"disclosure")
        with capture.archive_lock(root,"pipeline"):
            receipt=p3.readiness.inspect(x.snapshot,x.snapshot_sha,x.weekend,x.raw,day)
            (x.output/"readiness.json").write_text(json.dumps(receipt,indent=2)+"\n")
            s.require(receipt["financial_cutoff"]==cutoff,"active financial base changed")
            if receipt["decision"]=="NEW_RAW_FILES_REVIEW":
                return {"status":"FINANCIAL_REVIEW_REQUIRED","reason":"new raw financial sources",
                        "scan_day":day,"active_day":state["active_day"],
                        "readiness_sha256":s.sha((x.output/"readiness.json").read_bytes())}
            p3.source_gate(receipt)
            worker_credentials()
            try:
                plan=capture.discover(root,work,today,cutoff,[],[])
                approval=s.sha((work/"plan.json").read_bytes())
                if plan["events"] or plan["tasks"]:
                    # Bounded first batch, keep immutable response evidence. A separate
                    # reviewed financial build must authorize raw publication and new base.
                    collected=capture.collect(work,approval,80)
                    result={"status":"FINANCIAL_REVIEW_REQUIRED","scan_day":day,
                            "active_day":state["active_day"],"disclosure_events":plan["events"],
                            "disclosure_plan_sha256":approval,"capture":collected,
                            "financial_source_coverage_certified":False}
                    if collected["status"]=="COMPLETE":
                        result["sealed"]=capture.seal(work,approval)
                    return result
            finally:
                os.environ.pop("TUSHARE_TOKEN",None)
            p3.disclosure_gate(plan,today,cutoff)
            args=SimpleNamespace(**vars(x))
            args.expected_current=state["pointer"]
            args.preview=None;args.preview_sha=None
            args.disclosure_work=work;args.disclosure_plan_sha=approval
            args.output=x.output/"rehearsal";args.apply=False
            trial=p3.refresh(args)
            s.require(trial["status"]=="REHEARSAL_ROLLED_BACK","rehearsal failed")
            result=trial
            if x.apply:
                args.output=x.output/"apply";args.apply=True
                # Exact locally generated/rehearsed preview; never accept an unreviewed external preview.
                result=p3.refresh(args)
                s.require(result["snapshot_id"]==trial["snapshot_id"],"preview identity drift")
            return {**result,"disclosure_plan_sha256":approval,"disclosure_events":plan["events"],
                    "automatic_scope":"market_only_no_detected_financial_change",
                    "financial_source_coverage_certified":False}

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("snapshot","weekend","raw","base","reader","diagnostics","output"):
        p.add_argument("--"+k,type=Path,required=True)
    for k in ("snapshot-sha","source-sha","financial-sha","diagnostics-sha","h-sha"):
        p.add_argument("--"+k,required=True)
    p.add_argument("--apply",action="store_true")
    x=p.parse_args()
    s.require(x.output.is_absolute() and x.output.resolve()==x.output,"absolute canonical output required")
    result=run(x)
    if x.output.exists():
        (x.output/"daily-report.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))
    if result["status"]=="FINANCIAL_REVIEW_REQUIRED":
        raise SystemExit(3)

if __name__=="__main__":
    main()
