-- Synthetic temp tables shadow any existing integration schema; no persistent writes.
CREATE TEMP TABLE stocks(ts_code text PRIMARY KEY);
CREATE TEMP TABLE daily_prices(ts_code text,trade_date date,close numeric,
 market_cap_yuan numeric,pb numeric,raw jsonb);
CREATE TEMP TABLE financial_reports(ts_code text,kind text,end_date date,
 disclosed_at date,report_type text,raw jsonb);
INSERT INTO stocks VALUES ('000001.SZ'),('000002.SZ'),('300001.SZ');
INSERT INTO daily_prices VALUES
 ('000001.SZ','2026-11-26',9,90,1,'{"pe_ttm":4}'),
 ('000001.SZ','2026-11-27',10,100,2,'{"pe_ttm":5}'),
 ('000002.SZ','2026-11-27',20,200,3,'{}'),
 ('000002.SZ','2026-11-27',21,201,3,'{}');
INSERT INTO financial_reports VALUES
 ('000001.SZ','income','2025-12-31','2026-01-01','1','{"revenue":90}'),
 ('000001.SZ','income','2026-03-31','2026-04-01','1','{"revenue":100,"n_income_attr_p":0,"n_income":-3}'),
 ('000001.SZ','income','2026-06-30','2026-07-01','2','{"revenue":999}'),
 ('000001.SZ','cashflow','2025-12-31','2026-01-01','1','{"n_cashflow_act":12}'),
 ('000002.SZ','income','2026-03-31','2026-04-01','1','{"revenue":10}'),
 ('000002.SZ','income','2026-03-31','2026-04-01','1','{"revenue":11}');
