#!/usr/bin/env python3
"""Full frozen-period gross-distribution diagnostic, not a provider ledger or portfolio run."""
from collections import Counter
from datetime import date
from math import isclose,isfinite
from pathlib import Path
import json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path("/var/lib/ashare-generic-research-work/issue-6841906624/output")
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04,bt05_dividend_capture as cap,bt05_dividend_reconcile as rec
from value_screener.technical_research import sha256,write_new
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def main():
    ip=WORK/"market-build-receipts.json";ih="115590a2eb08684dde5fe5a013a98310bd572f824e7bbc5864e181bb8332370a"
    need(sha256(ip)==ih,"market identity");idx=read(ip)
    fp=Path("/var/lib/ashare-generic-research-work/issue-6842342192/output/listing-factor-evidence.json")
    fh="ef929e7f94cfbe2f737fa5a33eb26a08c573abdc312898a8c0c2b3d01a8196cb"
    need(sha256(fp)==fh,"factor audit identity");factors=read(fp)["factor_changes"]
    need(len(factors)==2883,"factor audit scope")
    cal=SRC/"backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json"
    need(sha256(cal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","calendar identity")
    days=[date.fromisoformat(s) for s in read(cal)["sessions"]]
    need(len(days)==223 and set(idx)=={d.isoformat() for d in days},"calendar scope")
    raw=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-dividend-223-v1"
    snap=read(raw/"snapshot-manifest.json")
    need(snap["schema"]=="oos-dividend-research-snapshot-v1" and snap["sessions"]==223,"complete snapshot scope")
    need(not os.access(raw,os.W_OK),"read-only dividend snapshot")
    for e in snap["files"]:
        p=raw/e["path"]
        need(p.resolve()==p.absolute() and p.is_relative_to(raw) and not os.access(p,os.W_OK) and sha256(p)==e["sha256"],"snapshot file identity")
    raw_refs={};availability=Counter()
    for d in days:
        p=cap.folder(raw,d)/"manifest.json"
        try:p.stat()
        except FileNotFoundError:availability["MISSING"]+=1;continue
        except PermissionError:availability["PERMISSION_DENIED"]+=1;continue
        got=cap.receipt(raw,d)
        need(got is not None,"receipt disappeared")
        doc,rows=got
        raw_refs[d]=(sha256(p),doc["sha256"],rows)
        availability["VALIDATED"]+=1
    need(len(raw_refs)==223 and len(snap["files"])==446 and set(raw_refs)==set(days),"snapshot receipt coverage")
    need(sum(len(v[2]) for v in raw_refs.values())==snap["rows"] and sum(not v[2] for v in raw_refs.values())==snap["empty_sessions"],"snapshot aggregate reconciliation")
    expected_files={}
    for d,(rh,dh,rows) in raw_refs.items():
        folder=cap.folder(raw,d)
        expected_files[(folder/"manifest.json").relative_to(raw).as_posix()]=rh
        expected_files[(folder/f"dividend-{dh}.json").relative_to(raw).as_posix()]=dh
    need({e["path"]:e["sha256"] for e in snap["files"]}==expected_files,"exact snapshot file scope")
    prev=Path("/var/lib/ashare-generic-research-work/issue-6861166057/output/partial-dividend-reconciliation.json")
    need(sha256(prev)=="b5522f3f39bd4031c9e4668fb699b07bae57c4171fe581008e3240cd45e73855","partial audit identity")
    prior_audit=read(prev)
    need(len(prior_audit["raw_receipts"])==100 and len(prior_audit["events"])==841,"partial audit scope")
    for ds,ref in prior_audit["raw_receipts"].items():
        rh,dh,_=raw_refs[date.fromisoformat(ds)]
        need(ref=={"receipt_sha256":rh,"data_sha256":dh},"previous receipt changed")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"));oldroot=Path(cfg["market"])
    prior=read(Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3/i4-v1-delisting-stress/run.json")
    need(prior["run_id"]=="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d","historical identity")
    h=next(r for r in prior["inputs"] if r["partition"]=="year=2025/month=12")
    mp=oldroot/"year=2025/month=12/manifest.json"
    need(sha256(mp)==h["market_receipt"],"warmup receipt")
    old=read(mp);oldfile=bt04.output_file(oldroot,mp.parent,old["outputs"]["market"],"market")
    need(sha256(oldfile)==h["market"],"warmup market")
    db=bt04.connect(OUT);previous={};seen=set();counts=Counter();reasons=Counter();events={};by_day={}
    prior_session=date(2025,12,31);caldays=set(days)
    try:
        for c,d,f,p in db.execute("""SELECT ts_code,trade_date,adj_factor,"close" FROM read_parquet(?,hive_partitioning=false)
            WHERE regexp_full_match(ts_code,?) AND factor_valid AND ohlcv_valid
            QUALIFY row_number() OVER(PARTITION BY ts_code ORDER BY trade_date DESC)=1""",[str(oldfile),bt04.MAIN_SQL]).fetchall():
            previous[c]=(d,f,p)
        for d in days:
            ds=d.isoformat();root=WORK/"market";mp=root/f"year=2026/month={d.month:02d}/day={d:%Y%m%d}/manifest.json"
            need(sha256(mp)==idx[ds],"market receipt")
            m=read(mp);f=bt04.output_file(root,mp.parent,m["outputs"]["market"],"market")
            today={}
            for c,t,a,p,ok,v in db.execute("""SELECT ts_code,trade_date,adj_factor,"close",factor_valid,ohlcv_valid
                 FROM read_parquet(?,hive_partitioning=false) WHERE regexp_full_match(ts_code,?)""",[str(f),bt04.MAIN_SQL]).fetchall():
                need(c not in today and t==d and ok and v and isfinite(a) and a>0 and isfinite(p) and p>0,"invalid market grain")
                today[c]=(t,a,p)
            changed=set()
            for c,now in today.items():
                old=previous.get(c)
                if old and not isclose(old[1],now[1],rel_tol=1e-9):
                    k=c+"_"+d.strftime("%Y%m%d");e=factors[k]
                    need(e["prior_date"]==old[0].isoformat() and e["before_factor"]==old[1] and e["after_factor"]==now[1],"factor transition differs")
                    seen.add(k);changed.add(c)
            dc=Counter()
            if d not in raw_refs:
                dc["FACTOR_CHANGE_WITHOUT_CAPTURE"]+=len(changed)
            else:
                rh,dh,rows=raw_refs[d];by_code={}
                for r in rows:
                    if rec.MAINBOARD.fullmatch(r["ts_code"]) and r["div_proc"]=="实施":
                        by_code.setdefault(r["ts_code"],[]).append(r);dc["IMPLEMENTED_ROWS"]+=1
                dc["FACTOR_CHANGE_WITH_CAPTURE"]+=len(changed)
                dc["IMPLEMENTED_WITH_UNCHANGED_OR_ABSENT_FACTOR"]+=len(set(by_code)-changed)
                for c in sorted(changed|set(by_code)):
                    old=previous.get(c);src=f"{cap.SOURCE} {ds} sha256={dh}; BT03 market sha256={m['outputs']['market']['sha256']}"
                    # Zero withholding here is gross-only diagnostic. No net portfolio cash or certified release.
                    a=rec.candidate(c,d,old if old and old[0]==prior_session else None,today.get(c),by_code.get(c,[]),0.,src)
                    if a["kind"]=="cash_bonus_delayed" and date.fromisoformat(a["shares_tradable_on"]) not in caldays:
                        category="SHARE_LISTING_OUTSIDE_SCHEDULE"
                    elif a["kind"]=="blocked":category="BLOCKED";reasons[a["reason"].upper()]+=1
                    elif a.get("field_assumptions"):category="CONDITIONAL_FIELDS_NOT_RELEASED"
                    else:category="EXPLICIT_TERMS_RECONCILED_NOT_RELEASED"
                    dc[category]+=1
                    events[c+"_"+d.strftime("%Y%m%d")]={"category":category,"factor_change":c in changed,"candidate":a}
            counts.update(dc);by_day[ds]=dict(dc)
            previous.update(today);prior_session=d
        need(seen==set(factors),"factor transition coverage")
        need(counts["FACTOR_CHANGE_WITH_CAPTURE"]==2883 and not counts["FACTOR_CHANGE_WITHOUT_CAPTURE"],"full action coverage")
        need(all(events[k]==v for k,v in prior_audit["events"].items()),"previous candidate reconciliation")
        for d,(rh,dh,rows) in raw_refs.items():
            need(sha256(cap.folder(raw,d)/"manifest.json")==rh and cap.receipt(raw,d)[0]["sha256"]==dh,"dividend receipt changed")
        need(sha256(ip)==ih and sha256(fp)==fh,"inputs changed")
    finally:db.close()
    p=OUT/"full-dividend-reconciliation.json"
    write_new(p,{"events":events,"by_day":by_day,"raw_receipts":{d.isoformat():{"receipt_sha256":v[0],"data_sha256":v[1]} for d,v in raw_refs.items()},"gross_only":True,"formal_backtest_ready":False})
    write_new(OUT/"report.json",{"status":"OOS_FULL_DIVIDEND_RECONCILIATION_NOT_CERTIFIED","formal_backtest_ready":False,
      "scheduled_sessions":223,"dividend_availability":dict(availability),"factor_changes":len(seen),"classification":dict(counts),
      "blocked_reasons":dict(reasons),"events_reviewed":len(events),"detail_sha256":sha256(p),"released_events":0,
      "gross_only":True,"prior_events_reconciled":841,"prior_receipts_reconciled":100,"api_requests":0,"source_modified":False})
if __name__=="__main__":main()
