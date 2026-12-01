import contextlib
import csv
from decimal import Decimal
from contextlib import closing
from datetime import date
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from scripts import fin19_standardize as s
from scripts import fin19_metrics as m
from scripts import fin19_quality as q
from scripts import fin20_archive as a
from scripts import fin21_latest as latest
from scripts import fin21_acceptance as acceptance
from scripts import fin21_website_reconcile as website
from scripts import fin21_followup as followup
from scripts import fin24_financial_reader as reader
from scripts import fin24_postgres_sync as sync
import test_fin19_standardize as fixture


def daily(raw,stamp):
    from datetime import datetime
    d=datetime.strptime(stamp,"%Y%m%d").date()
    suffix=f"year={d.year}/month={d.month:02d}/day={stamp}"
    records=[]
    with closing(a.connection()) as con:
        for ds in sorted(latest.market.DATASETS):
            path=raw/ds/(suffix+".parquet")
            path.parent.mkdir(parents=True,exist_ok=True)
            if ds=="daily_prices":
                sql=f"SELECT '000001.SZ' ts_code,DATE '{d}' trade_date,10.0 AS \"close\" UNION ALL SELECT '000002.SZ',DATE '{d}',20.0"
            elif ds=="daily_basic":
                sql=f"""SELECT '000001.SZ' ts_code,DATE '{d}' trade_date,0.01 total_mv,0.001 total_share,2.0 pb,5.0 pe_ttm
                        UNION ALL SELECT '000002.SZ',DATE '{d}',0.04,0.002,3.0,6.0"""
            else:
                sql=f"SELECT '000001.SZ' ts_code,DATE '{d}' trade_date"
            con.execute("COPY ("+sql+") TO "+a.literal(path)+" (FORMAT PARQUET)")
            n=con.execute("SELECT count(*) FROM read_parquet(?)",[str(path)]).fetchone()[0]
            meta={"dataset":ds,"object_key":latest.market.PREFIX+"/"+path.relative_to(raw).as_posix(),
                  "trade_date":d.isoformat(),"status":"verified_daily_partition","format_version":1,
                  "rows":n,"parquet_bytes":path.stat().st_size,"sha256":s.digest(path)}
            path.with_suffix(".manifest.json").write_text(json.dumps(meta))
            records.append(meta)
    cal=raw/"trade_calendar"/(suffix+".json")
    cal.parent.mkdir(parents=True,exist_ok=True)
    cal.write_text(json.dumps({"trade_date":d.isoformat(),"exchange":"SSE","is_open":True}))
    commit=raw/"_incremental/market"/f"year={d.year}/day={stamp}.json"
    commit.parent.mkdir(parents=True,exist_ok=True)
    commit.write_text(json.dumps({"status":"verified_market_day","trade_date":d.isoformat(),"datasets":records}))


@unittest.skipUnless(importlib.util.find_spec("duckdb"),"Parquet runtime required")
class LatestTests(unittest.TestCase):
    def test_full_published_snapshot_latest(self):
        with tempfile.TemporaryDirectory() as d,contextlib.redirect_stdout(io.StringIO()):
            root=Path(d);new,old=fixture.FinancialStandardizationTests().fixture(root)
            archive=root/"archive";raw=archive/"a-share-backtest/01_raw_data"
            raw.parent.mkdir(parents=True);old.rename(raw)
            (new/"unfinished.csv").write_text("task,status\n")
            ledger=root/"ledger";metrics=root/"metrics";quality=root/"quality"
            s.build(new,raw,ledger,date(2026,11,28))
            m.build(ledger,metrics);q.build(ledger,metrics,raw,quality)
            stage=root/"stage";restored=root/"restored"
            a.build(ledger,metrics,quality,new,raw,stage)
            a.restore(stage,raw,restored)
            approve=s.digest(stage/"manifest.json")
            a.publish(stage,raw,restored,archive,approve)
            snap=archive/"a-share-backtest/financial_snapshots"/("snapshot=2026-11-28-"+approve[:16])
            daily(raw,"20261127")
            out=root/"latest"
            latest.build(snap,raw,approve,out)
            doc=json.loads((out/"manifest.json").read_text())
            self.assertEqual(doc["codes"],2)
            self.assertEqual(doc["market_date"],"2026-11-27")
            self.assertFalse(doc["pit_certified"])
            self.assertEqual(len(doc["files"]),7)
            with closing(a.connection()) as con:
                def read(name):
                    return "read_parquet("+a.literal(out/(name+".parquet"))+")"
                rows=con.execute("SELECT code,period,ncav,ncav_status FROM "+read("financial_metrics")+" ORDER BY code").fetchall()
                self.assertEqual(rows,[("000001.SZ","20251231",40.0,"ok"),("000002.SZ",None,None,"no_observed_financial_period")])
                self.assertEqual(con.execute("SELECT market_cap_cny,market_shares,cap_to_positive_ncav FROM "+read("valuation_metrics")+" WHERE code='000001.SZ'").fetchone(),(100.0,10.0,2.5))
                self.assertEqual(con.execute("SELECT count(*) FROM "+read("statement_versions")).fetchone()[0],2)
                self.assertEqual(con.execute("SELECT count(*) FROM "+read("financial_statements")).fetchone()[0],6)
                self.assertEqual(con.execute("SELECT count(*) FROM "+read("strategy_inputs")+" WHERE eligibility_certified").fetchone()[0],0)
            from scripts import fin24_daily_readiness as readiness
            from scripts import fin24_market_preview as preview
            from scripts import fin24_finance_refresh as refresh
            status=readiness.inspect(snap,approve,new,raw,"2026-11-27")
            self.assertEqual(status["decision"],"REUSE_PINNED_FIN20")
            self.assertEqual(status["market"]["status"],"VERIFIED")
            self.assertEqual(status["old_raw_delta"]["added"],[])
            with self.assertRaises(ValueError):
                refresh.validate_additions(status,raw)
            late=readiness.inspect(snap,approve,new,raw,"2026-11-30")
            self.assertEqual(late["decision"],"FINANCE_CUTOFF_OLDER")
            self.assertEqual(late["market"]["status"],"NOT_READY")
            # Same-day market preview must reproduce all market-dependent values.
            prev=root/"preview-same"
            preview.build(out,s.digest(out/"manifest.json"),raw,"2026-11-27",prev)
            with closing(a.connection()) as con:
                cols="code,market_date,period,market_status,has_price,has_daily_basic,report_age_days,"+",".join(reader.MARKET_FIELDS)
                one="SELECT "+cols+" FROM read_parquet(?)"
                self.assertEqual(con.execute(one+" ORDER BY code",[str(prev/"market_preview.parquet")]).fetchall(),
                                 con.execute(one+" ORDER BY code",[str(out/"valuation_metrics.parquet")]).fetchall())
            daily(raw,"20261130")
            late=readiness.inspect(snap,approve,new,raw,"2026-11-30")
            self.assertEqual(late["market"]["status"],"VERIFIED")
            self.assertEqual(late["decision"],"FINANCE_CUTOFF_OLDER")
            later=root/"preview-later"
            p=preview.build(out,s.digest(out/"manifest.json"),raw,"2026-11-30",later)
            self.assertEqual((p["financial_cutoff"],p["market_date"]),("2026-11-28","2026-11-30"))
            self.assertFalse(p["eligible_for_fin24_activation"])
            with self.assertRaises(ValueError):
                acceptance.load(later,s.digest(later/"manifest.json"))
            # Added raw evidence is independently pinned, never a new cutoff by itself.
            import shutil
            source=next((raw/"financial/income").glob("*.jsonl.gz"))
            newfile=source.with_name("new.jsonl.gz")
            shutil.copyfile(source,newfile)
            marker=source.with_name(source.name.replace(".jsonl.gz",".manifest.json"))
            added=json.loads(marker.read_text())
            added["captured_at_utc"]="2026-11-30T00:00:00+00:00"
            newmarker=newfile.with_name("new.manifest.json")
            newmarker.write_text(json.dumps(added))
            changed=readiness.inspect(snap,approve,new,raw,"2026-11-30")
            self.assertEqual(changed["decision"],"NEW_RAW_FILES_REVIEW")
            self.assertEqual(len(changed["added_raw_evidence"]),2)
            added["captured_at_utc"]="2026-11-29T00:00:00+00:00"
            newmarker.write_text(json.dumps(added))
            oldcapture=readiness.inspect(snap,approve,new,raw,"2026-11-30")
            self.assertNotEqual(oldcapture["raw_inventory_sha256"],changed["raw_inventory_sha256"])
            with self.assertRaises(ValueError):
                refresh.validate_additions(oldcapture,raw)
            newfile.unlink();newmarker.unlink()
            # Immutable source metadata drift blocks rather than silently replacing old source.
            original=marker.read_bytes();marker.write_bytes(original+b" ")
            drift=readiness.inspect(snap,approve,new,raw,"2026-11-30")
            self.assertEqual(drift["decision"],"BLOCK_SOURCE_CHANGE")
            marker.write_bytes(original)
            reference=root/"reference"
            latest.build(snap,raw,approve,reference,optimized=False)
            acceptance.compare(reference,out,s.digest(reference/"manifest.json"),s.digest(out/"manifest.json"))
            diag=root/"diagnostics"
            acceptance.diagnose(out,s.digest(out/"manifest.json"),diag)
            self.assertTrue((diag/"exceptions.csv").is_file())
            self.assertTrue((diag/"metric_exceptions.csv").is_file())
            self.assertTrue((diag/"accounting_checks.parquet").is_file())
            export=root/"website.csv"
            with export.open("w",newline="",encoding="utf-8") as stream:
                writer=csv.writer(stream)
                writer.writerow(website.HEADER)
                for field,(_,_,scope,_) in website.FIELDS.items():
                    if scope=="financial":
                        writer.writerow(("000001.SZ",field,"2026-03-31","",1))
                    else:
                        writer.writerow(("000001.SZ",field,"2026-11-27",
                            {"close_cny":"10","market_cap_cny":"100","provider_pb":"2",
                             "provider_pe_ttm":"5"}[field],1))
            report=website.reconcile(out,s.digest(out/"manifest.json"),export,
                                     s.digest(export),root/"website-review")
            self.assertEqual(report["status_counts"],{"fin21_only_code":8,
                              "match":4,"report_period_difference":4})
            self.assertEqual(report["rows"],16)
            self.assertFalse(report["website_live_parity_certified"])
            h=root/"website-review"
            sha=s.digest(h/"report.json")
            diagnostics=followup.build(out,s.digest(out/"manifest.json"),h,sha,root/"followup")
            self.assertEqual(diagnostics["scope_counts"],{"both_codes":1,"fin21_only_code":1})
            self.assertEqual(diagnostics["codes"],2)
            self.assertEqual(diagnostics["pe_diagnostic_counts"],{"fin21_only_code":1,"match":1})
            with self.assertRaises(ValueError):
                followup.build(out,s.digest(out/"manifest.json"),h,"0"*64,root/"wrong-h")
            projection=root/"projection"
            manifest=reader.build(out,s.digest(out/"manifest.json"),projection)
            self.assertEqual(manifest["codes"],2)
            data=json.loads((projection/"financial.json").read_text())
            self.assertEqual(data["rows"][0]["metrics"]["ncav"]["value"],40.0)
            self.assertEqual(data["rows"][0]["market"]["provider_pe_ttm"],5.0)
            self.assertEqual(data["rows"][1]["metrics"]["ncav"]["value"],None)
            self.assertEqual(data["rows"][1]["metrics"]["ncav"]["status"],"no_observed_financial_period")
            self.assertEqual(manifest["files"]["financial.json"]["sha256"],s.digest(projection/"financial.json"))
            fsha=manifest["files"]["financial.json"]["sha256"]
            from scripts import fin24_split_storage_proof as split
            split_result=split.build(projection,fsha,later,s.digest(later/"manifest.json"),root/"split")
            self.assertEqual(split_result["finance_versions_reused"],2)
            self.assertEqual(split_result["new_finance_versions_second_day"],0)
            self.assertEqual(split_result["reconstructed_rows"],4)
            self.assertEqual(split_result["counts"],{"finance_versions":2,"market_versions":4,"snapshots":2,"members":4})
            self.assertEqual(split_result["financial_cutoff"],"2026-11-28")
            self.assertEqual(split_result["market_dates"],["2026-11-27","2026-11-30"])
            self.assertFalse(split_result["eligible_for_fin24_activation"])
            with self.assertRaises(ValueError):
                split.build(projection,fsha,prev,s.digest(prev/"manifest.json"),root/"same-day-split")
            dsha=s.digest(root/"followup/report.json")
            meta,rows=sync.prepare(projection,fsha,s.digest(out/"manifest.json"),root/"followup",dsha,sha)
            self.assertEqual(len(rows),2)
            self.assertEqual(meta["review_counts"].get("legacy_pe_missing",0),0)
            self.assertEqual(rows[0][2]["metrics"]["ncav"]["value"],40.0)
            with self.assertRaises(ValueError):
                sync.prepare(projection,"0"*64,s.digest(out/"manifest.json"),root/"followup",dsha,sha)
            if os.environ.get("FIN24_DB_URL"):
                self.verify_postgres_sync(meta,rows,root/"split")
            with self.assertRaises(ValueError):
                reader.build(out,s.digest(out/"manifest.json"),projection)
            with self.assertRaises(ValueError):
                website.reconcile(out,s.digest(out/"manifest.json"),export,
                                  "0"*64,root/"bad-website")
            with self.assertRaises(ValueError):
                acceptance.compare(reference,out,"0"*64,s.digest(out/"manifest.json"))
            with self.assertRaises(ValueError):
                latest.build(snap,raw,"0"*64,root/"wrong")
            with self.assertRaises(ValueError):
                latest.build(snap,raw,approve,root/"future","2026-11-29")
            # A newer observed but incomplete commit must fail closed.
            marker=raw/"_incremental/market/year=2026/day=20261128.json"
            marker.write_text("{}")
            with self.assertRaises((ValueError,FileNotFoundError)):
                latest.build(snap,raw,approve,root/"bad")

    def verify_postgres_sync(self,meta,rows,proof):
        from urllib.parse import urlsplit
        u=urlsplit(os.environ["FIN24_DB_URL"])
        self.assertEqual((u.hostname,u.path,u.username),("127.0.0.1","/ashare_test","fixture_admin"))
        sync.execute((Path(__file__).resolve().parents[1]/"database/fin24-research-schema.sql").read_text())
        first=json.loads(sync.execute(sync.stage_sql(meta,rows)))
        self.assertEqual(first["new_row_versions"],2)
        self.assertIsNone(first["active_shadow_snapshot"])
        again=json.loads(sync.execute(sync.stage_sql(meta,rows)))
        self.assertEqual((again["new_row_versions"],again["reused_row_versions"]),(0,2))
        sid=meta["snapshot_id"]
        sync.execute(sync.switch_sql(sid,"none","activate"))
        self.assertEqual(sync.execute("SELECT count(*) FROM fin24_research.shadow_financial_metrics;"),"56")
        self.assertEqual(sync.execute("SELECT count(*) FROM fin24_research.shadow_current_listed;"),"0")
        self.assertEqual(sync.execute("SELECT value FROM fin24_research.shadow_financial_metrics WHERE code='000001.SZ' AND metric='ncav';"),"40.0")
        # Simulated next snapshot: one immutable row reused, one revised.
        changed=json.loads(json.dumps(rows[0][2]))
        changed["metrics"]["ncav"]["value"]=41.0
        delta=[(rows[0][0],sync.sha(sync.canonical(changed).encode()),changed),rows[1]]
        next_meta={**meta,"financial_sha":"f"*64}
        next_meta.pop("snapshot_id")
        next_meta={"snapshot_id":sync.sha(sync.canonical(next_meta).encode()),**next_meta}
        next_id=next_meta["snapshot_id"]
        result=json.loads(sync.execute(sync.stage_sql(next_meta,delta)))
        self.assertEqual((result["new_row_versions"],result["reused_row_versions"]),(1,1))
        self.assertEqual(result["active_shadow_snapshot"],sid)
        with self.assertRaises(RuntimeError):
            sync.execute(sync.switch_sql(next_id,"none","activate"))
        with self.assertRaises(RuntimeError):
            sync.execute(sync.stage_sql(next_meta,rows))
        self.assertEqual(sync.execute("SELECT count(*) FROM fin24_research.row_versions;"),"3")
        sync.execute(sync.switch_sql(next_id,sid,"activate"))
        self.assertEqual(sync.execute("SELECT value FROM fin24_research.shadow_financial_metrics WHERE code='000001.SZ' AND metric='ncav';"),"41.0")
        sync.execute(sync.switch_sql(sid,next_id,"rollback"))
        self.assertEqual(sync.execute("SELECT value FROM fin24_research.shadow_financial_metrics WHERE code='000001.SZ' AND metric='ncav';"),"40.0")
        self.assertEqual(sync.execute("SELECT count(*) FROM fin24_research.shadow_events;"),"3")
        # FIN24-D read-only rejection gate in this disposable CI database.
        from scripts import fin24_lab as lab
        with self.assertRaises(RuntimeError):
            lab.storage_report(20)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"legacy.jsonl"
            path.write_text('{"table":"capture","row":{"schema":"fin24-d-legacy-v1","observed_at":"2026-11-28T00:00:00Z","scan_date":"2026-11-27"}}\\n')
            with self.assertRaises(ValueError):
                lab.read_capture(path,s.digest(path))
            with self.assertRaises(ValueError):
                lab.read_capture(path,"0"*64)


        # Same disposable CI database, restricted test identity for lab guard.
        from unittest.mock import patch
        actual_execute=sync.execute
        actual_execute("""CREATE ROLE fin24_owner NOLOGIN;
          GRANT CREATE ON DATABASE ashare_test TO fin24_owner;
          CREATE SCHEMA fin24_lab;
          CREATE TABLE fin24_lab.identity(singleton boolean PRIMARY KEY,purpose text,legacy_capture jsonb);
          INSERT INTO fin24_lab.identity VALUES(true,'fin24-shadow-isolated-v1',NULL);
          GRANT USAGE ON SCHEMA fin24_lab,fin24_research,public TO fin24_owner;
          GRANT SELECT,UPDATE ON fin24_lab.identity TO fin24_owner;
          GRANT SELECT ON fin24_research.shadow_rows,fin24_research.snapshots,fin24_research.shadow_events,fin24_research.shadow_pointer TO fin24_owner;
          GRANT SELECT,INSERT ON fin24_research.row_versions,fin24_research.snapshot_members TO fin24_owner;
          GRANT INSERT ON fin24_research.snapshots,fin24_research.shadow_events TO fin24_owner;
          -- The actual lab owner owns snapshots; CI uses a delegated owner.
          GRANT REFERENCES(snapshot_id) ON fin24_research.snapshots TO fin24_owner;
          GRANT UPDATE ON fin24_research.shadow_pointer TO fin24_owner;
          GRANT USAGE ON ALL SEQUENCES IN SCHEMA fin24_research TO fin24_owner;
          GRANT SELECT,INSERT,TRUNCATE ON public.stocks,public.daily_prices,public.price_history,
            public.financial_reports,public.financial_fetch_log,public.job_runs,public.screen_results TO fin24_owner;""")
        with patch.object(sync,"execute",side_effect=lambda sql:actual_execute("SET ROLE fin24_owner;\n"+sql)):
            parity=lab.verify_shadow(meta,rows)
            self.assertEqual(parity["codes"],2)
            self.assertEqual(parity["metrics"],56)
            result=lab.stage_approved(meta,rows,sid,True)
            self.assertEqual(result["stage"]["new_row_versions"],0)
            self.assertEqual(result["active_after"],sid)
            with self.assertRaises(RuntimeError):
                lab.stage_approved(meta,rows,"none",False)
            retention=lab.storage_report(20)
            self.assertEqual(retention["snapshot_count"],2)
            self.assertEqual(retention["prune_candidates"],[])
            from scripts import fin24_dual_sync as dual
            metas,members=dual.prepare(proof,s.digest(proof/"report.json"),meta,rows)
            first=json.loads(sync.execute(dual.stage_sql(meta,metas,members)))
            self.assertEqual((first["new_finance_versions"],first["new_market_versions"],first["reconstructed_rows"]),(2,4,4))
            self.assertIsNone(first["active_snapshot"])
            again=json.loads(sync.execute(dual.stage_sql(meta,metas,members)))
            self.assertEqual((again["new_finance_versions"],again["new_market_versions"]),(0,0))
            old_id,new_id=[x["snapshot_id"] for x in metas]
            sync.execute(dual.switch_sql(old_id,"none","activate"))
            with self.assertRaises(RuntimeError):
                sync.execute(dual.switch_sql(new_id,"none","activate"))
            sync.execute(dual.switch_sql(new_id,old_id,"activate"))
            self.assertEqual(sync.execute("SELECT distinct asof||'|'||market_date FROM fin24_dual.active_rows;"),"2026-11-28|2026-11-30")
            self.assertEqual(sync.execute("SELECT count(*) FROM fin24_dual.active_rows;"),"2")
            with self.assertRaises(RuntimeError):
                sync.execute(dual.switch_sql(old_id,new_id,"activate"))
            sync.execute(dual.switch_sql(old_id,new_id,"rollback"))
            self.assertEqual(sync.execute("SELECT DISTINCT market_date FROM fin24_dual.active_rows;"),"2026-11-27")
            self.assertEqual(sync.execute("SELECT snapshot_id FROM fin24_research.shadow_pointer WHERE singleton;"),sid)
            self.assertEqual(sync.execute("SELECT count(*) FROM fin24_dual.events;"),"3")
        # D7: distinct display schema; the old pointer must never change.
        from scripts import fin24_display_lab as display
        with self.assertRaises(RuntimeError):
            display.initialize()
        actual_execute("GRANT CREATE ON DATABASE ashare_test TO fin24_owner; CREATE ROLE fin24_reader NOLOGIN;")
        def fixture_display_meta(day):
            body={"source_sha":meta["source_sha"],"asof":meta["asof"],"market_date":day,
                  "formula_version":meta["formula_version"],"codes":len(rows),"production_published":False}
            return {**body,"snapshot_id":sync.sha(sync.canonical(body).encode())}
        d0=fixture_display_meta("2026-11-27");d1=fixture_display_meta("2026-11-30")
        newer=[]
        for code,_,p in rows:
            row=json.loads(json.dumps(p))
            row["market"]["date"]="2026-11-30"
            newer.append((code,sync.sha(sync.canonical(row).encode()),row))
        with patch.object(sync,"execute",side_effect=lambda sql:actual_execute("SET ROLE fin24_owner;\n"+sql)):
            display.initialize()
            first=json.loads(sync.execute(display.stage_sql(d0,rows)))
            second=json.loads(sync.execute(display.stage_sql(d1,newer)))
            self.assertEqual(first["finance_reused"],0)
            self.assertEqual(second["finance_reused"],2)
            self.assertEqual(second["market_reused"],0)
            self.assertEqual(display.verify(d1,newer),2)
            with self.assertRaises(RuntimeError):
                sync.execute(display.switch_sql(d0,"none","activate","f"*64))
            # Synthetic capture identities exercise the SQL gate only; actual
            # same-day comparison is separately tested and required by CLI.
            for d,expected,rr in [(d0,"none",rows),(d1,d0["snapshot_id"],newer)]:
                sync.execute(lab.guarded("UPDATE fin24_lab.identity SET legacy_capture="+
                    sync.canonical({"capture_sha":"f"*64,"scan_date":d["market_date"]}).join(["'","'::jsonb"])+" WHERE singleton;"))
                sync.execute(display.switch_sql(d,expected,"activate","f"*64))
                self.assertEqual(display.verify(d,rr,True),2)
            with self.assertRaises(RuntimeError):
                sync.execute(display.switch_sql(d0,"none","rollback"))
            sync.execute(display.switch_sql(d0,d1["snapshot_id"],"rollback"))
            self.assertEqual(display.verify(d0,rows,True),2)
            self.assertEqual(sync.execute(lab.guarded("SELECT snapshot_id FROM fin24_research.shadow_pointer WHERE singleton;")),sid)
        # The CI database is disposed after the job. No production role changes.
        capture=actual_execute((Path(__file__).resolve().parents[1]/"scripts/fin24_legacy_capture.sql").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"legacy.jsonl";path.write_text(capture+"\n")
            cm,cr=lab.read_capture(path,s.digest(path))
            self.assertGreater(len(cr["stocks"]),0)
            self.assertGreater(len(cr["screen_results"]),0)
            from scripts.fin24_next_session import capture_export
            web=Path(tmp)/"website.csv"
            cap=capture_export(path,s.digest(path),web)
            self.assertEqual(cap["capture_sha256"],s.digest(path))
            self.assertEqual(cap["website_export_sha256"],s.digest(web))
            original=actual_execute((Path(__file__).resolve().parents[1]/"scripts/fin21_website_export.sql").read_text())
            original_path=Path(tmp)/"original.csv";original_path.write_text(original+"\n")
            self.assertEqual(website.read_website(web),website.read_website(original_path))

            with patch.object(sync,"execute",side_effect=lambda sql:actual_execute("SET ROLE fin24_owner;\n"+sql)):
                sync.execute(lab.import_sql(cm,cr,s.digest(path)))
                comparison=lab.compare_legacy(meta,rows,Path(__file__).resolve().parents[1]/"scripts/fin21_website_export.sql")
                self.assertFalse(comparison["scan_date_matches"])
                self.assertFalse(comparison["comparison_pass"])
                self.assertGreater(comparison["cells"],0)



    def test_fin24_homepage_rejects_empty_or_stale_screen(self):
        from scripts.fin24_lab_http import homepage_counts
        meta={"asof":"2026-11-28","market_date":"2026-11-30","snapshot_id":"a"*64}
        label="行情 2026-11-30 · 财务截止 2026-11-28 · 快照 aaaaaaaaaaaa · 已发布候选覆盖 "
        good=("<p>当前筛选 7 / 3,193 只</p><p>"+label+"7/7</p>").encode()
        empty=("<p>当前筛选 0 / 0 只</p><p>"+label+"0/0</p>").encode()
        self.assertTrue(homepage_counts(good,meta,3193,7,7)["pass"])
        self.assertFalse(homepage_counts(empty,meta,3193,7,7)["pass"])
        self.assertFalse(homepage_counts(good.replace(b"2026-11-30",b"2026-11-27"),meta,3193,7,7)["pass"])
        self.assertFalse(homepage_counts(b"<script>"+good+b"</script>"+empty,meta,3193,7,7)["pass"])
        self.assertFalse(homepage_counts(good.replace(b"7/7",b"6/7"),meta,3193,7,7)["pass"])

    def test_fin24_next_session_date_gate(self):
        from scripts.fin24_next_session import validate_dates
        validate_dates("2026-11-30","2026-11-30","2026-11-27","2026-11-30")
        for dates in (("2026-11-28","2026-11-30","2026-11-27","2026-11-30"),
                      ("2026-11-30","2026-11-27","2026-11-27","2026-11-27"),
                      ("2026-11-30","2026-11-30","2026-11-27","2026-11-27")):
            with self.subTest(dates=dates),self.assertRaises(ValueError):
                validate_dates(*dates)

    def test_reader_numeric_contract(self):
        for value,expected in [(None,None),(0,0),(Decimal("0.00"),0.0),
                               (Decimal("1234567890123.45"),1234567890123.45),
                               (Decimal("-2.125"),-2.125),(1.25,1.25)]:
            self.assertEqual(reader.json_number(value),expected)
        for value in (True,Decimal("NaN"),Decimal("Infinity"),float("inf"),
                      Decimal("0.123456789012345678901"),2**53,Decimal(2**53),
                      float(2**53),"100"):
            with self.subTest(value=value),self.assertRaises(ValueError):
                reader.json_number(value)

    def test_followup_hints_are_evidence_not_certification(self):
        d="2026-11-28"
        e=[(1,{"list_status":"L","list_date":"20200101"})]
        self.assertEqual(followup.listing(e,d)[0],"reported_listed_not_tradability_certified")
        self.assertEqual(followup.listing(e+[(2,{"list_status":"D","list_date":"20200101"})],d)[0],"conflicting_stock_basic_evidence")
        self.assertEqual(followup.listing([],d)[0],"no_stock_basic_evidence")
        self.assertEqual(followup.listing([(3,{"list_status":"D","list_date":"20200101","delist_date":"20251001"})],d)[0],"delist_date_on_or_before_cutoff")
        for value,status,hint in [(1,"ok","provider_pe_missing_positive_fin21_ttm_profit"),
                                  (0,"ok","provider_pe_missing_nonpositive_fin21_ttm_profit"),
                                  (None,"missing","provider_pe_missing_ttm_profit_unavailable")]:
            self.assertEqual(followup.pe_hint({"status":"both_missing"},value,status,True),hint)
        self.assertEqual(followup.pe_hint({"status":"website_value_missing"},1,"ok",True),"website_export_missing_provider_pe")

    def test_website_difference_classifications(self):
        d="2026-11-27"
        f=(d,Decimal("10"))
        for w,expected in [
            ((d,Decimal("10.000000001"),1),"match"),
            ((d,Decimal("10.01"),1),"value_difference"),
            ((d,None,1),"website_value_missing"),
            ((d,None,2),"website_ambiguous_latest"),
            ((None,None,0),"website_observation_missing"),
            (("2026-11-26",Decimal("10"),1),"market_date_difference"),
            (None,"fin21_only_code")]:
            self.assertEqual(website.classify(f,w,"close_cny")[0],expected)
        self.assertEqual(website.classify((d,None),(d,None,1),"close_cny")[0],"both_missing")
        self.assertEqual(website.classify(None,(d,None,1),"close_cny")[0],"website_only_code")
        with self.assertRaises(ValueError):
            website.number("NaN")

    def test_website_export_rejects_duplicate_and_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"web.csv"
            for duplicate in (False,True):
                with p.open("w",newline="") as stream:
                    w=csv.writer(stream)
                    w.writerow(website.HEADER)
                    w.writerow(("000001.SZ","close_cny","2026-11-27","10",1))
                    if duplicate:
                        w.writerow(("000001.SZ","close_cny","2026-11-27","10",1))
                with self.assertRaises(ValueError):
                    website.read_website(p)

    def test_latest_period_no_fallback_and_type_conflict(self):
        with closing(a.connection()) as con:
            con.execute("""CREATE TEMP TABLE metrics AS SELECT * FROM (VALUES
                ('000001.SZ','20251231','1','ok'),
                ('000001.SZ','20260930','1','no_value'),
                ('000002.SZ','20251231','1','ok'),
                ('000002.SZ','20260930','1','ok'),
                ('000002.SZ','20260930','2','ok'),
                ('000003.SZ','20261231','1','ok')) t(code,period,comp_type,status)""")
            con.execute("CREATE TEMP TABLE daily_prices AS SELECT '000003.SZ' ts_code")
            con.execute("CREATE TEMP TABLE daily_basic AS SELECT '000003.SZ' ts_code")
            latest.select_latest(con,"2026-11-28")
            self.assertEqual(con.execute("SELECT code,period,comp_type,selection_status FROM latest ORDER BY code").fetchall(),[
                ("000001.SZ","20260930","1","latest_observed_period"),
                ("000002.SZ","20260930",None,"ambiguous_or_unknown_company_type"),
                ("000003.SZ",None,None,"no_observed_financial_period")])

    def test_market_day_no_silent_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            raw=Path(d)
            daily(raw,"20261126");daily(raw,"20261127")
            self.assertEqual(latest.market_day(raw,"2026-11-28",None),date(2026,11,27))
            self.assertEqual(latest.market_day(raw,"2026-11-28","2026-11-26"),date(2026,11,26))
            p=raw/"daily_basic/year=2026/month=11/day=20261127.parquet"
            with p.open("ab") as stream:
                stream.write(b"x")
            with closing(a.connection()) as con,self.assertRaises(ValueError):
                latest.market_views(con,raw,date(2026,11,27))


if __name__=="__main__":
    unittest.main()
