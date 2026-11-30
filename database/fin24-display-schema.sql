-- FIN24-D7 first release: separate display snapshot; legacy/shadow tables unchanged.
-- Apply only through the isolated lab guard until production approval.
CREATE SCHEMA IF NOT EXISTS fin24_display;
REVOKE ALL ON SCHEMA fin24_display FROM PUBLIC;
CREATE TABLE IF NOT EXISTS fin24_display.finance_versions (
 code text NOT NULL, finance_sha text NOT NULL CHECK(finance_sha ~ '^[a-f0-9]{64}$'),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object' AND NOT payload ? 'market' AND payload->>'code'=code),
 PRIMARY KEY(code,finance_sha));
CREATE TABLE IF NOT EXISTS fin24_display.market_versions (
 code text NOT NULL, market_sha text NOT NULL CHECK(market_sha ~ '^[a-f0-9]{64}$'),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
 PRIMARY KEY(code,market_sha));
CREATE TABLE IF NOT EXISTS fin24_display.snapshots (
 snapshot_id text PRIMARY KEY CHECK(snapshot_id ~ '^[a-f0-9]{64}$'),
 source_sha text NOT NULL CHECK(source_sha ~ '^[a-f0-9]{64}$'),
 asof date NOT NULL, market_date date NOT NULL,
 formula_version text NOT NULL, codes integer NOT NULL CHECK(codes>0),
 metadata jsonb NOT NULL, staged_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE IF NOT EXISTS fin24_display.members (
 snapshot_id text NOT NULL REFERENCES fin24_display.snapshots(snapshot_id),
 code text NOT NULL, finance_sha text NOT NULL, market_sha text NOT NULL,
 PRIMARY KEY(snapshot_id,code),
 FOREIGN KEY(code,finance_sha) REFERENCES fin24_display.finance_versions(code,finance_sha),
 FOREIGN KEY(code,market_sha) REFERENCES fin24_display.market_versions(code,market_sha));
CREATE TABLE IF NOT EXISTS fin24_display.pointer (
 singleton boolean PRIMARY KEY CHECK(singleton),
 snapshot_id text REFERENCES fin24_display.snapshots(snapshot_id));
INSERT INTO fin24_display.pointer VALUES(true,NULL) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS fin24_display.events (
 event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 from_snapshot text REFERENCES fin24_display.snapshots(snapshot_id),
 to_snapshot text NOT NULL REFERENCES fin24_display.snapshots(snapshot_id),
 reason text NOT NULL CHECK(reason IN ('activate','rollback')),
 changed_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE OR REPLACE VIEW fin24_display.display_rows AS
 SELECT s.snapshot_id,s.source_sha,s.asof,s.market_date,s.formula_version,m.code,
        f.payload||jsonb_build_object('market',v.payload) AS payload
 FROM fin24_display.pointer p
 JOIN fin24_display.snapshots s ON s.snapshot_id=p.snapshot_id
 JOIN fin24_display.members m ON m.snapshot_id=s.snapshot_id
 JOIN fin24_display.finance_versions f USING(code,finance_sha)
 JOIN fin24_display.market_versions v USING(code,market_sha)
 WHERE p.singleton;
CREATE OR REPLACE VIEW fin24_display.display_current_listed AS
 SELECT * FROM fin24_display.display_rows
 WHERE payload->'security'->>'listing_hint'='reported_listed_not_tradability_certified'
 AND payload->'security'->>'scope'='both_codes';
REVOKE ALL ON ALL TABLES IN SCHEMA fin24_display FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA fin24_display FROM PUBLIC;
