#!/usr/bin/env python3
"""Cross-check historical name candidates against price-limit bands, respecting July 6 rule change.
Diagnostic only; neither price limits nor archive publication certify ST eligibility.
"""
from collections import Counter
from datetime import date
from pathlib import Path
import json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener.technical_research import sha256,write_new
MARKET=Path("/var/lib/ashare-generic-research-work/issue-6841906624/output")
EVIDENCE=Path("/var/lib/ashare-generic-research-work/issue-6850040488/output")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def main():
    mi=MARKET/"market-build-receipts.json";si=EVIDENCE/"candidate-receipt-index.json";tp=EVIDENCE/"refresh-targets.json"
    hashes={mi:"115590a2eb08684dde5fe5a013a98310bd572f824e7bbc5864e181bb8332370a",
        si:"474f435557d508ad1dc4e283b1e27d5d248b23be5b291218634fdaf010f9d82e",
        tp:"b5ae9d6735110e87bbcda9ea4ea6af95d27f252c15aff1c369be057da6c5a7af"}
    for p,h in hashes.items():need(sha256(p)==h,"index identity")
    markets=read(mi);names=read(si);targets=read(tp)
    need(len(markets)==len(names)==223 and markets.keys()==names.keys(),"session scope")
    unresolved=targets["unresolved_codes"];missing=targets["missing_codes"]
    need(len(unresolved)==39 and len(missing)==23 and set(missing)<=set(unresolved),"refresh scope")
    db=bt04.connect(OUT);counts=Counter();daily={};review={};postpublish=Counter();review_codes=set()
    try:
        for ds in sorted(markets):
            d=date.fromisoformat(ds);rel=f"year=2026/month={d.month:02d}/day={d:%Y%m%d}"
            mr=MARKET/"market";mp=mr/rel/"manifest.json"
            sp=EVIDENCE/"namechange-candidates"/rel/"manifest.json"
            need(sha256(mp)==markets[ds] and sha256(sp)==names[ds],"partition receipt identity")
            m=read(mp);n=read(sp);f=bt04.output_file(mr,mp.parent,m["outputs"]["market"],"market")
            sf=sp.parent/n["file"]
            need(sf.name=="namechange-evidence.parquet" and sf.resolve()==sf.absolute() and sha256(sf)==n["sha256"],"sidecar identity")
            need(n["market_sha256"]==m["outputs"]["market"]["sha256"] and n["market_receipt_sha256"]==markets[ds],"paired lineage")
            rows=db.execute("""WITH p AS (
                SELECT ts_code,trade_date,up_limit,down_limit,limits_valid
                FROM read_parquet(?,hive_partitioning=false) WHERE regexp_full_match(ts_code,?)
                ), q AS (SELECT * FROM read_parquet(?,hive_partitioning=false))
                SELECT p.ts_code,p.trade_date,q.candidate_status,
                    CASE WHEN NOT p.limits_valid OR p.up_limit+p.down_limit<=0 THEN 'INVALID'
                         WHEN abs((p.up_limit-p.down_limit)-0.05*(p.up_limit+p.down_limit))<=0.021
                          AND abs((p.up_limit-p.down_limit)-0.10*(p.up_limit+p.down_limit))<=0.021 THEN 'AMBIGUOUS'
                         WHEN abs((p.up_limit-p.down_limit)-0.05*(p.up_limit+p.down_limit))<=0.021 THEN 'FIVE_PERCENT_BAND'
                         WHEN abs((p.up_limit-p.down_limit)-0.10*(p.up_limit+p.down_limit))<=0.021 THEN 'TEN_PERCENT_BAND'
                         ELSE 'OTHER_BAND' END,
                    q.st_certified,q.entry_eligible
                FROM p FULL JOIN q USING(ts_code,trade_date)""",[str(f),bt04.MAIN_SQL,str(sf)]).fetchall()
            need(len(rows)==n["rows"] and len({r[0] for r in rows})==len(rows),"join grain")
            dc=Counter();period="BEFORE_RULE_CHANGE" if d<date(2026,7,6) else "AFTER_RULE_CHANGE"
            for c,t,status,band,certified,eligible in rows:
                need(c and t==d and status and certified is False and eligible is False,"unexpected eligibility or grain")
                key=period+"."+status+"."+band
                dc[key]+=1
                if d>date(2026,11,24):postpublish[status]+=1
                reason=None
                if period=="BEFORE_RULE_CHANGE" and status=="NORMAL_NAME_CANDIDATE" and band=="FIVE_PERCENT_BAND":
                    reason="NORMAL_NAME_WITH_FIVE_PERCENT_BAND"
                elif period=="AFTER_RULE_CHANGE" and band=="FIVE_PERCENT_BAND":
                    reason="FIVE_PERCENT_BAND_AFTER_RULE_CHANGE"
                # A ten-percent band cannot establish non-ST; risk candidate includes delisting.
                if reason:
                    review_codes.add(c);review[c+"_"+d.strftime("%Y%m%d")]={"reason":reason,"candidate_status":status,"band":band}
            counts.update(dc);daily[ds]=dict(dc)
        need(sum(counts.values())==710764,"total rows")
    finally:db.close()
    for p,h in hashes.items():need(sha256(p)==h,"input changed")
    # Announcement date filters are supported, but full-market response and truncation need provider preflight.
    # Start from the first day of November to overlap the archive publication date.
    plan={"schema":"oos-namechange-refresh-plan-v1","target_codes":sorted(unresolved),
        "missing_codes":sorted(missing),"limit_review_codes":sorted(review_codes),
        "announcement_windows":[{"start_date":"20261101","end_date":"20261130"},{"start_date":"20261201","end_date":"20261204"}],
        "provider_preflight_required":True,"capture_time_certified":False,"formal_backtest_ready":False,
        "source_snapshot_sha256":"45e5166003991ee5e134297430b9a1d248154c28f1f7f56af55a5c657a5fd52d"}
    detail=OUT/"namechange-limit-crosscheck.json";write_new(detail,{"daily":daily,"review":review,"post_publish":dict(postpublish)})
    pp=OUT/"namechange-refresh-plan.json";write_new(pp,plan)
    write_new(OUT/"report.json",{"status":"OOS_NAMECHANGE_LIMIT_CROSSCHECK_NOT_CERTIFIED","formal_backtest_ready":False,
        "mainboard_rows":710764,"classification":dict(counts),"post_publish_rows":dict(postpublish),
        "unresolved_codes":39,"missing_codes":23,"limit_review_rows":len(review),"limit_review_codes":len(review_codes),
        "refresh_plan_sha256":sha256(pp),"detail_sha256":sha256(detail),"st_certified_rows":0,"api_requests":0})
if __name__=="__main__":main()
