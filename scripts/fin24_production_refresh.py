"""FIN24-P3A production market refresh, immutable finance reuse, guarded CAS.

Run only from a reviewed checkout on the VPS as an operator. Never import
legacy tables. Default is a rolled-back transaction rehearsal, not activation.
New financial sources/universe changes require a separate approved refresh.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from contextlib import contextmanager
import fcntl

try:
    from . import fin24_postgres_sync as s
    from . import fin24_display_lab as display
    from . import fin24_daily_readiness as readiness
    from . import fin24_market_preview as preview
    from . import fin24_financial_capture as capture
except ImportError:
    import fin24_postgres_sync as s
    import fin24_display_lab as display
    import fin24_daily_readiness as readiness
    import fin24_market_preview as preview
    import fin24_financial_capture as capture

PG = "ashare-postgres"
LOCK = Path("/run/lock/ashare-production-pipeline.lock")

@contextmanager
def pipeline_lock():
    with LOCK.open("a") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield

def db(sql):
    # No ambient database URLs, no credentials in stdout, fixed production target.
    info = s.decode(subprocess.check_output(["docker","inspect",PG]))
    r = info[0]
    s.require(r["Name"] == "/"+PG and r["State"]["Running"] and
              (r["Config"].get("Labels") or {}).get("org.ashare.fin24.lab") != "isolated-v1",
              "production PostgreSQL identity rejected")
    return subprocess.run(["docker","exec","-i",PG,"psql","-X","-qAt","-w",
                           "-v","ON_ERROR_STOP=1","-U","postgres","-d","ashare","-f","-"],
                          input=sql,text=True,stdout=subprocess.PIPE,
                          check=True,timeout=300).stdout.strip()

def current():
    return s.decode(db("""
BEGIN READ ONLY;
SELECT jsonb_build_object('db',current_database(),'user',current_user,
 'owner',(SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname='fin24_display'),
 'pointer',(SELECT snapshot_id FROM fin24_display.pointer WHERE singleton),
 'active_day',(SELECT market_date FROM fin24_display.snapshots s JOIN fin24_display.pointer p USING(snapshot_id) WHERE p.singleton),
 'active_asof',(SELECT asof FROM fin24_display.snapshots s JOIN fin24_display.pointer p USING(snapshot_id) WHERE p.singleton),
 'scan_day',(SELECT trade_date FROM public.job_runs WHERE job_type='daily_scan'
 AND status='success' ORDER BY finished_at DESC LIMIT 1));
COMMIT;
"""))

def source_gate(r):
    s.require(r["market"]["status"]=="VERIFIED","market commit unavailable")
    s.require(r["decision"] in ("REUSE_PINNED_FIN20","FINANCE_CUTOFF_OLDER"),
              "financial source changed; approved rebuild required")
    for k in ("old_raw_delta","weekend_delta"):
        s.require(not any(r[k][v] for v in ("added","missing","changed")),
                  "financial input inventory changed")

def disclosure_gate(plan, day, cutoff):
    config=plan['config']
    s.require(config['asof']==day and config['since']==cutoff,
              'disclosure capture window mismatch')
    s.require(config['periods']==sorted(d.strftime('%Y%m%d') for d in capture.recent_closed_quarters(capture.iso(day))),
              'disclosure quarter coverage mismatch')
    s.require(not plan['events'] and not plan['tasks'] and not config['review'],
              'financial events detected; rebuild required')

def make_sql(meta, rows, expected, commit=False, finance_refresh=False):
    sid=meta["snapshot_id"]
    s.require(s.SHA.fullmatch(expected) and s.SHA.fullmatch(sid),"invalid CAS identity")
    s.require(sid==s.sha(s.canonical({k:v for k,v in meta.items() if k!="snapshot_id"}).encode()),
              "snapshot metadata identity mismatch")
    day=s.iso(meta["market_date"]); cutoff=s.iso(meta["asof"])
    s.require(meta["schema"]=="fin24-display-v1" and len(rows)==meta["codes"]>0,
              "display grain")
    data=[]
    for code,_,p in rows:
        s.validate_row(p,day)
        s.require(p["code"]==code,"display code")
        f={k:v for k,v in p.items() if k!="market"};m=p["market"]
        data.append((code,s.sha(s.canonical(f).encode()),s.sha(s.canonical(m).encode()),s.canonical(f),s.canonical(m)))
    # Reuse the exact reviewed FIN21-H SELECT, not a new reconciliation definition.
    export=Path(__file__).with_name("fin21_website_export.sql").read_text()
    prefix="COPY (\n";suffix="\n) TO STDOUT WITH (FORMAT CSV, HEADER TRUE);"
    s.require(export.count(prefix)==export.count(suffix)==1,"website export contract changed")
    obs=export.split(prefix,1)[1].split(suffix,1)[0]
    sql=s.BEGIN+"""
SET LOCAL search_path=pg_catalog,public,pg_temp;
DO $identity$
BEGIN
 IF current_database()<>'ashare' OR current_user<>'postgres'
 OR (SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname='fin24_display')
 IS DISTINCT FROM 'fin24_display_owner'
 OR EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='fin24_lab')
 THEN RAISE EXCEPTION 'production identity rejected'; END IF;
END $identity$;
-- Bound concurrent writes during the final evidence check and pointer switch.
LOCK TABLE public.stocks,public.daily_prices,public.financial_reports,
 public.job_runs,public.screen_results IN SHARE MODE NOWAIT;
CREATE TEMP TABLE p3_meta(j jsonb, expected text);
CREATE TEMP TABLE p3_in(code text PRIMARY KEY, finance_sha text, market_sha text, finance jsonb, market jsonb);
CREATE TEMP TABLE p3_counts(finance_inserted integer);
INSERT INTO pg_temp.p3_counts VALUES(0);
COPY pg_temp.p3_meta FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv([(s.canonical(meta),expected)])+"""
COPY pg_temp.p3_in FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv(data)+"""
CREATE TEMP TABLE p3_live AS
"""+obs+""";
DO $gate$
DECLARE j jsonb; old_id text; approved text; old_day date; old_asof date;
 n integer; sid text; day date; cutoff date; live_day date; scan jsonb;
 screen_n integer; candidate_n integer; covered_n integer; n_inserted integer;
BEGIN
 SELECT p3_meta.j,p3_meta.expected INTO STRICT j,approved FROM pg_temp.p3_meta;
 sid:=j->>'snapshot_id';day:=(j->>'market_date')::date;cutoff:=(j->>'asof')::date;n:=(j->>'codes')::int;
 SELECT snapshot_id INTO STRICT old_id FROM fin24_display.pointer WHERE singleton FOR UPDATE;
 IF old_id IS DISTINCT FROM approved THEN RAISE EXCEPTION 'stale CAS pointer'; END IF;
 SELECT market_date,asof INTO STRICT old_day,old_asof FROM fin24_display.snapshots WHERE snapshot_id=old_id;
 IF day<old_day OR NOT EXISTS(SELECT 1 FROM fin24_display.snapshots x WHERE x.snapshot_id=old_id
 AND x.formula_version=j->>'formula_version')
 THEN RAISE EXCEPTION 'display formula or date changed'; END IF;
 IF __FINANCE_REFRESH__ THEN
  IF cutoff<=old_asof OR NOT EXISTS(SELECT 1 FROM fin24_display.snapshots x WHERE x.snapshot_id=old_id
    AND x.source_sha<>j->>'source_sha' AND x.metadata->>'base_financial_sha'<>j->>'base_financial_sha')
  THEN RAISE EXCEPTION 'financial refresh must advance approved base'; END IF;
 ELSE
  IF old_asof<>cutoff OR (day=old_day AND sid<>old_id)
  OR NOT EXISTS(SELECT 1 FROM fin24_display.snapshots x WHERE x.snapshot_id=old_id
  AND x.source_sha=j->>'source_sha' AND x.metadata->>'base_financial_sha'=j->>'base_financial_sha')
  THEN RAISE EXCEPTION 'financial base/date changed'; END IF;
 END IF;
 SELECT trade_date,metrics INTO STRICT live_day,scan FROM public.job_runs
 WHERE job_type='daily_scan' AND status='success' ORDER BY finished_at DESC LIMIT 1;
 IF live_day<>day OR scan->>'screen_scope' IS DISTINCT FROM 'all_sh_sz_mainboard'
 THEN RAISE EXCEPTION 'production scan day/scope mismatch'; END IF;
 IF n<>(SELECT count(*) FROM pg_temp.p3_in) OR EXISTS(SELECT 1 FROM pg_temp.p3_in i
 WHERE i.finance->>'code' IS DISTINCT FROM i.code OR i.market->>'date' IS DISTINCT FROM j->>'market_date')
 THEN RAISE EXCEPTION 'input code/date mismatch'; END IF;
 IF NOT __FINANCE_REFRESH__ AND (
 n<>(SELECT count(*) FROM fin24_display.members WHERE snapshot_id=old_id)
 OR EXISTS(SELECT 1 FROM pg_temp.p3_in i LEFT JOIN fin24_display.members m
 ON m.snapshot_id=old_id AND m.code=i.code
 LEFT JOIN fin24_display.finance_versions f ON f.code=m.code AND f.finance_sha=m.finance_sha
 WHERE f.payload IS DISTINCT FROM i.finance))
 THEN RAISE EXCEPTION 'finance reuse mismatch'; END IF;
 IF EXISTS(
  (SELECT DISTINCT code FROM pg_temp.p3_live EXCEPT SELECT code FROM pg_temp.p3_in
   WHERE finance->'security'->>'scope'='both_codes')
  UNION ALL
  (SELECT code FROM pg_temp.p3_in WHERE finance->'security'->>'scope'='both_codes'
   EXCEPT SELECT DISTINCT code FROM pg_temp.p3_live))
 THEN RAISE EXCEPTION 'live universe changed'; END IF;
 IF EXISTS(SELECT 1 FROM public.financial_reports f JOIN pg_temp.p3_in i ON i.code=f.ts_code
 WHERE f.report_type='1' AND f.disclosed_at>cutoff)
 THEN RAISE EXCEPTION 'new production financial disclosure; refresh required'; END IF;
 IF EXISTS(SELECT 1 FROM pg_temp.p3_live WHERE top_count>1)
 THEN RAISE EXCEPTION 'ambiguous website observation'; END IF;
 -- Same field and date: apply the original FIN21-H tolerances. A suspended
 -- security may retain an older legacy quote, but never fill the new market row.
 IF EXISTS(
 SELECT 1 FROM pg_temp.p3_live l JOIN pg_temp.p3_in i USING(code)
 CROSS JOIN LATERAL (SELECT
 CASE WHEN l.field IN ('close_cny','market_cap_cny','provider_pb','provider_pe_ttm')
 THEN day ELSE to_date(i.finance->>'period','YYYYMMDD') END AS expected_day,
 CASE WHEN l.field IN ('close_cny','market_cap_cny','provider_pb','provider_pe_ttm')
 THEN (i.market->>l.field)::numeric ELSE (i.finance->'metrics'->l.field->>'value')::numeric END AS expected_value) v
 WHERE (l.observation_date=v.expected_day AND l.value IS NOT NULL AND v.expected_value IS NOT NULL
 AND abs(l.value::numeric-v.expected_value)>
 CASE WHEN l.field IN ('close_cny','provider_pb','provider_pe_ttm') THEN 0.00000001 ELSE 0.01 END)
 OR (l.field IN ('close_cny','market_cap_cny','provider_pb','provider_pe_ttm')
 AND (i.market->>'has_price')::boolean AND l.observation_date IS DISTINCT FROM day)
 )
 THEN RAISE EXCEPTION 'production comparison failed'; END IF;
 SELECT count(*),count(*) FILTER(WHERE r.is_candidate),
 count(*) FILTER(WHERE r.is_candidate AND i.code IS NOT NULL)
 INTO screen_n,candidate_n,covered_n
 FROM public.screen_results r JOIN public.job_runs k ON k.run_id=r.run_id AND k.status='success'
 JOIN public.stocks st USING(ts_code)
 LEFT JOIN pg_temp.p3_in i ON i.code=r.ts_code
 AND i.finance->'security'->>'scope'='both_codes'
 AND i.finance->'security'->>'listing_hint'='reported_listed_not_tradability_certified'
 WHERE r.trade_date=day AND r.strategy='netnet_v1';
 IF screen_n<=0 OR screen_n IS DISTINCT FROM (scan->>'rows_published')::int
 OR candidate_n<>covered_n THEN RAISE EXCEPTION 'published candidate coverage mismatch'; END IF;
 INSERT INTO fin24_display.snapshots(snapshot_id,source_sha,asof,market_date,formula_version,codes,metadata)
 VALUES(sid,j->>'source_sha',cutoff,day,j->>'formula_version',n,j) ON CONFLICT DO NOTHING;
 IF NOT EXISTS(SELECT 1 FROM fin24_display.snapshots x WHERE x.snapshot_id=sid AND x.metadata=j)
 THEN RAISE EXCEPTION 'snapshot collision'; END IF;
 INSERT INTO fin24_display.market_versions(code,market_sha,payload)
 SELECT code,market_sha,market FROM pg_temp.p3_in ON CONFLICT DO NOTHING;
 IF EXISTS(SELECT 1 FROM pg_temp.p3_in i JOIN fin24_display.market_versions m USING(code,market_sha)
 WHERE m.payload IS DISTINCT FROM i.market) THEN RAISE EXCEPTION 'market hash collision'; END IF;
 __STAGE_MEMBERS__
 IF n<>(SELECT count(*) FROM fin24_display.members WHERE snapshot_id=sid)
 OR EXISTS(SELECT 1 FROM pg_temp.p3_in i LEFT JOIN fin24_display.members newm ON newm.snapshot_id=sid AND newm.code=i.code
 WHERE newm.finance_sha IS DISTINCT FROM i.finance_sha OR newm.market_sha IS DISTINCT FROM i.market_sha)
 THEN RAISE EXCEPTION 'membership mismatch'; END IF;
 IF sid<>old_id THEN
  UPDATE fin24_display.pointer SET snapshot_id=sid WHERE singleton;
  IF __COMMIT_EVENT__ THEN
   INSERT INTO fin24_display.events(from_snapshot,to_snapshot,reason) VALUES(old_id,sid,'activate');
  END IF;
 END IF;
 IF n<>(SELECT count(*) FROM fin24_display.display_rows)
 OR EXISTS(SELECT 1 FROM fin24_display.display_rows d JOIN pg_temp.p3_in i USING(code)
 WHERE d.payload IS DISTINCT FROM (i.finance||jsonb_build_object('market',i.market)))
 THEN RAISE EXCEPTION 'reconstruction mismatch'; END IF;
 RAISE NOTICE 'P3: rows %, candidates %, covered %, finance versions inserted %',screen_n,candidate_n,covered_n,(SELECT finance_inserted FROM pg_temp.p3_counts);
END $gate$;
SELECT jsonb_build_object('snapshot_id',snapshot_id,'market_date',market_date,'asof',asof,
 'codes',codes,'finance_versions_inserted',(SELECT finance_inserted FROM pg_temp.p3_counts)) FROM fin24_display.snapshots
 WHERE snapshot_id=(SELECT snapshot_id FROM fin24_display.pointer WHERE singleton);
"""+("COMMIT;\n" if commit else "ROLLBACK;\n")
    if finance_refresh:
        members="""INSERT INTO fin24_display.finance_versions(code,finance_sha,payload)
 SELECT code,finance_sha,finance FROM pg_temp.p3_in ON CONFLICT DO NOTHING;
 GET DIAGNOSTICS n_inserted = ROW_COUNT;
 UPDATE pg_temp.p3_counts SET finance_inserted=n_inserted;
 IF EXISTS(SELECT 1 FROM pg_temp.p3_in i JOIN fin24_display.finance_versions f USING(code,finance_sha)
 WHERE f.payload IS DISTINCT FROM i.finance) THEN RAISE EXCEPTION 'finance version collision'; END IF;
 INSERT INTO fin24_display.members(snapshot_id,code,finance_sha,market_sha)
 SELECT sid,code,finance_sha,market_sha FROM pg_temp.p3_in ON CONFLICT DO NOTHING;"""
    else:
        members="""UPDATE pg_temp.p3_in i SET finance_sha=m.finance_sha
 FROM fin24_display.members m WHERE m.snapshot_id=old_id AND m.code=i.code;
 INSERT INTO fin24_display.members(snapshot_id,code,finance_sha,market_sha)
 SELECT sid,code,finance_sha,market_sha FROM pg_temp.p3_in ON CONFLICT DO NOTHING;"""
    return sql.replace("__COMMIT_EVENT__", "true" if commit else "false").replace(
        "__FINANCE_REFRESH__", "true" if finance_refresh else "false").replace("__STAGE_MEMBERS__",members)

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("snapshot","weekend","raw","base","reader","diagnostics","output"):
        p.add_argument("--"+k,type=Path,required=True)
    for k in ("snapshot-sha","source-sha","financial-sha","diagnostics-sha","h-sha"):
        p.add_argument("--"+k,required=True)
    p.add_argument("--preview",type=Path)
    p.add_argument("--preview-sha")
    p.add_argument("--expected-current",required=True)
    p.add_argument("--disclosure-work",type=Path)
    p.add_argument("--disclosure-plan-sha")
    p.add_argument("--apply",action="store_true")
    x=p.parse_args()
    s.require(not x.apply or all((x.preview,x.preview_sha,x.disclosure_work,x.disclosure_plan_sha)),
              "apply requires a reviewed preview and same-day disclosure evidence")
    with pipeline_lock():
        return refresh(x)


def refresh(x):
    # Caller holds the production pipeline lock for the entire operation.
    before=current()
    s.require(before["db"]=="ashare" and before["user"]=="postgres" and before["owner"]=="fin24_display_owner"
              and before["pointer"]==x.expected_current,"production identity/CAS")
    day=s.iso(before["scan_day"])
    x.output.mkdir(parents=True,exist_ok=False)
    def inspect():
        r=readiness.inspect(x.snapshot,x.snapshot_sha,x.weekend,x.raw,day)
        source_gate(r)
        return r
    receipt=inspect()
    (x.output/"readiness.json").write_text(s.canonical(receipt)+"\n")
    s.require(bool(x.preview)==bool(x.preview_sha),"preview path and approval required together")
    if not x.preview:
        x.preview=x.output/"market-preview"
        preview.build(x.base,x.source_sha,x.raw,day,x.preview)
        x.preview_sha=s.sha((x.preview/"manifest.json").read_bytes())
    manifest=s.decode(s.pinned(x.preview/"manifest.json",x.preview_sha))
    s.require(manifest["market_evidence"]==receipt["market"]["evidence"] and
              manifest["source_fin20_sha256"]==x.snapshot_sha,
              "preview evidence does not match current committed sources")
    selected=None
    for meta,rows in display.inputs(x):
        if meta["market_date"]==day: selected=(meta,rows)
    s.require(selected is not None,"preview does not match production date")
    s.require(inspect()==receipt,"financial or market inputs changed")
    if x.apply:
        plan,_=capture.load_plan(x.disclosure_work,x.disclosure_plan_sha)
        disclosure_gate(plan,capture.today().isoformat(),selected[0]["asof"])
    result=s.decode(db(make_sql(*selected,x.expected_current,commit=x.apply)))
    after=current()
    s.require(after["pointer"]==(result["snapshot_id"] if x.apply else before["pointer"]),
              "post-transaction pointer mismatch")
    result.update({"status":"APPLIED" if x.apply else "REHEARSAL_ROLLED_BACK",
                   "previous_snapshot":before["pointer"],"active_after":after["pointer"],
                   "financial_freshness_certified":False,"listing_certified":False,
                   "pit_certified":False,"market_preview_sha":x.preview_sha})
    (x.output/"report.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))
    return result

if __name__=="__main__":
    main()
