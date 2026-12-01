# BT05-F3 — operator dividend review worksheet

Use only after F2 exact-revision CI and real-data parity acceptance. Export a
candidate/worklist-bound CSV, retain the original, make a separate edited copy.
All non-review columns are immutable; Excel may change dates/IDs/decimal
formatting, so import them as text and preserve the exact exported strings.
Only decision, issuer_evidence_url, review_note may be edited. Every event
must remain present exactly once. Default is defer (blocked events: block).
For accept, provide the exact independently reviewed issuer announcement
HTTPS URL and a note identifying the reviewed amount, record/ex/payment date
and any special cash entitlement assumptions. A URL is syntactically checked
only, NOT independently fetched or certified by this tool. The reviewer is
responsible for genuine evidence. No blanket acceptance or fabricated notes.

    python -m value_screener.bt05_dividend_review export \\
      --candidate /run/dividend-candidates.json --worklist /run/worklist.json \\
      --raw /var/lib/ashare-collection-work/dividend \\
      --calendar /etc/ashare-control/pilot-reference/calendar.json \\
      --output /run/review-template.csv

After actual independent review:

    python -m value_screener.bt05_dividend_review import \\
      --candidate /run/dividend-candidates.json --worklist /run/worklist.json \\
      --raw /var/lib/ashare-collection-work/dividend \\
      --calendar /etc/ashare-control/pilot-reference/calendar.json \\
      --worksheet /run/review-edited.csv --reviewer 'actual reviewer identity' \\
      --output /run/review.json

The review.json works with existing bt05_dividend_reconcile review. It binds
both worksheet and worklist digests and retains per-event evidence/decisions.
Deferred and blocked events remain blocked in the action ledger. No review
of a blocked event can override its validation failure. Do not run the
portfolio as a certified historical result. No provider requests, data edits,
automatic approvals or production writes.
