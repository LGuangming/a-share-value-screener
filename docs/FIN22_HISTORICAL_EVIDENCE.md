# FIN22-A historical financial evidence gate

This offline diagnostic is based on the published FIN20 ledger, not snapshot
metrics or FIN21 latest/FIN24 production data. Pin the approved FIN20 manifest
SHA and canonical raw directory. Existing FIN20 verification runs before reading;
used Parquet partition hashes and manifest are rechecked after the query.
The audit groups observed primary consolidated statement payloads by code,
report period and API within a bounded period range. It checks lineage,
candidate date strictly before signal day, calendar agreement, revision flags,
type and core-field evidence. Multiple payloads are conservatively blocked
even when a later payload was observed after the proposed signal date.
This is intentionally **retrospective** and cannot serve as a historical
causal filter or strategy factor. No missing-group coverage is inferred.
A dated candidate is not proof of historical availability; original vintage
and correction histories are not certified. No selection of financial values.

After CI for exact revision, use accepted offline runtime and new output file
outside archive. Example first 2025 January diagnostic:

    PY=/opt/ashare-research-runtime/bin/python
    RAW=/opt/ashare/archive/a-share-backtest/01_raw_data
    SNAP=/opt/ashare/archive/a-share-backtest/financial_snapshots/snapshot=2026-11-28-bbac0c9b8963ade0
    APPROVE=bbac0c9b8963ade0f935a95123b54963abc2210214b536464a94cfb1baf50cd7
    "$PY" -m unittest discover -s tests -p test_fin22_historical_evidence.py -v
    /usr/bin/time -v "$PY" scripts/fin22_historical_evidence.py --snapshot "$SNAP" --raw "$RAW" --approve "$APPROVE" --period-start 2024-01-01 --period-end 2024-12-31 --signal-day 2025-01-15 --output /opt/ashare/backtest/fin22-evidence-20250115-v1.json

Run when archive writers are idle. Review status counts, examples, time and
resource use. The example path/SHA is from existing FIN21 documentation;
verify it exists on VPS. No production writes, no token, no automated PIT
certification, no factor output. Next: resolve version-date and vintage
coverage with source evidence; design causal statement selection and
market-session joins with adversarial regression tests separately.
