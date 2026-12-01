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

## F2 — ann_date-only implementation equivalence

Actual worklist /opt/ashare/backtest/bt05-f-9o0Y6w showed 104 unique implementations and two pairs differing only in ann_date (601686.SH and 003035.SZ). Empty January response: 2025-01-02. F2 only groups full-payload-identical implementations after excluding ann_date, and requires valid announcement dates no later than the common implementation date. All source hashes are retained; factor check, cash assumption and operator review unchanged. Rebuild into NEW candidate and worklist files after exact CI, compare the 104 unaffected candidate IDs and both prior blocked keys; no raw edits. The two events may still fail another validation. Differential ex-price handling is not added here; the existing factor tolerance is unchanged and cannot certify differential distributions. Review the new candidate hash independently; never reuse an older approval.
