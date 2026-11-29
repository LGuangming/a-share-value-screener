# FIN21 latest financial research data

Input: explicit FIN20 published local snapshot manifest SHA256 and canonical raw
archive. Verify every manifest-listed file, logical row hash and existing raw
reference before reading. No SQLite source database, network, PostgreSQL,
production Compose or archive metadata writes.

Latest period is max observed 2020+ report period per mainboard code pattern
at the FIN20 collection cutoff, even if the newest report is incomplete.
Multiple company types at that period are blocked, no older-period fallback.
The union with same-session mainboard price/basic codes preserves new securities
without a financial observation, and old financial codes without market data.
This is not a certified listing or tradability universe.

Output is seven ZSTD Parquet tables: financial_statements (one row per
code/API, selection and field decisions), statement_versions (all actual selected
source payloads with original version IDs), financial_metric_detail (28 metrics
with status and recipe inputs), financial_metrics (wide with metric status
columns), valuation_metrics (exact committed same-session close/market cap/
shares, provider PB/PE and independent cap-based ratios), financial_quality
(quality counts and checks), strategy_inputs (financial/valuation availability,
never buy signals). Parent equity uses explicit-type consensus/partial consensus
and carries field status and version IDs. Independent PB is current market cap
divided by latest observed reported parent equity, not close divided by historical
share-proxy BVPS. Market-cap and share units convert from ten thousand to yuan
and shares. No security-level fill. Market values are selected at the newest
observed commit <= snapshot cutoff, or an explicitly requested committed day.
All five committed dataset manifests and payload hashes are checked, with
price/basic grain checks. The newest observed marker failing verification blocks
the run; it does not prove independent calendar completeness. Finance versions
collected later than market day may be included, so this is NEVER a historical
as-of dataset.

Each output is read back and checked by bidirectional EXCEPT ALL; grain checks,
source rehash, and output file SHA256 are mandatory. New staging path only.
Full real-data runtime and memory acceptance remain necessary. Website database
comparison and production integration are later stages (FIN21-H/FIN24).
Do not delete FIN19 inputs until downstream reader acceptance and separate cleanup
authorization. No PIT certification.

Run after CI passes:

```bash
PY=/opt/ashare-research-runtime/bin/python
RAW=/opt/ashare/archive/a-share-backtest/01_raw_data
SNAP=/opt/ashare/archive/a-share-backtest/financial_snapshots/snapshot=2026-11-28-bbac0c9b8963ade0
APPROVE=bbac0c9b8963ade0f935a95123b54963abc2210214b536464a94cfb1baf50cd7
"$PY" -m unittest discover -s tests -p test_fin21_latest.py -v
/usr/bin/time -v "$PY" -u scripts/fin21_latest.py \
  --snapshot "$SNAP" --raw "$RAW" --approve "$APPROVE" \
  --output /opt/ashare/backtest/fin21-latest-staged-v1
```

Inspect manifest statistics, output hashes, selected market date, report period
distribution, missing market rows, metric coverage, and quality exceptions.
No automatic archive publication or live-site data change.


## FIN21-P1 performance acceptance

Real baseline revision fe2e2df, snapshot bbac0c9b8963ade0, market 2026-11-27:
3,431 codes, seven output files (7 MiB), 4:11:18 wall time, 429548 KiB peak RSS.
The baseline manifest hash is
0bffd2aa27b0ccf4b030f57c6fc08b067143619e250669c9590f5f2024f264e3.
The prior run did not instrument individual SQL statements, so a confirmed
root cause or speedup cannot be inferred from wall time alone.

P1 changes tuple equality joins into explicit equi-joins, materializes latest
history subsets and expands selected statement version IDs before joining the
large raw payload relation. Financial formulas, columns, code scope, missing
values and output grain are unchanged. FIN20 full logical verification and
source rehash remain mandatory; memory cap and single thread remain unchanged.
FIN21_PHASE messages report wall-clock seconds; phase_seconds in the new
manifest records the timings. Reference mode is for tests only.

Build into a NEW directory with --market-day 2026-11-27 and the identical
approved FIN20 snapshot. Compare both verified manifests, source/market
identity, statistics, exact schema and full bidirectional EXCEPT ALL for
all seven outputs using scripts/fin21_acceptance.py compare. Any mismatch
blocks acceptance; do not overwrite the real baseline. CI uses a synthetic
reference and optimized comparison, not a VPS performance claim.

scripts/fin21_acceptance.py diagnose --root OUTPUT --approve OUTPUT_SHA
--output NEW_DIRECTORY emits an exception worklist, metric-level non-ok
statuses and accounting check details. It never declares missing prices
to be missing data, nor infers delisting, ST or suspension. Calendar-quarter
comparison is a review benchmark, not a filing deadline. The diagnostic
accounting table retains all checks for flagged codes, not just failures.
Listing/security evidence reconciliation remains separate.

Targets (not measured): full build <=600 seconds, later daily valuation
refresh <=60 seconds. Daily incremental financial/market split and validated
snapshot cache are not included in P1. No publication, deletion, or website
write. Do not use performance results as PIT certification.
