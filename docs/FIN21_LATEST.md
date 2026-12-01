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


## FIN21-H website reconciliation (read-only review)

The production company overview reader in `lib/data.ts` selects the latest
market row per code, and independently selects the latest consolidated
income/cashflow report per kind with disclosure no later than the current
Shanghai date. FIN21 instead uses a unified latest observed period and an
explicit committed market day. Date mismatches are not value mismatches.

First obtain the CSV from an authorized **read-only** PostgreSQL connection.
Record the production revision, database identity (non-secret), export time
and export SHA-256 in the acceptance log. Do not store connection credentials
in the repository or report. The SQL uses a repeatable-read read-only
transaction, statement/lock timeouts, and suppresses tied latest values.
It reads the website tables without changing production.

```bash
umask 077
# Set the authorized connection via the environment / existing credential mechanism.
psql -X -q -v ON_ERROR_STOP=1 -f scripts/fin21_website_export.sql > website.csv
sha256sum website.csv
```

Only use a successfully completed export; a partial CSV from an aborted psql
run is not acceptable. Pin the verified FIN21 output manifest and CSV:

```bash
/opt/ashare-research-runtime/bin/python scripts/fin21_website_reconcile.py \
  --root "$FIN21_ROOT" --approve "$FIN21_SHA" \
  --website website.csv --website-sha "$WEBSITE_SHA" \
  --output "$NEW_REVIEW_DIRECTORY"
```

Compare the union of observed mainboard codes, eight fields per code:
cumulative revenue, parent profit, net profit, operating cash flow; close,
market cap in CNY, provider PB and provider PE TTM. Do not compare independent
FIN21 cap-based PB/PE with provider ratios. This is not a comparison of
screening strategy results, the full balance sheet, or a historical universe.
Only conventional decimal numeric strings are exported; invalid/nonfinite
provider values are unavailable. Different dates, absent codes/observations,
ambiguous latest records, both-null, one-null and same-date numerical
differences are distinct statuses. Same-date comparison uses absolute review
thresholds of CNY 0.01 for amount fields and 1e-8 for prices/ratios; these are
not accounting materiality decisions. Review same-date discrepancies against
original payloads, formula/status and version lineage.

The report and row-level CSV are staged locally with source hashes. The report
explicitly does not certify live website parity, PIT, or publication.
Synthetic tests cover the comparator; actual SQL/export, database permissions,
coverage, tie cases and same-date value discrepancies require separate VPS
acceptance. Do not use the report as authority to update or delete website data.


## FIN21-H2/H3 and FIN24-A joint acceptance

H2/H3 consumes the already pinned H report and reconciliation CSV, not a
new H build. Verify the original FIN21 manifest and all seven outputs,
the H report approval, CSV digest and counts, and the linked FIN20 manifest
and version-file hashes. FIN20 stock_basic evidence is versioned; conflicting
listing evidence remains unresolved. H2 distinguishes income and cashflow
missing code sets, their intersection and union, and FIN21 statement and
metric availability. H3 uses same-session provider PE and FIN21 parent profit
TTM status to describe positive/nonpositive/unavailable profit contexts.
A provider ratio is never synthesized or filled from independent FIN21 PE.

Optional H3 storage probe, via the existing authorized website read-only
connection, with an explicitly successful psql exit:

```bash
umask 077
psql -X -q -v ON_ERROR_STOP=1 -f scripts/fin21_pe_storage_probe.sql > pe-probe.csv
sha256sum pe-probe.csv
```

The probe separates absent raw key, JSON/SQL null, invalid numeric and
numeric text, plus absence/null/presence of a dedicated PE column.
It is a *new* observation, not proof of the original export's storage state
or ETL cause, even if dates match. Record export time and website revision.
Do not send credentials into the report. Use a new output directory:

```bash
PY=/opt/ashare-research-runtime/bin/python
"$PY" scripts/fin21_followup.py --root "$FIN21_ROOT" --approve "$FIN21_SHA" \
  --review "$H_RESULT" --review-sha "$H_SHA" --output "$NEW_DIAGNOSTICS" \
  --pe-probe pe-probe.csv --pe-probe-sha "$PE_PROBE_SHA"
```

Omit both PE probe flags for offline-only diagnosis. Outputs: coverage.csv
(one row per code, listing evidence/version IDs and financial status),
pe_ttm.csv (one row per code, original H classification and optional probe),
report.json (unique-code counts, PE diagnostic groups and file digests).
H2 does not certify daily listing, ST or tradability. H3 does not establish
provider formula equivalence or that a loss necessarily causes missing PE.

FIN24-A stages a single versioned, immutable reader projection from verified
FIN21 tables. It contains 28 metric values/statuses/units, three statement
selection statuses/group IDs/candidate dates, market inputs and separate
provider/independent ratios, accounting quality counts, cutoff and source
manifest identity. It does not expose raw statement payloads or strategy buy
signals. Amounts are CNY except per-share/ratio/share quantities indicated
by field and units; report dates remain FIN21 compact dates.
Zero is not missing. Unknown code returns null; malformed or hash-mismatched
snapshot throws, no fallback to legacy data.

```bash
"$PY" scripts/fin24_financial_reader.py --root "$FIN21_ROOT" \
  --approve "$FIN21_SHA" --output "$NEW_READER_STAGE"
```

Server-only `lib/unified-financial-reader.ts` validates the pinned JSON
bytes and source SHA, then exposes get(code), listCodes() and snapshot
identity. It is not called by the website yet; no HTTP route, database
migration, write, automatic publication or production source change.
FIN24-B/C will require a separately accepted transport/storage and shadow
read comparison with legacy website data. This JSON projection is a staged
contract/acceptance adapter, not the final production storage design.
CI runs synthetic FIN20/21/H2/H3/FIN24 projection and server-reader tests
plus the PostgreSQL storage probe fixture. Actual VPS results and root-cause
resolution remain separate acceptance gates.
