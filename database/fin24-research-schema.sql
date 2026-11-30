-- FIN24-B v1. Dedicated research staging schema, not legacy website tables.
-- Run explicitly as the dedicated schema owner in an approved database.
BEGIN;
CREATE SCHEMA IF NOT EXISTS fin24_research;
REVOKE ALL ON SCHEMA fin24_research FROM PUBLIC;
CREATE TABLE IF NOT EXISTS fin24_research.snapshots (
  snapshot_id text PRIMARY KEY CHECK(snapshot_id ~ '^[0-9a-f]{64}$'),
  source_sha text NOT NULL CHECK(source_sha ~ '^[0-9a-f]{64}$'),
  financial_sha text NOT NULL CHECK(financial_sha ~ '^[0-9a-f]{64}$'),
  diagnostics_sha text NOT NULL CHECK(diagnostics_sha ~ '^[0-9a-f]{64}$'),
  asof date NOT NULL, market_date date NOT NULL CHECK(market_date<=asof),
  formula_version text NOT NULL, codes integer NOT NULL CHECK(codes>0),
  metadata jsonb NOT NULL, staged_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS fin24_research.row_versions (
  code text NOT NULL CHECK(code ~ '^(60[0135][0-9]{3}[.]SH|00[0123][0-9]{3}[.]SZ)$'),
  row_sha text NOT NULL CHECK(row_sha ~ '^[0-9a-f]{64}$'),
  payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
  PRIMARY KEY(code,row_sha)
);
CREATE TABLE IF NOT EXISTS fin24_research.snapshot_members (
  snapshot_id text NOT NULL REFERENCES fin24_research.snapshots(snapshot_id),
  code text NOT NULL, row_sha text NOT NULL,
  PRIMARY KEY(snapshot_id,code),
  FOREIGN KEY(code,row_sha) REFERENCES fin24_research.row_versions(code,row_sha)
);
CREATE TABLE IF NOT EXISTS fin24_research.shadow_pointer (
  singleton boolean PRIMARY KEY CHECK(singleton),
  snapshot_id text REFERENCES fin24_research.snapshots(snapshot_id)
);
INSERT INTO fin24_research.shadow_pointer(singleton,snapshot_id) VALUES(true,NULL)
  ON CONFLICT(singleton) DO NOTHING;
CREATE TABLE IF NOT EXISTS fin24_research.shadow_events (
  event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  from_snapshot text REFERENCES fin24_research.snapshots(snapshot_id),
  to_snapshot text REFERENCES fin24_research.snapshots(snapshot_id),
  reason text NOT NULL CHECK(reason IN ('activate','rollback')),
  changed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE OR REPLACE VIEW fin24_research.shadow_rows AS
 SELECT s.snapshot_id,s.source_sha,s.asof,s.market_date,s.formula_version,
        m.code,r.payload
 FROM fin24_research.shadow_pointer p
 JOIN fin24_research.snapshots s ON s.snapshot_id=p.snapshot_id
 JOIN fin24_research.snapshot_members m ON m.snapshot_id=s.snapshot_id
 JOIN fin24_research.row_versions r ON r.code=m.code AND r.row_sha=m.row_sha
 WHERE p.singleton;
-- History and current listed evidence are deliberately separate. Never certify trade eligibility here.
CREATE OR REPLACE VIEW fin24_research.shadow_current_listed AS
 SELECT * FROM fin24_research.shadow_rows
 WHERE payload->'security'->>'listing_hint'='reported_listed_not_tradability_certified'
   AND payload->'security'->>'scope'='both_codes';
CREATE OR REPLACE VIEW fin24_research.shadow_financial_metrics AS
 SELECT r.snapshot_id,r.code,r.payload->>'period' AS period,
   m.key AS metric,(m.value->>'value')::numeric AS value,
   m.value->>'status' AS status,m.value->>'unit' AS unit
 FROM fin24_research.shadow_rows r
 CROSS JOIN LATERAL jsonb_each(r.payload->'metrics') m;
CREATE OR REPLACE VIEW fin24_research.shadow_statement_status AS
 SELECT r.snapshot_id,r.code,r.payload->>'period' AS period,
   s.key AS statement,s.value AS detail
 FROM fin24_research.shadow_rows r
 CROSS JOIN LATERAL jsonb_each(r.payload->'statements') s;
CREATE OR REPLACE VIEW fin24_research.shadow_valuation_metrics AS
 SELECT snapshot_id,code,market_date,payload->'market' AS detail,
   (payload->'market'->>'provider_pe_ttm')::numeric AS provider_pe_ttm,
   (payload->'market'->>'pe_latest_ttm')::numeric AS independent_pe_ttm
 FROM fin24_research.shadow_rows;
CREATE OR REPLACE VIEW fin24_research.shadow_financial_quality AS
 SELECT snapshot_id,code,payload->'quality' AS detail FROM fin24_research.shadow_rows;
CREATE OR REPLACE VIEW fin24_research.shadow_security_status AS
 SELECT snapshot_id,code,payload->'security' AS detail FROM fin24_research.shadow_rows;
REVOKE ALL ON ALL TABLES IN SCHEMA fin24_research FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA fin24_research FROM PUBLIC;
COMMIT;
