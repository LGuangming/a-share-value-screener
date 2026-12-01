# FIN24-B — versioned PostgreSQL research shadow

## Scope and safety
This is an isolated research schema, not a migration of legacy website
tables. No website caller changes, production deployment or PIT/trading
eligibility certification. No automatic deletion or overwrite of any prior
snapshot. Use an independently approved database and dedicated non-superuser
schema owner/writer, never the website read role or legacy production writer.
Do not grant PUBLIC access. Provision credentials outside source control.
Schema installation is a separate explicit DBA action. In acceptance use a
disposable database first; the CLI never creates the schema automatically.

The input is the already accepted FIN24-A financial.json (pin its SHA and
FIN21 source manifest SHA), the matching H2/H3 diagnostic report (pin its SHA,
and original H report SHA), and both manifest-listed diagnostic CSVs.
The loader validates hashes, code grains, all metric/status values, dates,
listing evidence, overlap and PE source evidence. No raw financial statements
are fabricated. The current-listed view is deliberately conservative:
requires listed evidence and legacy website overlap, not a trading signal.
Retired securities remain in the all-rows view. Uncertain status is not
automatically eligible. Future snapshots need corresponding fresh diagnostic
evidence; automatic daily workflow is deferred.

## Storage
* snapshots: immutable source identity, dates, counts, acceptance metadata
* row_versions: immutable per-code payload keyed by code and canonical SHA256
* snapshot_members: version membership, one per code per snapshot
* shadow_pointer and shadow_events: transactionally switch the research
  pointer, with compare-and-swap and rollback to a previously active version
* shadow views: per-code, listed-evidence subset, metric, statement,
  valuation, quality, security. Provider and independent PE remain separate.

Incremental here means unchanged complete row payloads are reused, not that
only changed Tushare source records are fetched. Membership is written for
each full snapshot; new market dates and changed group/version IDs may
naturally change most rows. No retention/pruning policy in v1. JSONB row
payloads with relational keys and typed read views avoid duplicating 28
metrics across identical versions. Benchmark real DB size and query times
before FIN24-C. A compact row hash is not an independent validation of
underlying financial statements.

## Offline preview and authorized acceptance
From the checked-out accepted revision, with existing VPS output paths:

```bash
PY=/opt/ashare-research-runtime/bin/python
"$PY" scripts/fin24_postgres_sync.py stage \
  --reader "$READER" --financial-sha "$FINANCIAL_SHA" \
  --source-sha "$FIN21_SHA" --diagnostics "$DIAGNOSTICS" \
  --diagnostics-sha "$DIAGNOSTICS_SHA" --h-sha "$H_SHA"
```

No connection is attempted without --execute. Review counts show former
website both-report gaps, those with four available metrics in FIN21,
missing provider PE recoverable from FIN21, and listing evidence. A financial
metric with status other than ok is not silently filled. Missing PE for
positive profit remains unresolved.

After separate database approval, initialize database/fin24-research-schema.sql
as the dedicated schema owner using psql with ON_ERROR_STOP. Set FIN24_DB_URL
securely in the shell or service environment (postgres URI with hostname,
user, db, optional port and sslmode). The CLI uses psql/libpq environment
settings and does not print credentials; it does not infer DATABASE_URL.
Execute the exact stage command above with --execute. Repeat and require
new_row_versions=0, reused_row_versions=codes; pointer remains unchanged.
Check stored views, counts and source identities. Stage output success means
database transaction committed, not that website has switched.

Only after separate shadow acceptance, explicitly switch the *research*
pointer (first expected current is none):

```bash
"$PY" scripts/fin24_postgres_sync.py switch --target "$SNAPSHOT_ID" \
  --expected-current none --reason activate --execute
```

Subsequent switches require the current exact snapshot SHA. Rollback uses
--reason rollback with a previously active target. A stale expected SHA,
missing target or inconsistent existing row/membership causes the transaction
to fail. The live website still uses its original data. FIN24-C will need
separate least-privilege reader grants and a feature-gated integration.

## Acceptance gates
CI uses disposable PostgreSQL fixtures to test full source projection,
first insert, idempotent rerun, one-row change and unchanged-row reuse,
pointer unchanged on stage, compare-and-swap failure, conflicting membership
rollback, historical version rollback, and metric-view results. On VPS verify
the actual 3,431-code snapshot, 237 retired securities, 186 old missing
report pairs and 2,238 provider PE gaps, inspect actual availability counts,
and measure storage and query latency. These are baseline acceptance
expectations, not asserted production repair. No website publication until
FIN24-C/D shadow read comparison and explicit approval.
