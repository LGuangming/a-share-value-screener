-- FIN21-H3: read-only storage probe; new snapshot, NOT the original H export.
-- Use the same authorized website reader, never a writer role.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='180s';
SET LOCAL lock_timeout='5s';
COPY (
WITH latest AS (
  SELECT s.ts_code AS code,m.*
  FROM stocks s
  CROSS JOIN LATERAL (
    SELECT max(trade_date) observation_date,count(*) top_count,
      CASE WHEN count(*)=1 THEN max(raw_state) END raw_state,
      CASE WHEN count(*)=1 THEN max(column_state) END column_state
    FROM (
      SELECT trade_date,
        CASE WHEN raw IS NULL THEN 'raw_sql_null'
             WHEN jsonb_typeof(raw::jsonb)<>'object' THEN 'raw_not_object'
             WHEN NOT (raw::jsonb ? 'pe_ttm') THEN 'key_absent'
             WHEN raw->>'pe_ttm' IS NULL THEN 'json_null'
             WHEN btrim(raw->>'pe_ttm') ~ '^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$' THEN 'numeric_text'
             ELSE 'invalid_numeric' END raw_state,
        CASE WHEN NOT (to_jsonb(d) ? 'pe_ttm') THEN 'column_absent'
             WHEN to_jsonb(d)->>'pe_ttm' IS NULL THEN 'column_null'
             WHEN btrim(to_jsonb(d)->>'pe_ttm') ~ '^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$' THEN 'numeric_text'
             ELSE 'invalid_numeric' END column_state
      FROM daily_prices d WHERE d.ts_code=s.ts_code
      ORDER BY trade_date DESC FETCH FIRST 1 ROW WITH TIES
    ) chosen
  ) m
  WHERE s.ts_code ~ '^(60[0135][0-9]{3}[.]SH|00[0123][0-9]{3}[.]SZ)$'
)
SELECT code,observation_date,top_count,
 CASE WHEN top_count=0 THEN 'no_observation' WHEN top_count>1 THEN 'ambiguous' ELSE raw_state END raw_state,
 CASE WHEN top_count=0 THEN 'no_observation' WHEN top_count>1 THEN 'ambiguous' ELSE column_state END column_state
FROM latest ORDER BY code
) TO STDOUT WITH (FORMAT CSV,HEADER TRUE);
COMMIT;
