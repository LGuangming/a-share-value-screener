#!/usr/bin/env python3
"""Audit verified namechange batches against 2026 observed mainboard securities.
No assumption that latest announcement equals the provider capture cutoff.
"""
from collections import Counter
from datetime import date
from pathlib import Path
import gzip,json,os,re,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
ROOT=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-namechange-v1"
MARKET=Path("/var/lib/ashare-generic-research-work/issue-6841906624/output")
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener.technical_research import sha256,write_new
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def parse(v):
    if v is None or v=="":return None
    s=str(v).replace("-","")
    if len(s)!=8 or not s.isdigit():raise ValueError("date")
    return date(int(s[:4]),int(s[4:6]),int(s[6:]))
def main():
    mh="45e5166003991ee5e134297430b9a1d248154c28f1f7f56af55a5c657a5fd52d";mp=ROOT/"snapshot-manifest.json"
    need(sha256(mp)==mh and not os.access(ROOT,os.W_OK),"snapshot identity/read-only")
    doc=read(mp);need(doc["schema"]=="ashare-namechange-snapshot-v1" and doc["batches"]==284 and doc["codes"]==5679,"scope")
    source=ROOT/"source-manifest.json";need(sha256(source)==doc["source_manifest_sha256"],"source manifest")
    sd=read(source);need(sd["source"]=="namechange" and sd["symbols"]==5679,"source scope")
    files={}
    for e in doc["files"]:
        p=ROOT/e["path"]
        need(p.resolve()==p.absolute() and p.is_relative_to(ROOT) and not os.access(p,os.W_OK),"file identity")
        need(sha256(p)==e["sha256"] and e["path"] not in files,"file hash")
        files[e["path"]]=p
    need(len(files)==568,"file coverage")
    histories={};ann=Counter();invalid=Counter();n=0
    for rel,p in sorted(files.items()):
        if not rel.endswith(".json.gz"):continue
        meta=read(files[rel+".manifest.json"]);need(meta["sha256"]==sha256(p) and meta["bytes"]==p.stat().st_size,"original receipt")
        with gzip.open(p,"rt") as f:rows=json.load(f)
        need([r["ts_code"] for r in rows]==meta["codes"],"batch grain")
        for r in rows:
            code=r["ts_code"];need(code not in histories,"duplicate code")
            periods=[];bad=False
            for x in r["namechange"]:
                need(x["ts_code"]==code,"row code");n+=1
                try:
                    a,b,c=parse(x.get("start_date")),parse(x.get("end_date")),parse(x.get("ann_date"))
                    if c:ann[str(c.year)]+=1
                    if not a or (b and b<a) or not x.get("name"):raise ValueError("interval")
                    periods.append((a,b,c,x["name"]))
                except (ValueError,TypeError):bad=True;invalid["INVALID_INTERVAL_ROWS"]+=1
            # An open interval may be truncated at the next effective start, as in the historical builder.
            starts=sorted({p[0] for p in periods})
            from datetime import timedelta
            effective=[]
            for a,b,c,name in periods:
                if b is None:
                    following=next((t for t in starts if t>a),None)
                    if following:b=following-timedelta(days=1)
                effective.append((a,b,c,name))
            histories[code]=(effective,bad)
    need(len(histories)==5679 and n==13688 and ann["2026"]==343,"snapshot row reconciliation")
    ip=MARKET/"market-build-receipts.json";need(sha256(ip)=="115590a2eb08684dde5fe5a013a98310bd572f824e7bbc5864e181bb8332370a","market index")
    idx=read(ip);db=bt04.connect(OUT)
    totals=Counter();codes=set();by_code={};by_day={};changed2026=set()
    try:
        for ds,h in sorted(idx.items()):
            d=date.fromisoformat(ds);root=MARKET/"market";p=root/f"year=2026/month={d.month:02d}/day={d:%Y%m%d}/manifest.json"
            need(sha256(p)==h,"market receipt");m=read(p);f=bt04.output_file(root,p.parent,m["outputs"]["market"],"market")
            counts=Counter()
            for (code,) in db.execute("SELECT ts_code FROM read_parquet(?,hive_partitioning=false) WHERE regexp_full_match(ts_code,?)",[str(f),bt04.MAIN_SQL]).fetchall():
                codes.add(code);entry=histories.get(code)
                if entry is None:status="NO_CODE_HISTORY"
                elif entry[1]:status="MALFORMED_HISTORY"
                elif not entry[0]:status="EMPTY_HISTORY"
                else:
                    periods=entry[0]
                    if any(c and c.year==2026 for a,b,c,name in periods):changed2026.add(code)
                    candidates=[(c,name) for a,b,c,name in periods if a<=d and (b is None or d<=b)]
                    if not candidates:status="NO_EFFECTIVE_INTERVAL"
                    elif any(c is None or c>=d for c,name in candidates):status="ANNOUNCEMENT_UNRESOLVED_OR_SAME_DAY"
                    elif len({name for c,name in candidates})!=1:status="CONFLICTING_INTERVALS"
                    else:
                        name=candidates[0][1].strip().upper().replace(" ","")
                        # Name flags only; do not treat as certified eligibility.
                        if "退" in name or name.startswith(("ST","*ST","SST","S*ST")):status="RISK_NAME_CANDIDATE"
                        else:status="NORMAL_NAME_CANDIDATE"
                totals[status]+=1;counts[status]+=1;by_code.setdefault(code,Counter())[status]+=1
            by_day[ds]=dict(counts)
    finally:db.close()
    need(sum(totals.values())==710764 and len(codes)==3212,"market coverage")
    matched=codes&histories.keys()
    # Dates in source annual manifests may describe publishing, not capture.
    # Preserve exact timestamp metadata separately without promoting it.
    dates={}
    for item in sd.get("year_manifests",[]):
        if isinstance(item,dict) and item.get("captured_at_utc"):dates[str(item.get("year"))]=item["captured_at_utc"]
    p=OUT/"namechange-coverage-detail.json";write_new(p,{"by_day":by_day,"by_code":{c:dict(v) for c,v in by_code.items()},
        "missing_codes":sorted(codes-matched),"source_year_manifest_timestamps":dates})
    write_new(OUT/"report.json",{"status":"OOS_NAMECHANGE_INTERVAL_AUDIT_NOT_CERTIFIED","formal_backtest_ready":False,
        "mainboard_codes":3212,"matched_codes":len(matched),"missing_codes":len(codes-matched),
        "matched_empty_histories":sum(not histories[c][0] for c in matched),
        "mainboard_codes_with_2026_announcements":len(changed2026),"mainboard_rows":710764,
        "classification":dict(totals),"invalid_history":dict(invalid),"source_year_manifest_timestamps_found":len(dates),
        "capture_time_certified":False,"st_certified_rows":0,"snapshot_sha256":mh,"detail_sha256":sha256(p),"api_requests":0})
if __name__=="__main__":main()
