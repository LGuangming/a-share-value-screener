#!/usr/bin/env python3
"""Fixed annual namechange extension. Reuse base receipts; never repeat them."""
from calendar import monthrange
from datetime import datetime, date, timezone
from pathlib import Path
import argparse, fcntl, importlib.util, json, os, pwd, sys
ANNUAL=Path("/etc/ashare-control/oos-2026-namechange-annual-windows.json")
ANNUAL_SHA="71b071ee922f8c736e0a7835cc2985e64e45aac1bc1bc9f5abc9de5375473619"
ORIGINAL=Path("/opt/ashare-control/collect-oos-2026-namechange.py")
ORIGINAL_SHA="fc5922f1086605b549f71dd6dae9d7e7f40d22ae71e5deaf66d5d947d1249600"
KNOWN=[12,9,16,137,35,48,23,17,19,15,12,0]
def require(ok,msg):
    if not ok:raise ValueError(msg)
def validate_plan(doc,base,c):
    require(doc["schema"]=="oos-namechange-annual-window-plan-v1" and doc["source_plan_sha256"]==c.PLAN_SHA
        and doc["source_snapshot_sha256"]==base["source_snapshot_sha256"] and doc["fields"]==c.FIELDS
        and doc["formal_backtest_ready"] is False and doc["provider_complete"] is False
        and doc["capture_time_certified"] is False and doc["new_requests"]==10 and doc["reused_requests"]==2
        and doc["planned_target_history_requests"]==40 and doc["planned_dividend_requests"]==23
        and doc["base_total_requests"]==75 and doc["budget_limit_assumed"]==100,"annual scope")
    windows=doc["windows"];require(len(windows)==12,"window count")
    all_hashes=set()
    for month,w in enumerate(windows,1):
        key=f"2026{month:02d}";last=4 if month==12 else monthrange(2026,month)[1]
        require(w["id"]=="ann-"+key and w["params"]=={"start_date":key+"01","end_date":key+f"{last:02d}"}
            and w["reuse_original_plan"] is (month>=11) and w["known_rows"]==w["known_unique_rows"]==KNOWN[month-1],"window scope")
        anchors=w["known_anchor_sha256s"]
        require(len(anchors)==len(set(anchors))==KNOWN[month-1] and all(c.HASH.fullmatch(x) for x in anchors)
            and not all_hashes.intersection(anchors),"window anchors")
        all_hashes.update(anchors)
    require(len(all_hashes)==343 and set(windows[10]["known_anchor_sha256s"])==set(base["overlap_anchor_sha256s"]),"anchor reconciliation")
    return windows
def request(w):
    return {"id":w["id"],"params":w["params"],"purpose":"ANNUAL_COVERAGE"}
def existing(c,root,req):
    dest=root/req["id"];require(dest.resolve()==dest,"receipt path")
    marker=dest/"receipt.json"
    if not marker.exists():
        require(not marker.is_symlink() and not dest.exists(),"ambiguous interrupted capture")
        return None
    require(marker.resolve()==marker,"receipt symlink")
    r=c.load_json(marker);p=dest/"rows.json"
    require(r["schema"]=="oos-namechange-annual-receipt-v1" and r["annual_plan_sha256"]==ANNUAL_SHA
        and r["request"]==req and r["source"]=="Tushare official namechange" and r["formal_backtest_ready"] is False
        and p.resolve()==p and c.digest(p)==r["data_sha256"],"receipt identity")
    rows=c.load_json(p);c.validate_rows(rows,req)
    ts=datetime.fromisoformat(r["captured_at_utc"])
    require(ts.tzinfo is not None and ts.astimezone(c.CN).date().isoformat()==r["capture_day"]
        and len(rows)==r["rows"] and c.identity(rows)==r["rows_sha256"],"receipt metadata")
    return rows
def capture(c,cfg,base,windows,client,reserve):
    root=c.BASE/"oos-2026-namechange-annual-v1"
    require(c.BASE.resolve()==c.BASE and root.resolve()==root,"work path")
    root.mkdir(mode=0o700,exist_ok=True)
    with (c.BASE/"collection.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        # Require the initial approved pilot and all target histories first.
        receipts={}
        for req in base["requests"]:
            r=c.read_receipt(c.ROOT,req)
            if r is None:
                print("BASE_CAPTURE_INCOMPLETE");return 3
            receipts[req["id"]]=r[1]
        def match(rows,w):
            expected=set(w["known_anchor_sha256s"])
            matched=c.overlap(rows,expected)
            if matched!=len(expected):
                print(json.dumps({"status":"ANNUAL_OVERLAP_BLOCKED","window":w["id"],"matched":matched,"expected":len(expected)}))
                return False
            return True
        for w in windows[10:]:
            if not match(receipts[w["id"]],w):return 3
        verified=2;used=0
        for w in windows[:10]:
            req=request(w);rows=existing(c,root,req)
            if rows is None:
                now=datetime.now(timezone.utc)
                today=now.astimezone(c.CN).date().isoformat()
                require(today>="2026-12-09","not before next budget day")
                bp=c.BASE/"budget.json";old=c.load_json(bp) if bp.exists() else {"day":today,"reserved":0}
                require(old["day"]<=today and type(old["reserved"]) is int and old["reserved"]>=0,"budget ledger")
                if old["day"]==today and old["reserved"]>=cfg["daily_budget"]:break
                reserve(c.BASE,1,cfg["daily_budget"],now)
                dest=root/req["id"];dest.mkdir(mode=0o700)
                c.write_once(dest/"attempt.json",{"annual_plan_sha256":ANNUAL_SHA,"request":req,"reserved_at_utc":now.isoformat()})
                rows=client.query("namechange",req["params"],c.FIELDS,retries=1)
                c.validate_rows(rows,req)
                ts=datetime.now(timezone.utc);p=dest/"rows.json"
                c.write_once(p,rows)
                c.write_once(dest/"receipt.json",{"schema":"oos-namechange-annual-receipt-v1","annual_plan_sha256":ANNUAL_SHA,
                    "request":req,"source":"Tushare official namechange","captured_at_utc":ts.isoformat(),"capture_day":ts.astimezone(c.CN).date().isoformat(),
                    "rows":len(rows),"rows_sha256":c.identity(rows),"data_sha256":c.digest(p),"formal_backtest_ready":False})
                rows=existing(c,root,req);used+=1
            if not match(rows,w):return 3
            verified+=1
        print(json.dumps({"status":"ANNUAL_WINDOWS_CAPTURED_NOT_CERTIFIED" if verified==12 else "ANNUAL_WINDOWS_PARTIAL",
            "verified_windows":verified,"reused_base_windows":2,"new_requests":used,"provider_complete":False,"formal_backtest_ready":False}))
        return 0
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("check","capture"))
    parser.add_argument("--approve",required=True);a=parser.parse_args()
    require(a.approve==ANNUAL_SHA,"explicit annual plan approval")
    require(os.geteuid()==pwd.getpwnam("ashare-collection").pw_uid,"collection account")
    os.umask(0o077);sys.path.insert(0,"/opt/ashare-control")
    from research_runner import trusted
    from collection_runner import load,reserve
    import hashlib
    require(hashlib.sha256(trusted(ORIGINAL).read_bytes()).hexdigest()==ORIGINAL_SHA,"original collector identity")
    spec=importlib.util.spec_from_file_location("base_collector",ORIGINAL)
    c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
    require(c.digest(trusted(c.PLAN))==c.PLAN_SHA and c.digest(trusted(ANNUAL))==ANNUAL_SHA,"plan identity")
    base=c.load_json(c.PLAN);c.validate_plan(base)
    windows=validate_plan(c.load_json(ANNUAL),base,c)
    cfg=load();require(cfg["daily_budget"]==100,"budget scope")
    if a.mode=="check":
        print("ANNUAL_NAMECHANGE_PLAN_CHECK: PASS");return 0
    require(os.environ.get("CREDENTIALS_DIRECTORY"),"systemd credential directory")
    token=(Path(os.environ["CREDENTIALS_DIRECTORY"])/"tushare-token").read_text().strip()
    require(bool(token),"credential")
    sys.path.insert(0,cfg["backend"])
    from value_screener.tushare_client import TushareClient
    return capture(c,cfg,base,windows,TushareClient(token,api_source="official"),reserve)
if __name__=="__main__":
    try:sys.exit(main())
    except Exception as e:
        print("ANNUAL_NAMECHANGE_BLOCKED:",type(e).__name__,file=sys.stderr);sys.exit(2)
