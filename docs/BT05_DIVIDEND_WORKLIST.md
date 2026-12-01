# BT05-F candidate worklist and signal-only pilot

Real VPS January 2025 candidate build: 104 cash-only candidates, two blocked
(601686.SH 2025-01-23, 003035.SZ 2025-01-24). The worklist verifies the
exact candidate, calendar, raw receipts and row hashes and distinguishes
missing rows from conflicting implementations, keeping every raw row.
Same economic fields does not authorize selecting a version. No accepted IDs
are generated, no receipt is changed, and no event is automatically approved.
Independent issuer announcement and actual cash entitlement remain required.
Differential distributions need separate ex-price and shareholder cash evidence;
do not change the factor tolerance or infer cash from factors.

After exact-revision CI, run offline against the original candidate and raw archive:

    PYTHONPATH=backend python -m value_screener.bt05_dividend_worklist --candidate /opt/ashare/backtest/bt03-bt05-fin22-3Yu6K0/dividend-candidates.json --raw /var/lib/ashare-collection-work/dividend --calendar /etc/ashare-control/pilot-reference/calendar.json --output /path/to/new/worklist.json

In parallel, execute BT04 signal-only (no engineering execution flags) using
the previously verified market/security partitions, explicit provisional mode,
2024-07-01 warmup and 2025-01-01 through 2025-01-31 signal window. Retain all
signal shards, summary, source hashes and resource logs. Signal counts are not
strategy returns. Only execute BT05 after candidate-bound reviewed actions and
preflight; unresolved events remain blocked. Never automatically approve all
cash-only events, silently drop affected holdings or publish pilot results.
