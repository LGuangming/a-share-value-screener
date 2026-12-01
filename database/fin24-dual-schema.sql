-- FIN24-D7A: independent research finance, market and membership versions.
-- Executed ONLY inside the isolated lab guard in fin24_dual_sync.py.
-- Existing fin24_research tables, views, pointer and legacy public tables unchanged.
CREATE SCHEMA IF NOT EXISTS fin24_dual;
REVOKE ALL ON SCHEMA fin24_dual FROM PUBLIC;
CREATE TABLE IF NOT EXISTS fin24_dual.finance_versions (
 code text NOT NULL CHECK(code ~ '^(60[0135][0-9]{3}[.]SH|00[0123][0-9]{3}[.]SZ)$'),
 finance_sha text NOT NULL CHECK(finance_sha ~ '^[0-9a-f]{64}$'),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object' AND NOT payload ? 'market'),
 PRIMARY KEY(code,finance_sha)
);
CREATE TABLE IF NOT EXISTS fin24_dual.market_versions (
 code text NOT NULL,
 market_sha text NOT NULL CHECK(market_sha ~ '^[0-9a-f]{64}$'),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
 PRIMARY KEY(code,market_sha)
);
CREATE TABLE IF NOT EXISTS fin24_dual.snapshots (
 snapshot_id text PRIMARY KEY CHECK(snapshot_id ~ '^[0-9a-f]{64}$'),
 base_snapshot_id text NOT NULL REFERENCES fin24_research.snapshots(snapshot_id),
 source_sha text NOT NULL CHECK(source_sha ~ '^[0-9a-f]{64}$'),
 financial_cutoff date NOT NULL, market_date date NOT NULL,
 security_asof date NOT NULL CHECK(security_asof=financial_cutoff),
 formula_version text NOT NULL, codes integer NOT NULL CHECK(codes>0),
 metadata jsonb NOT NULL, staged_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS fin24_dual.members (
 snapshot_id text NOT NULL REFERENCES fin24_dual.snapshots(snapshot_id),
 code text NOT NULL, finance_sha text NOT NULL, market_sha text NOT NULL,
 PRIMARY KEY(snapshot_id,code),
 FOREIGN KEY(code,finance_sha) REFERENCES fin24_dual.finance_versions(code,finance_sha),
 FOREIGN KEY(code,market_sha) REFERENCES fin24_dual.market_versions(code,market_sha)
);
CREATE TABLE IF NOT EXISTS fin24_dual.pointer (
 singleton boolean PRIMARY KEY CHECK(singleton),
 snapshot_id text REFERENCES fin24_dual.snapshots(snapshot_id)
);
INSERT INTO fin24_dual.pointer VALUES(true,NULL) ON CONFLICT(singleton) DO NOTHING;
CREATE TABLE IF NOT EXISTS fin24_dual.events (
 event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 from_snapshot text REFERENCES fin24_dual.snapshots(snapshot_id),
 to_snapshot text NOT NULL REFERENCES fin24_dual.snapshots(snapshot_id),
 reason text NOT NULL CHECK(reason IN ('activate','rollback')),
 changed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE OR REPLACE VIEW fin24_dual.snapshot_rows AS
 SELECT s.snapshot_id,s.source_sha,s.financial_cutoff AS asof,s.market_date,
 s.security_asof,s.formula_version,m.code,
 f.payload || jsonb_build_object('market',v.payload) AS payload
 FROM fin24_dual.snapshots s JOIN fin24_dual.members m USING(snapshot_id)
 JOIN fin24_dual.finance_versions f USING(code,finance_sha)
 JOIN fin24_dual.market_versions v USING(code,market_sha);
CREATE OR REPLACE VIEW fin24_dual.active_rows AS
 SELECT r.* FROM fin24_dual.pointer p
 JOIN fin24_dual.snapshot_rows r USING(snapshot_id) WHERE p.singleton;
-- No current-listed view: inherited listing evidence is frozen at security_asof.
REVOKE ALL ON ALL TABLES IN SCHEMA fin24_dual FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA fin24_dual FROM PUBLIC;
