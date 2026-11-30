# FIN24-D10 daily source routing (phase 1)

Real accepted baseline: FIN20 snapshot 2026-11-28 bbac0c9b8963ade0,
FIN21 market 2026-11-27. D8/D9/D11 VPS acceptance 7/7, full 3194
overlap API rows; this does not certify continuous daily updates.

The production refresh job maintains the website PostgreSQL using a bounded
queue and a limited report-field set. Its success is not a full FIN19
source archive receipt. The five-dataset raw-market commit and financial
raw evidence are independent. No additional provider calls are made here.

## D10A — source readiness (no writes except report)

```bash
PY=/opt/ashare-research-runtime/bin/python
RAW=/opt/ashare/archive/a-share-backtest/01_raw_data
FIN20=/opt/ashare/archive/a-share-backtest/financial_snapshots/snapshot=2026-11-28-bbac0c9b8963ade0
FIN20_SHA=bbac0c9b8963ade0f935a95123b54963abc2210214b536464a94cfb1baf50cd7
WEEKEND=/var/lib/ashare-collection-work/financial-weekend-20261128
"$PY" scripts/fin24_daily_readiness.py --snapshot "$FIN20" --snapshot-sha "$FIN20_SHA" \
 --weekend "$WEEKEND" --raw "$RAW" --market-day 2026-11-30 --output "$RUN/readiness.json"
```

Exact path, size, SHA, source manifest and inventory identities are checked.
Old missing/changed files and modified weekend sources are blocked. Verified
new financial source pairs are review candidates, not proof of a newly
disclosed report. The original FIN20 cutoff is not altered. The market
commit independently checks all five manifests, calendar and payloads.

## D10B — market-only research preview

On a verified new trading session, reuse the previous accepted FIN21 finance
and parent-equity values to recalculate market inputs, market-dependent
ratios and report age. All existing codes and newly observed market-only
codes are retained, with no stale quote fill. The prior FIN21 files and
new market data are hash-verified. Financial cutoff and market date are
reported separately. Use the explicit accepted FIN21 root and manifest SHA:

```bash
"$PY" scripts/fin24_market_preview.py --base "$FIN21" --base-sha "$FIN21_SHA" \
 --raw "$RAW" --market-day 2026-11-30 --output "$RUN/market-preview"
```

Output has its own non-FIN21 manifest state and a Parquet table.
It is review-only, NOT an input to the FIN24-A/B activation path. Same-day
fixture comparison covers exact market formula outputs. No financial
freshness, PIT or listing certification. A newer price date is not a new
finance date. The preview deliberately does not modify existing website
identity or selection semantics.

## D10C — gated FIN20 finance refresh

If unchanged, skip rebuilding historical data. If new append-only financial
raw pairs have independently reviewed hashes and target-day provider
capture timestamps, a pinned D10A report permits a conditional FIN19/V6/V7/
FIN20 build and logical restore in a new location:

```bash
"$PY" scripts/fin24_finance_refresh.py --snapshot "$FIN20" --snapshot-sha "$FIN20_SHA" \
 --weekend "$WEEKEND" --raw "$RAW" --market-day 2026-11-30 \
 --receipt "$RUN/readiness.json" --receipt-sha "$APPROVED_RECEIPT_SHA" \
 --output "$RUN/finance-refresh"
```

No automatic approval or publication. Review the staged FIN20/restore
receipt and explicitly use existing FIN20 publish gate before the next-session
FIN21/H/H2/H3/FIN24-A bundle. Partial source additions do not certify
full financial coverage. New disclosure formats or replacement weekend
collections require separate integration. This phase detects source changes
incrementally, but when changed uses the existing full recalculation for
correctness, not a per-company incremental financial engine. Keep prior
archive and old snapshot. Do not rebuild concurrently with collection.

## Remaining phase

A bounded, full-field, append-only financial capture feed tied to existing
disclosure/change detection must still be implemented and accepted. The
legacy live queue is not that feed. Additional API entitlement/call-budget
and historical revisions need separate checks. Per-code recalculation
and reusable financial-only/market-only versions in the serving schema
remain future improvements; preview cannot be published. D10 daily timer
remains disabled until a second real aligned snapshot and rollback pass.
No production or automatic cleanup change.
