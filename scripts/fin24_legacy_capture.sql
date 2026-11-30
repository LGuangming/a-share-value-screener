-- FIN24-D: bounded mainboard legacy capture, read-only, one MVCC observation.
-- psql -X -qAt -v ON_ERROR_STOP=1 -f this_file > legacy.jsonl
-- No historical/PIT certification. Capture actual published latest scan only.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='180s';
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=pg_catalog,public;
WITH u AS MATERIALIZED (
 SELECT ts_code,name,industry,market,list_date,is_st,updated_at FROM public.stocks
 WHERE ts_code ~ '^(60[0135][0-9]{3}[.]SH|00[0123][0-9]{3}[.]SZ)$'
), scan AS MATERIALIZED (
 SELECT trade_date FROM public.job_runs WHERE job_type='daily_scan' AND status='success'
 ORDER BY finished_at DESC LIMIT 1
), results AS MATERIALIZED (
 SELECT r.trade_date,r.ts_code,r.run_id,r.strategy,r.price,r.pb,r.market_cap_yuan,r.ncav_yuan,
 r.ncav_coverage,r.stress_ncav_yuan,r.stress_coverage,r.liability_ratio,r.report_date,r.disclosed_at,
 r.operating_cf_yuan,r.net_profit_yuan,r.is_candidate,r.status,r.signal,r.flags,r.assessment,r.created_at
 FROM public.screen_results r JOIN u USING(ts_code) JOIN scan d ON d.trade_date=r.trade_date
 JOIN public.job_runs j ON j.run_id=r.run_id AND j.status='success'
), jobs AS (
 SELECT j.run_id,j.job_type,j.trade_date,j.started_at,j.finished_at,j.status,j.metrics,j.error_text
 FROM public.job_runs j WHERE j.run_id IN(SELECT run_id FROM results)
 OR (j.job_type='daily_scan' AND j.status='success' AND j.trade_date=(SELECT trade_date FROM scan))
), quotes AS (
 SELECT u.ts_code,q.trade_date,q.close,q.pb,q.turnover_rate,q.market_cap_yuan,q.raw FROM u
 CROSS JOIN LATERAL (SELECT trade_date,close,pb,turnover_rate,market_cap_yuan,raw
 FROM public.daily_prices p WHERE p.ts_code=u.ts_code ORDER BY trade_date DESC LIMIT 1) q
), history AS (
 SELECT u.ts_code,p.trade_date,p.close FROM u
 CROSS JOIN LATERAL (SELECT trade_date,close FROM public.price_history h
 WHERE h.ts_code=u.ts_code ORDER BY trade_date DESC LIMIT 120) p
), reports AS (
 SELECT u.ts_code,f.kind,f.end_date,f.disclosed_at,f.report_type,f.metrics,f.raw,f.ingested_at
 FROM u CROSS JOIN LATERAL (
 SELECT DISTINCT ON (kind) kind,end_date,disclosed_at,report_type,metrics,raw,ingested_at
 FROM public.financial_reports f WHERE f.ts_code=u.ts_code AND report_type='1'
 AND disclosed_at<=(now() AT TIME ZONE 'Asia/Shanghai')::date AND end_date<=disclosed_at
 ORDER BY kind,end_date DESC,disclosed_at DESC
 ) f
), cf_evidence AS (
 -- Preserve the legacy screen's earlier/later existence tests without copying all financial history.
 SELECT u.ts_code,f.kind,f.end_date,f.disclosed_at,f.report_type,f.metrics,f.raw,f.ingested_at
 FROM u CROSS JOIN scan d CROSS JOIN LATERAL (
 SELECT DISTINCT ON (disclosed_at<d.trade_date) kind,end_date,disclosed_at,report_type,metrics,raw,ingested_at
 FROM public.financial_reports f WHERE f.ts_code=u.ts_code AND kind='cashflow' AND end_date<=d.trade_date
 ORDER BY (disclosed_at<d.trade_date),disclosed_at DESC,end_date DESC,report_type
 ) f
), finance AS (
 SELECT * FROM reports UNION SELECT * FROM cf_evidence
)
SELECT jsonb_build_object('table','capture','row',jsonb_build_object(
 'schema','fin24-d-legacy-v1','observed_at',transaction_timestamp(),'scan_date',(SELECT trade_date FROM scan)))
UNION ALL SELECT jsonb_build_object('table','stocks','row',to_jsonb(u)) FROM u
UNION ALL SELECT jsonb_build_object('table','daily_prices','row',to_jsonb(quotes)) FROM quotes
UNION ALL SELECT jsonb_build_object('table','price_history','row',to_jsonb(history)) FROM history
UNION ALL SELECT jsonb_build_object('table','financial_reports','row',to_jsonb(finance)) FROM finance
UNION ALL SELECT jsonb_build_object('table','job_runs','row',to_jsonb(jobs)) FROM jobs
UNION ALL SELECT jsonb_build_object('table','screen_results','row',to_jsonb(results)) FROM results;
COMMIT;
