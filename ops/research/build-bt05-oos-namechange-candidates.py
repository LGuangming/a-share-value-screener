#!/usr/bin/env python3
"""Audit verified namechange batches against 2026 observed mainboard securities.
No assumption that latest announcement equals the provider capture cutoff.
"""
from collections import Counter
from datetime import date
from pathlib import Path
import csv,gzip,json,os,re,sys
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
    histories={};batch_hashes={};ann=Counter();invalid=Counter();n=0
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
            batch_hashes[code]=meta['sha256']
    need(len(histories)==5679 and n==13688 and ann["2026"]==343,"snapshot row reconciliation")
    ip=MARKET/"market-build-receipts.json";need(sha256(ip)=="115590a2eb08684dde5fe5a013a98310bd572f824e7bbc5864e181bb8332370a","market index")
    idx=read(ip);db=bt04.connect(OUT)
    totals=Counter();codes=set();by_code={};by_day={};changed2026=set()
    prior=Path("/var/lib/ashare-generic-research-work/issue-6843881309/output/namechange-coverage-detail.json")
    need(sha256(prior)=="93dea5efeaf3cc2a0bc91fa9ab38a46f4ada978bdc8480c62ea8c9574e68f566","prior audit identity")
    previous=read(prior)
    evidence=OUT/"namechange-candidates";evidence.mkdir()
    receipts={}
    try:
        for ds,h in sorted(idx.items()):
            d=date.fromisoformat(ds);root=MARKET/"market";p=root/f"year=2026/month={d.month:02d}/day={d:%Y%m%d}/manifest.json"
            need(sha256(p)==h,"market receipt");m=read(p);f=bt04.output_file(root,p.parent,m["outputs"]["market"],"market")
            counts=Counter();daily_rows=[]
            for (code,) in db.execute("SELECT ts_code FROM read_parquet(?,hive_partitioning=false) WHERE regexp_full_match(ts_code,?)",[str(f),bt04.MAIN_SQL]).fetchall():
                codes.add(code);entry=histories.get(code);ann_day=None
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
                        ann_day=max(c for c,name in candidates)
                        name=candidates[0][1].strip().upper().replace(" ","")
                        # Name flags only; do not treat as certified eligibility.
                        if "退" in name or name.startswith(("ST","*ST","SST","S*ST")):status="RISK_NAME_CANDIDATE"
                        else:status="NORMAL_NAME_CANDIDATE"
                totals[status]+=1;counts[status]+=1;by_code.setdefault(code,Counter())[status]+=1
                daily_rows.append((code,ds,status,ann_day.isoformat() if ann_day else "",batch_hashes.get(code,"")))
            by_day[ds]=dict(counts)
            need(by_day[ds]==previous["by_day"][ds],"daily classification reconciliation")
            dest=evidence/f"year=2026/month={d.month:02d}/day={d:%Y%m%d}";dest.mkdir(parents=True)
            tmp=dest/"input.csv"
            with tmp.open("x",newline="",encoding="utf-8") as fp:
                writer=csv.writer(fp);writer.writerow(("ts_code","trade_date","candidate_status","announcement_date","source_batch_sha256"));writer.writerows(daily_rows)
            out=dest/"namechange-evidence.parquet"
            db.execute("""COPY (SELECT ts_code,trade_date,candidate_status,announcement_date,source_batch_sha256,
                      FALSE AS capture_time_certified,FALSE AS st_certified,FALSE AS entry_eligible
                FROM read_csv(?,header=true,columns={'ts_code':'VARCHAR','trade_date':'DATE','candidate_status':'VARCHAR','announcement_date':'DATE','source_batch_sha256':'VARCHAR'})
                ORDER BY ts_code) TO ? (FORMAT PARQUET,COMPRESSION ZSTD)""",[str(tmp),str(out)])
            nrows,unique,wrong=db.execute("""SELECT count(*),count(DISTINCT ts_code),count(*) FILTER(WHERE trade_date IS DISTINCT FROM ? OR st_certified OR capture_time_certified OR entry_eligible)
                    FROM read_parquet(?,hive_partitioning=false)""",[d,str(out)]).fetchone()
            need(nrows==unique==sum(counts.values()) and wrong==0,"sidecar grain or certification")
            tmp.unlink()
            receipt={"schema":"oos-namechange-candidate-evidence-v1","trade_date":ds,"rows":nrows,"sha256":sha256(out),"file":out.name,
                "market_sha256":sha256(f),"market_receipt_sha256":h,"namechange_snapshot_sha256":mh,
                "classification":dict(counts),"formal_backtest_ready":False,"capture_time_certified":False}
            marker=dest/"manifest.json";write_new(marker,receipt);receipts[ds]=sha256(marker)
    finally:db.close()
    need(sum(totals.values())==710764 and len(codes)==3212,"market coverage")
    matched=codes&histories.keys()
    need(len(receipts)==223 and sorted(codes-matched)==previous["missing_codes"],"missing-code reconciliation")
    need({c:dict(v) for c,v in by_code.items()}==previous["by_code"],"code classification reconciliation")
    # Dates in source annual manifests may describe publishing, not capture.
    # Preserve exact timestamp metadata separately without promoting it.
    dates={}
    for item in sd.get("year_manifests",[]):
        if isinstance(item,dict) and item.get("captured_at_utc"):dates[str(item.get("year"))]=item["captured_at_utc"]
    p=OUT/"candidate-receipt-index.json";write_new(p,receipts)
    detail=OUT/"refresh-targets.json";write_new(detail,{"missing_codes":sorted(codes-matched),
       "unresolved_codes":{c:dict(v) for c,v in by_code.items() if any(k not in ("NORMAL_NAME_CANDIDATE","RISK_NAME_CANDIDATE") for k in v)},
       "source_year_manifest_timestamps":dates,"capture_time_certified":False})
    from datetime import datetime
    publish_dates=[int(datetime.fromisoformat(t).date().strftime("%Y%m%d")) for t in dates.values()]
    write_new(OUT/"report.json",{"status":"OOS_NAMECHANGE_CANDIDATES_BUILT_NOT_CERTIFIED","formal_backtest_ready":False,
        "mainboard_codes":3212,"matched_codes":len(matched),"missing_codes":len(codes-matched),
        "matched_empty_histories":sum(not histories[c][0] for c in matched),
        "mainboard_codes_with_2026_announcements":len(changed2026),"mainboard_rows":710764,
        "classification":dict(totals),"invalid_history":dict(invalid),"source_year_manifest_timestamps_found":len(dates),
        "capture_time_certified":False,"st_certified_rows":0,"snapshot_sha256":mh,"receipt_index_sha256":sha256(p),
        "candidate_partitions":len(receipts),"entry_eligible_rows":0,"missing_code_keys":{c:True for c in sorted(codes-matched)},
        "publish_date_min":min(publish_dates,default=None),"publish_date_max":max(publish_dates,default=None),
        "refresh_targets_sha256":sha256(detail),"api_requests":0})
if __name__=="__main__":main()
