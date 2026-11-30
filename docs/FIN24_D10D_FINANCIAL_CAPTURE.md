# FIN24-D10D daily finance capture pilot

Official Tushare per-symbol APIs only. No VIP, no website PostgreSQL writes,
no automatic approval, no production cutover. Uses the existing local
archive pipeline lock, but the operator must also ensure that other
provider clients sharing the account are not running. API entitlement and
returned fields must be validated in the real VPS pilot.

## Stage 1: plan (live calls; explicit opt-in)

Use the reviewed detached checkout on VPS, existing research Python
environment, and existing securely configured official Tushare credentials.
Do not print or paste tokens. Use the actual current Shanghai date, not a
historical date disguised as a live collection. Keep workspace private,
outside managed archive. Example:

```bash
PY=/opt/ashare-research-runtime/bin/python
ARCHIVE=/opt/ashare/archive
DAY=$(TZ=Asia/Shanghai date +%F)
WORK=/opt/ashare/backtest/fin24-capture-$DAY
SINCE=2026-11-28  # example; review accepted cutoff/window, inclusive, <=31 days
"$PY" scripts/fin24_financial_capture.py --archive-root "$ARCHIVE" --work "$WORK" \
  discover --asof "$DAY" --since "$SINCE" --execute
```

Default polls two recent closed quarters (two calls); --period explicitly
selects up to four closed quarters. Mainboard pattern only. Actual disclosure
events generate four API tasks per stock/report period. Planned disclosure
dates alone do not create tasks. --review CODE:YYYYMMDD can include up to 20
explicit correction probes (e.g. 000001.SZ:20260930). This is not complete
historical correction discovery; revisions that do not change disclosure
evidence require separate detection. A plan above 1600 tasks is blocked,
not silently truncated; split window or periods. Plan and dated disclosure
receipts retained privately. A capped or empty disclosure response blocks.
Review plan hash and counts before the next step.

## Stage 2: collect with bounded requests

```bash
"$PY" scripts/fin24_financial_capture.py --archive-root "$ARCHIVE" --work "$WORK" \
  collect --approve "$REVIEWED_PLAN_SHA" --max-calls 80 --execute
```

Default 80 report API calls per invocation (20 stock-period pairs if four
calls each); maximum 160. Repeated invocations consume additional calls;
the limit is not an account-wide daily quota. Each provider request uses
one attempt and the existing client-side pacing. A failed or stale required
consolidated report stops the run. Completed checkpoints are skipped.
Retain attempted and failed responses locally, retry on the original capture
day. A cross-midnight run requires a new dated plan, not silent re-dating.
The requested fields cover the existing FIN19 metrics/accounting checks,
not every field exposed by the provider. Returned nulls are preserved;
absent requested fields or wrong grain fail closed. Indicator/correction
probe empty responses are retained as explicit zero-row observations.

## Stage 3: seal and review (offline)

```bash
"$PY" scripts/fin24_financial_capture.py --archive-root "$ARCHIVE" --work "$WORK" \
  seal --approve "$REVIEWED_PLAN_SHA"
```

Require every planned task checkpoint. Five gzip JSONL payloads plus commit
marker record full returned rows, requested fields, task hashes, counts
and actual observation dates. No source row mutation. Provider transport
JSON is represented as decoded row dictionaries, not the original wire
response. If no report rows, keep disclosure-only evidence in the private
workspace; publishing it is blocked, so no unnecessary historical rebuild.

## Stage 4: explicitly approve managed raw publication

```bash
"$PY" scripts/fin24_financial_capture.py --archive-root "$ARCHIVE" --work "$WORK" \
  publish --approve "$REVIEWED_COMMIT_SHA" --execute
```

Managed LocalArchive writes under
01_raw_data/_incremental/financial/day=YYYYMMDD/batch=<plan SHA>/,
commit.json last. Exact replay is idempotent; changed existing objects
are rejected. Uncommitted payloads remain invisible to FIN19. Retain
workspace and original task evidence for audit. FIN19 reads committed
daily statements, indicators and actual disclosure evidence with source
lineage; FIN20 references files and commit; D10A detects additions and
D10C accepts complete batches with actual target-day capture timestamp.
Do not replace or delete older objects. If approved source additions exist,
the current D10C rebuilds FIN19/20 on demand (not per-code incremental yet).

## Remaining gates

Actual provider quota/permissions, field coverage, capture and publication
in a real pilot, D10C build and FIN20 restore, second real trading day
snapshot and rollback must be reviewed. Mainboard stock_basic changes,
silent historical revisions, long-running/multi-day work queue, exact
payload change detection (rather than file additions), per-code metric
recalculation, and independently dated market/finance serving snapshots
remain open. No recurring collection timer or automatic approval enabled.
