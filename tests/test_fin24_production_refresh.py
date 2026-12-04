"""P3 regression: pure gates and disposable production-style PostgreSQL fixture."""
import copy
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import unittest

from scripts import fin24_production_refresh as p3
from scripts import fin24_postgres_sync as s
from scripts.fin24_financial_reader import MARKET_FIELDS

def row(day):
    return {"code":"000001.SZ","period":"20260930","company_type":"1","selection_status":"latest_observed_period",
            "metrics":{k:{"status":"unavailable","value":None,"unit":None} for k in s.METRICS},
            "statements":{k:{"status":"unavailable","group_id":None,"candidate_date":None} for k in s.APIS},
            "quality":{"checks":0,"outside_tolerance":0,"within_tolerance":0,"unavailable":0},
            "security":{"scope":"both_codes","listing_hint":s.LISTED},
            "market":{**dict.fromkeys(MARKET_FIELDS,None),"date":day,"status":"market_inputs_present",
                      "has_price":True,"has_daily_basic":True,"close_cny":10,"market_cap_cny":100,"provider_pb":2,"provider_pe_ttm":5}}

def meta(day):
    d={"schema":"fin24-display-v1","source_sha":"a"*64,"asof":"2026-11-28","market_date":day,
       "formula_version":"fixture","codes":1,"base_financial_sha":"b"*64}
    return {**d,"snapshot_id":s.sha(s.canonical(d).encode())}

def rows(day):
    r=row(day)
    return [(r["code"],s.sha(s.canonical(r).encode()),r)]

class ProductionRefreshTests(unittest.TestCase):
    def test_financial_review_block_persists(self):
        from scripts import fin24_production_scheduled as scheduled
        from scripts import fin24_production_finance_prepare as prep
        from scripts import fin24_production_finance_apply as apply
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        with TemporaryDirectory() as tmp:
            state=Path(tmp)
            with patch.object(scheduled,"private"),patch.object(scheduled,"load_config",return_value={}),patch.object(
                scheduled.daily,"run",return_value={"status":"FINANCIAL_REVIEW_REQUIRED","disclosure_events":1}) as run:
                self.assertEqual(scheduled.run(state/"config.json",state,True),3)
                self.assertTrue((state/"financial-review-block.json").is_file())
                self.assertEqual(scheduled.run(state/"config.json",state,True),3)
                run.assert_called_once()
        prep.gate({"status_counts":{"match":1}})
        with self.assertRaises(ValueError):prep.gate({"status_counts":{"value_difference":1}})
        b=meta("2026-11-30")
        ident=apply.identity(b,{"financial_sha":"b"*64,"diagnostics_sha":"c"*64})
        self.assertEqual(ident["snapshot_id"],s.sha(s.canonical({k:v for k,v in ident.items() if k!="snapshot_id"}).encode()))

    def test_daily_route(self):
        from scripts import fin24_production_daily as daily
        state={'db':'ashare','user':'postgres','owner':'fin24_display_owner','pointer':'a'*64,
               'active_day':'2026-11-30','scan_day':'2026-11-30','active_asof':'2026-11-28'}
        self.assertEqual(daily.route(state,'2026-12-01'),'ALREADY_CURRENT')
        state['scan_day']='2026-12-01'
        self.assertEqual(daily.route(state,'2026-12-01'),'REFRESH')
        self.assertEqual(daily.route(state,'2026-12-02'),'REFRESH')
        with self.assertRaises(ValueError):daily.route(state,'2026-11-30')
        with self.assertRaises(ValueError):daily.route({**state,'db':'ashare_test'},'2026-12-01')

    def test_source_and_disclosure_gates(self):
        empty={"added":[],"missing":[],"changed":[]}
        ready={"market":{"status":"VERIFIED"},"decision":"FINANCE_CUTOFF_OLDER","old_raw_delta":empty,"weekend_delta":empty}
        p3.source_gate(ready)
        for bad in ({**ready,"decision":"NEW_RAW_FILES_REVIEW"},
                    {**ready,"old_raw_delta":{**empty,"added":["new"]}},
                    {**ready,"market":{"status":"NOT_READY"}}):
            with self.assertRaises(ValueError):p3.source_gate(bad)
        plan={"config":{"asof":"2026-11-30","since":"2026-11-28","review":[],
              "periods":sorted(d.strftime("%Y%m%d") for d in p3.capture.recent_closed_quarters(date(2026,11,30)))},
              "events":0,"tasks":[]}
        p3.disclosure_gate(plan,"2026-11-30","2026-11-28")
        with self.assertRaises(ValueError):p3.disclosure_gate({**plan,"events":1},"2026-11-30","2026-11-28")

    def test_transaction_mode_and_identity(self):
        old,new=meta("2026-11-27"),meta("2026-11-30")
        sql=p3.make_sql(new,rows("2026-11-30"),old["snapshot_id"])
        self.assertTrue(sql.endswith("ROLLBACK;\n"))
        self.assertIn("IF false THEN\n   INSERT INTO fin24_display.events",sql)
        self.assertNotIn("INSERT INTO fin24_display.finance_versions",sql)
        self.assertTrue(p3.make_sql(new,rows("2026-11-30"),old["snapshot_id"],True).endswith("COMMIT;\n"))
        with self.assertRaises(ValueError):p3.make_sql(new,rows("2026-11-30"),"invalid")
        with self.assertRaises(ValueError):p3.make_sql({**new,"codes":2},rows("2026-11-30"),old["snapshot_id"])

    @unittest.skipUnless(os.environ.get("GITHUB_ACTIONS")=="true" and
                         os.environ.get("FIN24_DB_URL")=="postgresql://fixture_admin:fixture_only@127.0.0.1:5432/ashare_test",
                         "disposable GitHub fixture only")
    def test_postgres_rehearsal_apply_and_reject(self):
        # The CI service is disposable. Never run on a user database.
        base=os.environ["FIN24_DB_URL"]
        def run(sql,url=base):
            return subprocess.run(["psql",url,"-X","-qAt","-w","-v","ON_ERROR_STOP=1","-f","-"],
                   input=sql,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout.strip()
        run("CREATE ROLE fin24_display_owner NOLOGIN;\nDO $$ BEGIN IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='postgres') THEN CREATE ROLE postgres SUPERUSER NOLOGIN; END IF; END $$;\nCREATE DATABASE ashare;")
        url=base.rsplit("/",1)[0]+"/ashare"
        def prod(sql):return run("SET SESSION AUTHORIZATION postgres;\n"+sql,url)
        old,new=meta("2026-11-27"),meta("2026-11-30")
        oid,nid=old["snapshot_id"],new["snapshot_id"]
        r=row(old["market_date"]);f={k:v for k,v in r.items() if k!="market"};m=r["market"]
        fh,mh=[s.sha(s.canonical(v).encode()) for v in (f,m)]
        schema=(Path(__file__).resolve().parents[1]/"database/fin24-display-schema.sql").read_text()
        prod("CREATE SCHEMA fin24_display AUTHORIZATION fin24_display_owner;\n"+schema+"""
CREATE TABLE public.stocks(ts_code text PRIMARY KEY);
CREATE TABLE public.daily_prices(ts_code text,trade_date date,close numeric,market_cap_yuan numeric,pb numeric,raw jsonb);
CREATE TABLE public.financial_reports(ts_code text,kind text,end_date date,disclosed_at date,report_type text,raw jsonb);
CREATE TABLE public.job_runs(run_id integer,job_type text,trade_date date,status text,finished_at timestamptz,metrics jsonb);
CREATE TABLE public.screen_results(ts_code text,trade_date date,strategy text,run_id integer,is_candidate boolean);
INSERT INTO public.stocks VALUES ('000001.SZ');
INSERT INTO public.daily_prices VALUES ('000001.SZ','2026-11-30',10,100,2,'{"pe_ttm":5}');
INSERT INTO public.job_runs VALUES (1,'daily_scan','2026-11-30','success',now(),'{"rows_published":1,"screen_scope":"all_sh_sz_mainboard"}');
INSERT INTO public.screen_results VALUES ('000001.SZ','2026-11-30','netnet_v1',1,true);
COPY fin24_display.snapshots(snapshot_id,source_sha,asof,market_date,formula_version,codes,metadata) FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv([(oid,old["source_sha"],old["asof"],old["market_date"],old["formula_version"],1,s.canonical(old))])+"""
COPY fin24_display.finance_versions FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv([(r["code"],fh,s.canonical(f))])+"""
COPY fin24_display.market_versions FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv([(r["code"],mh,s.canonical(m))])+"""
COPY fin24_display.members FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv([(oid,r["code"],fh,mh)])+
"UPDATE fin24_display.pointer SET snapshot_id='"+oid+"';")
        self.assertEqual(json.loads(prod(p3.make_sql(new,rows(new["market_date"]),oid)))["snapshot_id"],nid)
        self.assertEqual(prod("SELECT snapshot_id FROM fin24_display.pointer;"),oid)
        self.assertEqual(prod("SELECT count(*) FROM fin24_display.market_versions;"),"1")
        prod("UPDATE public.daily_prices SET close=11;")
        with self.assertRaises(subprocess.CalledProcessError):prod(p3.make_sql(new,rows(new["market_date"]),oid,True))
        self.assertEqual(prod("SELECT snapshot_id FROM fin24_display.pointer;"),oid)
        prod("UPDATE public.daily_prices SET close=10;")
        changed=rows(new["market_date"])
        changed[0][2]["quality"]["checks"]=1
        changed[0][2]["quality"]["unavailable"]=1
        with self.assertRaises(subprocess.CalledProcessError):prod(p3.make_sql(new,changed,oid,True))
        self.assertEqual(json.loads(prod(p3.make_sql(new,rows(new["market_date"]),oid,True)))["snapshot_id"],nid)
        self.assertEqual(prod("SELECT count(*) FROM fin24_display.finance_versions;"),"1")
        self.assertEqual(prod("SELECT count(*) FROM fin24_display.market_versions;"),"2")
        self.assertEqual(prod("SELECT count(*) FROM fin24_display.events;"),"1")
        with self.assertRaises(subprocess.CalledProcessError):prod(p3.make_sql(new,rows(new["market_date"]),oid,True))
        prod(p3.make_sql(new,rows(new["market_date"]),nid,True))
        self.assertEqual(prod("SELECT count(*) FROM fin24_display.events;"),"1")

        # Explicitly reviewed newer financial base: same market date allowed.
        changed_meta={k:v for k,v in new.items() if k!="snapshot_id"}
        changed_meta.update(asof="2026-12-01",source_sha="c"*64,base_financial_sha="d"*64)
        changed_meta["snapshot_id"]=s.sha(s.canonical(changed_meta).encode())
        with self.assertRaises(subprocess.CalledProcessError):
            prod(p3.make_sql(changed_meta,changed,nid,True))
        trial=json.loads(prod(p3.make_sql(changed_meta,changed,nid,finance_refresh=True)))
        self.assertEqual(trial["finance_versions_inserted"],1)
        self.assertEqual(prod("SELECT count(*) FROM fin24_display.finance_versions;"),"1")
        self.assertEqual(prod("SELECT snapshot_id FROM fin24_display.pointer;"),nid)
        applied=json.loads(prod(p3.make_sql(changed_meta,changed,nid,True,finance_refresh=True)))
        self.assertEqual(applied["snapshot_id"],changed_meta["snapshot_id"])
        self.assertEqual(applied["finance_versions_inserted"],1)
        self.assertEqual(prod("SELECT count(*) FROM fin24_display.finance_versions;"),"2")
        self.assertEqual(prod("SELECT count(*) FROM fin24_display.market_versions;"),"2")
        self.assertEqual(prod("SELECT count(*) FROM fin24_display.events;"),"2")
