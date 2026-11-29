-- FIN21-H: read-only export matching lib/data.ts companyOverview selection.
-- Run via psql -X -q -v ON_ERROR_STOP=1 -f scripts/fin21_website_export.sql.
-- The connection must use an independently authorized read-only database role.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '180s';
SET LOCAL lock_timeout = '5s';
COPY (
WITH universe AS (
  SELECT ts_code AS code FROM stocks
  WHERE ts_code ~ '^(60[0135][0-9]{3}[.]SH|00[0123][0-9]{3}[.]SZ)$'
), market AS (
  SELECT u.code, m.*
  FROM universe u
  CROSS JOIN LATERAL (
    SELECT max(trade_date) AS observation_date, count(*) AS top_count,
           CASE WHEN count(*)=1 THEN max(close::text) END AS close_value,
           CASE WHEN count(*)=1 THEN max(market_cap_yuan::text) END AS cap_value,
           CASE WHEN count(*)=1 THEN max(pb::text) END AS pb_value,
           CASE WHEN count(*)=1 THEN max(raw->>'pe_ttm') END AS pe_value
    FROM (
      SELECT trade_date,close,market_cap_yuan,pb,raw
      FROM daily_prices WHERE ts_code=u.code
      ORDER BY trade_date DESC FETCH FIRST 1 ROW WITH TIES
    ) top_rows
  ) m
), finance AS (
  SELECT u.code,k.kind,r.*
  FROM universe u
  CROSS JOIN (VALUES ('income'),('cashflow')) k(kind)
  CROSS JOIN LATERAL (
    SELECT max(end_date) AS observation_date,count(*) AS top_count,
           CASE WHEN count(*)=1 THEN max(raw->>'revenue') END AS revenue_value,
           CASE WHEN count(*)=1 THEN max(raw->>'n_income_attr_p') END AS parent_value,
           CASE WHEN count(*)=1 THEN max(raw->>'n_income') END AS profit_value,
           CASE WHEN count(*)=1 THEN max(raw->>'n_cashflow_act') END AS cashflow_value
    FROM (
      SELECT end_date,disclosed_at,raw FROM financial_reports
      WHERE ts_code=u.code AND kind=k.kind AND report_type='1'
        AND disclosed_at<=(now() AT TIME ZONE 'Asia/Shanghai')::date
        AND end_date<=disclosed_at
      ORDER BY end_date DESC,disclosed_at DESC FETCH FIRST 1 ROW WITH TIES
    ) top_rows
  ) r
), observations AS (
  SELECT code,f.field,observation_date,f.value,top_count
  FROM market CROSS JOIN LATERAL (VALUES
    ('close_cny',close_value),('market_cap_cny',cap_value),
    ('provider_pb',pb_value),('provider_pe_ttm',pe_value)
  ) f(field,value)
  UNION ALL
  SELECT code,f.field,observation_date,f.value,top_count
  FROM finance CROSS JOIN LATERAL (VALUES
    ('revenue_ytd',revenue_value,'income'),
    ('parent_profit_ytd',parent_value,'income'),
    ('net_profit_ytd',profit_value,'income'),
    ('operating_cashflow_ytd',cashflow_value,'cashflow')
  ) f(field,value,kind) WHERE finance.kind=f.kind
)
SELECT code,field,observation_date,
       CASE WHEN btrim(value) ~ '^[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$'
            THEN btrim(value) END AS value,top_count
FROM observations ORDER BY code,field
) TO STDOUT WITH (FORMAT CSV, HEADER TRUE);
COMMIT;
