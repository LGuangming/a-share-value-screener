"""FIN22-A: bounded retrospective evidence audit, never a historical factor feed."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import tempfile
import os

try:
    from . import fin20_archive as archive, fin21_latest as latest
    from .fin19_standardize import day, digest
except ImportError:
    import fin20_archive as archive
    import fin21_latest as latest
    from fin19_standardize import day, digest

SCHEMA = "fin22-historical-evidence-v1"
APIS = ("balancesheet", "income", "cashflow")


def classify(n, candidate, flags, comp_type, end_type, calendar_n, actual,
             lineage_n, source_n, cutoff):
    """A unique dated observation is only a candidate, not proof of PIT."""
    if n != 1:
        return "multiple_payloads_review"
    if not lineage_n or not source_n:
        return "missing_lineage"
    f = json.loads(flags)
    if not isinstance(f, list) or not all(isinstance(x, str) for x in f):
        raise ValueError("invalid ledger flags")
    if "updated_version_lineage_unverified" in f:
        return "revision_lineage_unverified"
    if not comp_type or not end_type:
        return "unknown_statement_type"
    d = day(candidate)
    if not d or any(x in f for x in ("invalid_period", "invalid_version_date", "invalid_code")):
        return "invalid_version_date"
    if d >= cutoff:
        return "not_available_prior_day"
    if calendar_n != 1:
        return "missing_calendar" if calendar_n == 0 else "conflicting_calendar"
    if actual != candidate:
        return "calendar_date_mismatch"
    if "missing_core" in f:
        return "missing_core"
    if any(x in f for x in ("negative_assets_or_liabilities", "balance_equation_anomaly")):
        return "accounting_anomaly"
    return "dated_candidate_not_pit_certified"


def audit(con, start, end, cutoff):
    if not (date(2018, 1, 1) <= start <= end <= cutoff and (end-start).days <= 366):
        raise ValueError("use a bounded report-period range of at most 367 days")
    lo, hi = (d.strftime("%Y%m%d") for d in (start, end))
    # Multiple payloads are conservatively blocked, even if some were dated
    # later than cutoff. This is a retrospective diagnostic, not a causal selector.
    cur = con.execute("""
        WITH v AS (
          SELECT id, api, code, period, candidate_date, flags, comp_type, end_type
          FROM versions
          WHERE report_type='1' AND api IN ('balancesheet','income','cashflow')
            AND period BETWEEN ? AND ? AND regexp_full_match(code, ?)
        ), l AS (
          SELECT v.id, count(s.id) AS lineage_n, count(DISTINCT s.id) AS source_n
          FROM v JOIN lineage l ON v.id=l.version_id
          JOIN sources s ON s.id=l.source_id AND s.api=v.api GROUP BY v.id
        ), g AS (
          SELECT v.code, v.period, v.api, count(*) AS n,
            min(v.candidate_date) candidate, min(v.flags) flags,
            min(v.comp_type) comp_type, min(v.end_type) end_type,
            coalesce(sum(l.lineage_n),0) lineage_n,
            coalesce(sum(l.source_n),0) source_n
          FROM v LEFT JOIN l ON v.id=l.id GROUP BY v.code,v.period,v.api
        ), c AS (
          SELECT code,period,count(DISTINCT actual_date) calendar_n,
            min(actual_date) actual FROM calendar
          WHERE period BETWEEN ? AND ? GROUP BY code,period
        )
        SELECT g.code,g.period,g.api,g.n,g.candidate,g.flags,g.comp_type,g.end_type,
          coalesce(c.calendar_n,0),c.actual,g.lineage_n,g.source_n
        FROM g LEFT JOIN c ON g.code=c.code AND g.period=c.period
        ORDER BY g.code,g.period,g.api
    """, [lo, hi, latest.CODE_PATTERN, lo, hi])
    counts = Counter()
    by_api = defaultdict(Counter)
    samples = defaultdict(list)
    observed = 0
    payloads = 0
    while True:
        rows = cur.fetchmany(2048)
        if not rows:
            break
        for code, period, api, n, *args in rows:
            status = classify(n, *args, cutoff)
            observed += 1
            payloads += n
            counts[status] += 1
            by_api[api][status] += 1
            if len(samples[status]) < 10:
                samples[status].append({"code": code, "period": period,
                                        "api": api, "payload_count": n})
    if not observed:
        raise ValueError("no observed consolidated statement groups in requested range")
    return {"observed_groups": observed, "observed_payloads": payloads,
            "status_counts": dict(counts), "by_api": dict(by_api),
            "examples": dict(samples), "scope": "observed_groups_only",
            "missing_group_coverage_certified": False}


def build(snapshot, raw, approve, output, start, end, cutoff):
    snapshot, raw, output = (p.resolve() for p in (snapshot, raw, output))
    archive.separate(output, snapshot, raw)
    doc = latest.snapshot(snapshot, raw, approve)
    if cutoff > date.fromisoformat(doc["asof"]):
        raise ValueError("cutoff after source snapshot")
    with closing(archive.connection()) as con:
        for name in ("versions", "lineage", "sources", "calendar"):
            latest.view(con, snapshot, doc, "ledger", name)
        result = audit(con, start, end, cutoff)
    # Verify used source partitions and manifest again after query.
    for name in ("versions", "lineage", "sources", "calendar"):
        for part in doc["layers"]["ledger"]["tables"][name]["partitions"]:
            for f in part["files"]:
                archive.check(archive.safe(snapshot, f["path"]), f)
    if digest(snapshot/"manifest.json") != approve:
        raise ValueError("source manifest changed during read")
    report = dict(result, schema=SCHEMA, state="historical_evidence_research_only",
                  source_manifest_sha256=approve, source_snapshot_asof=doc["asof"],
                  report_period_start=start.isoformat(), report_period_end=end.isoformat(),
                  signal_day=cutoff.isoformat(), pit_certified=False,
                  formal_backtest_ready=False, production_published=False)
    # Atomic no-overwrite publication; output parent must already exist.
    fd, name = tempfile.mkstemp(prefix=".fin22-", dir=output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.link(name, output)
    finally:
        os.unlink(name)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("snapshot", "raw", "output"):
        p.add_argument("--"+key, type=Path, required=True)
    p.add_argument("--approve", required=True)
    for key in ("period-start", "period-end", "signal-day"):
        p.add_argument("--"+key, type=date.fromisoformat, required=True)
    a = p.parse_args()
    report = build(a.snapshot, a.raw, a.approve, a.output,
                   a.period_start, a.period_end, a.signal_day)
    print(json.dumps({"schema": SCHEMA, "observed_groups": report["observed_groups"],
                      "status_counts": report["status_counts"],
                      "formal_backtest_ready": False}, sort_keys=True))


if __name__ == "__main__":
    main()
