# FIN24-D10E incremental metric and split storage proof

D10A/B actual VPS acceptance: 1,000 unchanged old raw files, 12 unchanged
weekend files, verified market 2026-11-30, FIN21 finance cutoff 2026-11-28,
3,431 codes; preview elapsed 0.47 seconds. D10D disclosure poll detected
zero events, no actual report API task; the separate four-API pilot is not
yet accepted. Do not claim fresh finance coverage from the empty poll.

## E1: per-code metric recalculation

`scripts/fin24_metric_delta.py` verifies both FIN19 ledger manifests,
SQLite bytes and the existing V6 metric sidecar linkage. It fingerprints
the full eligible statement-version history per code (not just latest
report), including normalized flags, cutoff eligibility and ledger IDs.
A changed or added company is recalculated for all eligible periods via
the existing V6 process_code. An unchanged company reuses exactly its
previous sidecar rows; removed codes are excluded. Changes in integer
ledger IDs can conservatively force recalculation even if raw values
are unchanged, because those IDs are provenance references.

The output is a separate metric SQLite and report, NOT an accepted FIN20
input. Optional independent full V6 reference verifies all four tables,
normalizing generated group IDs to their natural identities while retaining
raw ledger version IDs. It compares exact metric values, statuses, inputs
and provider checks, as well as reused bytes at logical row level.

```bash
"$PY" scripts/fin24_metric_delta.py \
 --old-ledger "$OLD_LEDGER" --old-sha "$OLD_LEDGER_MANIFEST_SHA" \
 --old-metrics "$OLD_METRICS" --metrics-sha "$OLD_METRICS_MANIFEST_SHA" \
 --new-ledger "$NEW_LEDGER" --new-sha "$NEW_LEDGER_MANIFEST_SHA" \
 --reference "$NEW_FULL_METRICS" --reference-sha "$NEW_FULL_METRICS_MANIFEST_SHA" \
 --output "$RUN/metric-delta"
```

To verify the no-change real case, use the same accepted ledger on both
sides and the existing accepted V6 sidecar as the full reference.
A new real source version and independent full rebuild are required for
actual changed-code performance/equivalence acceptance. No actual V7
incremental quality recomputation, ledger incremental append, official
sidecar manifest or FIN20 merge/publication yet. Quality additionally
depends on period share evidence and indicator versions; not safe to
reuse based solely on statement fingerprints.

## E2: dual-version storage proof

`scripts/fin24_split_storage_proof.py` accepts the original pinned FIN24-A
financial.json and the pinned D10B market preview from a later session.
Both must have exactly the same code grid and finance provenance. It
stores financial and market payloads independently by code and content
hash, links immutable snapshots to the two versions, and reconstructs
all rows for both dates, checking exact payload equality and foreign keys.

```bash
"$PY" scripts/fin24_split_storage_proof.py \
 --base "$FIN24_A_READER" --base-sha "$ACCEPTED_FINANCIAL_SHA" \
 --preview "$D10B_PREVIEW" --preview-sha "$REVIEWED_PREVIEW_MANIFEST_SHA" \
 --output "$RUN/split-proof"
```

The two dates remain distinct: finance cutoff 2026-11-28, market dates
2026-11-27 and 2026-11-30. With identical code grids, expected finance
versions 3,431 (reuse all on day two), market versions 6,862 and member
links 6,862; these are expectations until real acceptance. The SQLite
proof does not implement a serving PostgreSQL migration, new market-only
code policy, fresh listing/security status, website reconciliation,
activation or rollback. It is deliberately ineligible for FIN24 activation.
No timer or production writes. Future integration must keep provenance,
separate listing evidence, compare same-session website values, and
support atomic pointer switching and old-reader compatibility.
