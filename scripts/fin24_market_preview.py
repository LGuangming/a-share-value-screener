"""FIN24-D10B: market-only review against an explicitly frozen FIN21 finance base.

This output is NOT FIN21/FIN24 and cannot be staged or activated by FIN24-B.
It reuses pinned financial selections and recalculates only market-dependent
values from the exact committed session. No full financial reprocessing.
"""
import argparse
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import tempfile
try:
    from . import fin20_archive as a
    from . import fin21_latest as latest
    from .fin21_acceptance import load
    from . import fin24_postgres_sync as s
except ImportError:
    import fin20_archive as a
    import fin21_latest as latest
    from fin21_acceptance import load
    import fin24_postgres_sync as s

# Same market formulas as FIN21, retaining the previous selected equity and
# cached latest report inputs. Newly observed market-only codes are explicit.
def build_view(con,day):
    con.execute("""CREATE TEMP TABLE market_preview AS WITH universe AS (
        SELECT code FROM base_metrics UNION
        SELECT ts_code FROM daily_prices WHERE regexp_full_match(ts_code,?) UNION
        SELECT ts_code FROM daily_basic WHERE regexp_full_match(ts_code,?)
    ), inputs AS (
        SELECT u.code,?::DATE market_date,f.period,f.selection_status,
          f.code IS NOT NULL AS cached_financial_code,
          CASE WHEN isfinite(p."close") AND p."close">0 THEN p."close" END close_cny,
          CASE WHEN isfinite(b.total_mv) AND b.total_mv>0 THEN b.total_mv*10000 END market_cap_cny,
          CASE WHEN isfinite(b.total_share) AND b.total_share>0 THEN b.total_share*10000 END market_shares,
          CASE WHEN isfinite(b.pb) THEN b.pb END provider_pb,
          CASE WHEN isfinite(b.pe_ttm) THEN b.pe_ttm END provider_pe_ttm,
          p.ts_code IS NOT NULL has_price,b.ts_code IS NOT NULL has_daily_basic,
          v.parent_equity_cny,f.ncav,f.parent_profit_ttm,f.fcf_ttm
        FROM universe u LEFT JOIN base_metrics f USING(code)
        LEFT JOIN base_valuation v USING(code)
        LEFT JOIN daily_prices p ON p.ts_code=u.code
        LEFT JOIN daily_basic b ON b.ts_code=u.code)
        SELECT *,date_diff('day',try_strptime(period,'%Y%m%d')::DATE,market_date) report_age_days,
          CASE WHEN market_cap_cny>0 AND parent_equity_cny>0 THEN market_cap_cny/parent_equity_cny END pb_cap_to_reported_equity,
          CASE WHEN market_cap_cny>0 AND parent_profit_ttm>0 THEN market_cap_cny/parent_profit_ttm END pe_latest_ttm,
          CASE WHEN market_cap_cny>0 AND ncav>0 THEN market_cap_cny/ncav END cap_to_positive_ncav,
          CASE WHEN market_cap_cny>0 AND fcf_ttm IS NOT NULL THEN fcf_ttm/market_cap_cny END fcf_yield,
          CASE WHEN NOT has_price THEN 'no_same_day_price'
               WHEN NOT has_daily_basic THEN 'no_same_day_valuation'
               WHEN close_cny IS NULL OR market_cap_cny IS NULL OR market_shares IS NULL THEN 'invalid_market_inputs'
               ELSE 'market_inputs_present' END market_status
        FROM inputs""",[latest.CODE_PATTERN,latest.CODE_PATTERN,day])

def build(base,approve,raw,day,output):
    base,raw,output=(p.resolve() for p in (base,raw,output))
    a.separate(output,base,raw)
    doc=load(base,approve)
    day=date.fromisoformat(s.iso(day))
    s.require(day>=date.fromisoformat(doc["market_date"]),"market day cannot go backward")
    s.require(doc["formula_version"]==latest.VERSION,"unapproved FIN21 formula")
    output.parent.mkdir(parents=True,exist_ok=True)
    tmp=Path(tempfile.mkdtemp(prefix=".fin24-market-preview-",dir=output.parent))
    with closing(a.connection()) as con:
        for name,table in (("base_metrics","financial_metrics"),("base_valuation","valuation_metrics")):
            con.execute("CREATE TEMP TABLE "+name+" AS SELECT * FROM read_parquet(?)",[str(base/(table+".parquet"))])
            n,u=con.execute("SELECT count(*),count(DISTINCT code) FROM "+name).fetchone()
            s.require(n==u==doc["codes"],"cached FIN21 code grain")
        s.require(con.execute("SELECT count(*) FROM ((SELECT code FROM base_metrics EXCEPT SELECT code FROM base_valuation) UNION ALL (SELECT code FROM base_valuation EXCEPT SELECT code FROM base_metrics))").fetchone()[0]==0,"cached code grid")
        evidence=latest.market_views(con,raw,day)
        build_view(con,day)
        path=tmp/"market_preview.parquet"
        con.execute("COPY (SELECT * FROM market_preview ORDER BY code) TO "+a.literal(path)+" (FORMAT PARQUET,COMPRESSION ZSTD)")
        n,u,added,missing_price=con.execute("""SELECT count(*),count(DISTINCT code),
            count(*) FILTER(WHERE NOT cached_financial_code),count(*) FILTER(WHERE NOT has_price)
            FROM market_preview""").fetchone()
        s.require(n==u and n>=doc["codes"],"preview grain")
        s.require(con.execute("SELECT count(*) FROM ((SELECT * FROM market_preview EXCEPT ALL SELECT * FROM read_parquet(?)) UNION ALL (SELECT * FROM read_parquet(?) EXCEPT ALL SELECT * FROM market_preview))",[str(path),str(path)]).fetchone()[0]==0,"preview output mismatch")
        statuses=con.execute("SELECT market_status,count(*) FROM market_preview GROUP BY 1 ORDER BY 1").fetchall()
    load(base,approve)
    for rel,info in evidence.items():a.check(a.safe(raw,rel),info)
    report={"state":"fin24-frozen-finance-market-preview-v1","financial_cutoff":doc["asof"],
        "base_market_date":doc["market_date"],"market_date":day.isoformat(),"base_fin21_sha256":approve,
        "source_fin20_sha256":doc["snapshot_manifest_sha256"],"formula_version":doc["formula_version"],
        "codes":n,"new_market_codes_without_cached_finance":added,"missing_same_day_price":missing_price,
        "market_status_counts":dict(statuses),"market_evidence":evidence,
        "files":{"market_preview.parquet":a.file_info(path)},
        "financial_recomputed":False,"financial_freshness_certified":False,
        "eligible_for_fin24_activation":False,"production_published":False,"pit_certified":False}
    (tmp/"manifest.json").write_text(json.dumps(report,indent=2)+"\n")
    s.require(not output.exists(),"output appeared")
    tmp.rename(output)
    print(json.dumps(report,indent=2))
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("base","raw","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--base-sha",required=True);p.add_argument("--market-day",required=True)
    x=p.parse_args()
    build(x.base,x.base_sha,x.raw,x.market_day,x.output)
if __name__=="__main__":main()
