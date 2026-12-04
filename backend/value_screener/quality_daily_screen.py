"""Independent daily quality momentum snapshot using verified market archive."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from .technical_daily_screen import market_universe, load_window
from .quality_momentum import calculate, market_factors, comparable_period, QUALITY, VERSION
from .archive_paths import RAW_PREFIX
from .archive_storage import duckdb_connection, local_config, archive_driver
from .neon_archive import StorageConfig, s3_client
from .phase2_market import put_manifest
from .local_archive import archive_lock

POINTER = RAW_PREFIX + "/_research/quality-momentum-daily/latest.json"


def financial_inputs(day, codes):
    """Use exactly the comparable period and strictly prior disclosure dates."""
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row,
                         connect_timeout=15, options="-c default_transaction_read_only=on") as db:
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            rows = db.execute("""SELECT p.ts_code,p.raw AS quote,
                b.metrics AS balance,b.end_date AS report_date,b.disclosed_at AS ann_date,
                i.metrics AS income,i.end_date AS income_end_date,
                c.metrics AS cashflow,c.end_date AS cashflow_end_date
                FROM daily_prices p
                LEFT JOIN LATERAL (
                    SELECT metrics,end_date,disclosed_at FROM financial_reports f
                    WHERE f.ts_code=p.ts_code AND f.kind='balancesheet'
                      AND f.end_date=%s AND f.disclosed_at<p.trade_date
                    ORDER BY f.disclosed_at DESC LIMIT 1
                ) b ON true
                LEFT JOIN LATERAL (
                    SELECT metrics,end_date FROM financial_reports f
                    WHERE f.ts_code=p.ts_code AND f.kind='income'
                      AND f.end_date=%s AND f.disclosed_at<p.trade_date
                    ORDER BY f.disclosed_at DESC LIMIT 1
                ) i ON true
                LEFT JOIN LATERAL (
                    SELECT metrics,end_date FROM financial_reports f
                    WHERE f.ts_code=p.ts_code AND f.kind='cashflow'
                      AND f.end_date=%s AND f.disclosed_at<p.trade_date
                    ORDER BY f.disclosed_at DESC LIMIT 1
                ) c ON true
                WHERE p.trade_date=%s AND p.ts_code=ANY(%s)""",
                (comparable_period(day),)*3+(day,list(codes))).fetchall()
    return {r["ts_code"]:r for r in rows}


def build(publish=False):
    end, universe = market_universe()
    cfg = StorageConfig.from_environment()
    s3 = s3_client(cfg)
    with TemporaryDirectory(prefix="quality-daily-") as tmp:
        dates, paths, sources = load_window(s3,cfg.bucket,end,Path(tmp))
        metadata = {c:r for c,r in universe.items() if r["list_date"]<=dates[0]}
        with duckdb_connection() as db:
            result = db.execute("""SELECT p.ts_code,p.trade_date,p.close,p.vol,p.amount,f.adj_factor
                FROM read_parquet(?) p LEFT JOIN read_parquet(?) f USING(ts_code,trade_date)
                WHERE p.trade_date BETWEEN ? AND ? ORDER BY p.ts_code,p.trade_date""",
                [paths["daily_prices"],paths["adj_factor"],dates[-61],end])
            def stream():
                while batch := result.fetchmany(4096):
                    yield from batch
            market = market_factors(stream(),metadata,dates)
        inputs = financial_inputs(end,metadata)
        rows, coverage = calculate(end,metadata,market,inputs)
    if market_universe() != (end,universe):
        raise RuntimeError("Market snapshot changed during quality calculation")
    snapshot = {"schema":"quality-momentum-daily-v1","status":"research_preview",
                "strategy":QUALITY,"version":VERSION,"trade_date":end.isoformat(),
                "report_date":comparable_period(end).isoformat(),"coverage":coverage,
                "rows":rows,"sources":sources,"financial_source":"postgresql_financial_reports"}
    json.dumps(snapshot,allow_nan=False)
    if publish:
        put_manifest(s3,cfg.bucket,POINTER,snapshot)
    print(json.dumps({"status":"published" if publish else "dry_run",
        "trade_date":snapshot["trade_date"],"coverage":coverage,"candidate_count":len(rows)},
        ensure_ascii=False),flush=True)
    return snapshot


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--publish",action="store_true")
    p.add_argument("--pipeline-lock-held",action="store_true",help=argparse.SUPPRESS)
    a=p.parse_args()
    if archive_driver()!="local":
        raise RuntimeError("Quality daily screen requires local archive")
    if a.pipeline_lock_held:
        build(a.publish)
    else:
        root,_=local_config()
        with archive_lock(root,"pipeline"):
            build(a.publish)


if __name__=="__main__":
    main()
