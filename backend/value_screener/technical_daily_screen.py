"""Latest-session research screen, using the existing BT05 signal engine.

No order execution, performance publication, schema changes, or Net-Net writes.
The archive pointer is replaced only after a complete, verified calculation.
"""
from __future__ import annotations
import argparse
from datetime import date, datetime
from math import isfinite
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from .archive_paths import RAW_PREFIX
from .archive_storage import duckdb_connection, local_config, archive_driver
from .backtest_engine import Bar
from .technical_strategies import (
    Observation, TechnicalConfig, TREND, REVERSAL, MAINBOARD, generate_signals,
)
from .neon_archive import StorageConfig, s3_client, verify_object
from .phase2_market import get_optional_json, put_manifest
from .local_archive import archive_lock
from .raw_incremental import FIELDS

WINDOW = 120
SCHEMA = "technical-daily-screen-v1"
POINTER = RAW_PREFIX + "/_research/technical-daily/latest.json"
SHA = re.compile(r"[a-f0-9]{64}\Z")


def month_parts(s3, bucket, dataset, year, month, end):
    root = f"{RAW_PREFIX}/{dataset}/year={year}/month={month:02d}"
    doc = get_optional_json(s3, bucket, root + "/reader.manifest.json")
    if not doc:
        raise RuntimeError(f"Missing verified monthly reader: {dataset} {year}-{month:02d}")
    days = [date.fromisoformat(x) for x in doc["dates"]]
    expected = [date.fromisoformat(x) for x in doc["expected_dates"]]
    missing = [date.fromisoformat(x) for x in doc["missing_dates"]]
    through = date.fromisoformat(doc["through"])
    sha = doc["sha256"]
    if (doc.get("format_version") != 1 or doc.get("status") != "verified_month_reader"
            or doc.get("dataset") != dataset or doc.get("year") != year
            or doc.get("month") != f"{month:02d}" or doc.get("fields") != list(FIELDS[dataset])
            or not days or days != sorted(set(days)) or expected != sorted(set(expected))
            or any(d.year != year or d.month != month or d > through for d in expected)
            or not set(days) <= set(expected) or sorted(set(expected)-set(days)) != missing
            or through.year != year or through.month != month
            or not isinstance(sha, str) or not SHA.fullmatch(sha)
            or doc.get("object_key") != root + f"/reader/sha256={sha}.parquet"
            or type(doc.get("bytes")) is not int or not 0 < doc["bytes"] <= 16*1024*1024
            or type(doc.get("rows")) is not int or doc["rows"] <= 0
            or any(d <= end for d in missing)):
        raise RuntimeError(f"Unverified or incomplete month: {dataset} {year}-{month:02d}")
    # Prior months must cover the full calendar month, not an old partial pointer.
    from calendar import monthrange
    required = min(end, date(year, month, monthrange(year, month)[1]))
    if through < required:
        raise RuntimeError(f"Monthly pointer not finalized: {dataset} {year}-{month:02d}")
    return doc, [d for d in days if d <= end]


def load_window(s3, bucket, end, scratch):
    dates = []
    paths = {k: [] for k in ("daily_prices", "adj_factor")}
    sources = []
    year, month = end.year, end.month
    while len(dates) < WINDOW:
        if year < 2026:
            raise RuntimeError("MVP requires 120 sessions in incremental archive (2026 onward)")
        pair = {k: month_parts(s3, bucket, k, year, month, end) for k in paths}
        if pair["daily_prices"][1] != pair["adj_factor"][1]:
            raise RuntimeError("Price/factor market calendars disagree")
        dates = pair["daily_prices"][1] + dates
        for k, (doc, _) in pair.items():
            path = scratch / f"{k}-{year}-{month:02d}.parquet"
            verify_object(s3, bucket, doc["object_key"], doc["bytes"], doc["sha256"], path)
            paths[k].append(str(path))
            sources.append({"dataset": k, "month": f"{year}-{month:02d}", "sha256": doc["sha256"]})
            with duckdb_connection() as db:
                count, unique = db.execute(
                    "SELECT count(*),count(DISTINCT (ts_code,trade_date)) FROM read_parquet(?)",
                    [str(path)]).fetchone()
                actual = [d[0].isoformat() for d in db.execute(
                    "SELECT DISTINCT trade_date FROM read_parquet(?) ORDER BY trade_date",
                    [str(path)]).fetchall()]
            if count != doc["rows"] or unique != count or actual != doc["dates"]:
                raise RuntimeError("Monthly parquet does not reconcile to manifest")
        year, month = (year-1,12) if month == 1 else (year,month-1)
    if dates != sorted(set(dates)) or dates[-1] != end:
        raise RuntimeError("Market calendar does not reach latest successful refresh")
    return dates[-WINDOW:], paths, sources


def scan_rows(rows, metadata, dates):
    """Input rows ordered by code/date, raw Tushare units (amount in kCNY)."""
    cfg = TechnicalConfig()
    index = {d:i for i,d in enumerate(dates)}
    end = dates[-1]
    groups = {TREND: [], REVERSAL: []}
    seen = set()
    tails = {}
    last = {}
    latest_prices = {}

    def observations():
        for code, day, o, h, l, c, vol, amount, factor in rows:
            if code not in metadata or day not in index:
                continue
            i = index[day]
            if i <= last.get(code, -1):
                raise RuntimeError("Duplicate or unordered technical observation")
            tails[code] = tails.get(code, 0) if last.get(code, -2) == i-1 else 0
            last[code] = i
            if day == end:
                seen.add(code)
            try:
                b = Bar(code, day, float(o), float(h), float(l), float(c), float(vol))
                f, a = float(factor), float(amount)*1000
                if not (isfinite(f) and f > 0 and isfinite(a) and a >= 0 and b.volume > 0):
                    raise ValueError("Invalid factor, amount or volume")
            except (TypeError, ValueError, OverflowError):
                tails[code] = 0
                continue  # next valid session creates a calendar gap in engine
            tails[code] += 1
            if day == end:
                latest_prices[code] = (b.close, f)
            # Current universe is used ONLY on signal day, never as historical PIT evidence.
            yield Observation(b, f, a, day == end, WINDOW, i)

    for s in generate_signals(observations(), cfg):
        if s.day != end:
            continue
        p = s.factors
        raw, factor = latest_prices[s.ts_code]
        identity = metadata[s.ts_code]
        groups[s.strategy_id].append({
            "ts_code": s.ts_code, "name": identity["name"], "industry": identity["industry"],
            "price": raw, "score": s.score,
            "ma20": p.ma20/factor if p.ma20 is not None else None,
            "ma50": p.ma_slow/factor if p.ma_slow is not None else None,
            "rsi14": p.rsi14, "prior_return": s.prior_return, "prior_rsi": s.prior_rsi,
            "prior_bias": s.prior_bias, "amount20_yuan": p.amount20,
        })
    for values in groups.values():
        values.sort(key=lambda r:(-r["score"],r["ts_code"]))
    ready = {
        TREND: sum(last.get(c)==WINDOW-1 and tails[c]>=cfg.ma_slow for c in tails),
        REVERSAL: sum(last.get(c)==WINDOW-1 and tails[c]>=21 for c in tails),
    }
    if not all(ready.values()):
        raise RuntimeError("No stocks have sufficient verified history; refuse empty publication")
    return groups, {"eligible":len(metadata), "observed_today":len(seen), "ready":ready}


def market_universe():
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row,
                         connect_timeout=15, options="-c default_transaction_read_only=on") as db:
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            run = db.execute("""SELECT trade_date FROM job_runs
                WHERE job_type='market_refresh' AND status='success'
                ORDER BY trade_date DESC,finished_at DESC LIMIT 1""").fetchone()
            if not run or run["trade_date"] > datetime.now(ZoneInfo("Asia/Shanghai")).date():
                raise RuntimeError("No completed market refresh")
            day = run["trade_date"]
            rows = db.execute("""SELECT s.ts_code,s.name,s.industry,s.list_date
                FROM stocks s JOIN daily_prices p ON p.ts_code=s.ts_code
                WHERE p.trade_date=%s AND s.market='主板' AND NOT s.is_st
                AND s.list_date IS NOT NULL""", (day,)).fetchall()
    return day, {r["ts_code"]:r for r in rows if MAINBOARD.fullmatch(r["ts_code"])}


def build(publish=False):
    end, universe = market_universe()
    cfg = StorageConfig.from_environment()
    s3 = s3_client(cfg)
    with TemporaryDirectory(prefix="technical-daily-") as tmp:
        dates, paths, sources = load_window(s3,cfg.bucket,end,Path(tmp))
        metadata = {c:r for c,r in universe.items() if r["list_date"]<=dates[0]}
        if not metadata:
            raise RuntimeError("No currently eligible mainboard stocks with verified listing age")
        with duckdb_connection() as db:
            result = db.execute("""SELECT p.ts_code,p.trade_date,p.open,p.high,p.low,p.close,
                p.vol,p.amount,f.adj_factor FROM read_parquet(?) p
                LEFT JOIN read_parquet(?) f USING(ts_code,trade_date)
                WHERE p.trade_date BETWEEN ? AND ? ORDER BY p.ts_code,p.trade_date""",
                [paths["daily_prices"], paths["adj_factor"], dates[0], end])
            def stream():
                while batch := result.fetchmany(4096):
                    yield from batch
            groups, coverage = scan_rows(stream(),metadata,dates)
    if market_universe() != (end, universe):
        raise RuntimeError("Market snapshot changed during technical calculation")
    snapshot = {"schema":SCHEMA, "status":"research_preview", "trade_date":end.isoformat(),
                "window_start":dates[0].isoformat(), "sessions":WINDOW,
                "coverage":coverage, "strategies":groups, "sources":sources}
    # Explicit allow_nan=False before publication.
    json.dumps(snapshot, allow_nan=False)
    if publish:
        put_manifest(s3,cfg.bucket,POINTER,snapshot)
    print(json.dumps({"status":"published" if publish else "dry_run",
        "trade_date":snapshot["trade_date"],"coverage":coverage,
        "candidate_counts":{k:len(v) for k,v in groups.items()}},ensure_ascii=False),flush=True)
    return snapshot


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--publish",action="store_true")
    p.add_argument("--pipeline-lock-held",action="store_true",help=argparse.SUPPRESS)
    a = p.parse_args()
    if archive_driver() != "local":
        raise RuntimeError("Technical daily screen requires the local VPS archive")
    def run():
        build(a.publish)
        if a.publish:
            # The existing authorized technical service may invoke this module directly.
            # Quality has an independent pointer; never roll back the two technical results.
            from .quality_daily_screen import build as build_quality
            try:
                build_quality(publish=True)
            except Exception as exc:
                print("QUALITY_SCREEN_FAILED; previous quality snapshot retained: "+type(exc).__name__,flush=True)
    if a.pipeline_lock_held:
        run()
    else:
        root,_ = local_config()
        with archive_lock(root,"pipeline"):
            run()


if __name__ == "__main__":
    main()
