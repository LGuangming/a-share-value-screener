#!/usr/bin/env python3
"""Read-only handoff gate, then full dividend reconciliation if input is present."""
from collections import Counter
from datetime import date
from pathlib import Path
import json,os,runpy,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
INPUT=Path(os.environ["ASHARE_RESEARCH_INPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_dividend_capture as cap
from value_screener.technical_research import sha256,write_new
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def status(p,expected=None):
    try:
        p.stat()
        if p.resolve()!=p.absolute():return "SYMLINK"
        if p.is_dir():
            return "READABLE" if os.access(p,os.R_OK|os.X_OK) else "PERMISSION_DENIED"
        if not p.is_file():return "INVALID_TYPE"
        if expected is not None:
            return "HASH_MATCH" if sha256(p)==expected else "HASH_MISMATCH"
        with p.open("rb") as f:f.read(1)
        return "READABLE"
    except FileNotFoundError:return "MISSING"
    except PermissionError:return "PERMISSION_DENIED"
def main():
    cal=SRC/"backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json"
    need(sha256(cal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","calendar identity")
    days=[date.fromisoformat(x) for x in read(cal)["sessions"]]
    need(len(days)==223 and days==sorted(set(days)),"calendar scope")
    raw=INPUT/"oos-2026-dividend-223-v1"
    mp=raw/"snapshot-manifest.json"
    state=status(mp)
    inventory={"snapshot_root":status(raw),"snapshot_manifest":state,"source_capture_root":status(Path("/var/lib/ashare-collection-work/dividend"))}
    counts=Counter()
    rows=empty=0
    for d in days:
        marker=cap.folder(raw,d)/"manifest.json"
        st=status(marker)
        if st!="READABLE":counts[st]+=1;continue
        try:
            got=cap.receipt(raw,d)
            need(got is not None,"receipt disappeared")
            counts["VALIDATED"]+=1;rows+=len(got[1]);empty+=int(not got[1])
        except PermissionError:counts["PERMISSION_DENIED"]+=1
        except FileNotFoundError:counts["MISSING_PAYLOAD"]+=1
        except (ValueError,TypeError,KeyError):counts["INVALID"]+=1
    basepath=Path("/var/lib/ashare-generic-research-work/issue-6861834178/output/bounded-namechange-requests.json")
    annualpath=Path("/var/lib/ashare-generic-research-work/issue-6867385761/output/annual-namechange-window-plan.json")
    bh="9ea815d1ef7dda3f826ff0deef1e66836d3b4f5c9e96e96b3a15c1aa129ea833"
    ah="71b071ee922f8c736e0a7835cc2985e64e45aac1bc1bc9f5abc9de5375473619"
    need(sha256(basepath)==bh and sha256(annualpath)==ah,"namechange plan identities")
    base=read(basepath);annual=read(annualpath)
    need(len(base["requests"])==42 and len(annual["windows"])==12,"namechange plan scope")
    nc={}
    for k,root,requests in (
        ("base",Path("/var/lib/ashare-collection-work/oos-2026-namechange-refresh-v1"),base["requests"]),
        ("annual",Path("/var/lib/ashare-collection-work/oos-2026-namechange-annual-v1"),annual["windows"][:10])):
        c=Counter(status(root/x["id"]/"receipt.json") for x in requests)
        nc[k]={"root_status":status(root),"required":len(requests),"receipt_access":dict(c)}
    nc["base_plan_install"]=status(Path("/etc/ashare-control/oos-2026-namechange-requests.json"),bh)
    nc["annual_plan_install"]=status(Path("/etc/ashare-control/oos-2026-namechange-annual-windows.json"),ah)
    nc["base_program_install"]=status(Path("/opt/ashare-control/collect-oos-2026-namechange.py"),"fc5922f1086605b549f71dd6dae9d7e7f40d22ae71e5deaf66d5d947d1249600")
    nc["annual_program_install"]=status(Path("/opt/ashare-control/collect-oos-2026-namechange-annual.py"))
    ready=False
    if state=="READABLE":
        try:
            snap=read(mp)
            ready=(raw.resolve()==raw and not os.access(raw,os.W_OK) and not os.access(mp,os.W_OK)
                and snap["schema"]=="oos-dividend-research-snapshot-v1" and snap["sessions"]==223
                and snap["formal_backtest_ready"] is False and len(snap["files"])==446
                and counts["VALIDATED"]==223 and rows==snap["rows"]==5019 and empty==snap["empty_sessions"]==21)
        except (ValueError,TypeError,KeyError,PermissionError,FileNotFoundError):ready=False
    gate={"status":"DIVIDEND_HANDOFF_READY" if ready else "DIVIDEND_HANDOFF_BLOCKED",
        "formal_backtest_ready":False,"api_requests":0,"dividend":{**inventory,"validated_sessions":counts["VALIDATED"],
        "expected_sessions":223,"receipt_status":dict(counts),"validated_rows":rows,"empty_sessions":empty,
        "snapshot_manifest_sha256":sha256(mp) if state=="READABLE" else None},
        "namechange":nc,"namechange_receipts_content_verified":False,"full_reconciliation_started":ready}
    write_new(OUT/"handoff-gate.json",gate)
    if not ready:
        write_new(OUT/"report.json",gate);return
    # The existing audit rechecks every immutable source, manifest and
    # previously accepted receipt before computing the gross-only diagnostic.
    runpy.run_path(str(SRC/"ops/research/audit-bt05-oos-full-dividend-reconciliation.py"),run_name="__main__")
if __name__=="__main__":main()
