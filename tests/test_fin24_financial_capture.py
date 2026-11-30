import contextlib
from datetime import date
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import fin24_daily_capture_contract as c
from scripts import fin24_financial_capture as capture
from scripts import fin19_standardize as f
from scripts import fin24_finance_refresh as refresh
import test_fin19_standardize as fixture

class FakeProvider:
    def __init__(self):
        self.calls=[];self.empty_once=False
    def query(self,api,params,fields,retries):
        self.calls.append((api,params,retries))
        assert retries==1
        assert fields==",".join(c.FIELDS[api])
        if api=="disclosure_date":
            p=params["end_date"]
            return [{"ts_code":"000001.SZ","ann_date":"20261129","end_date":p,
                "pre_date":"20261129","actual_date":"20261129"},
                {"ts_code":"300001.SZ","ann_date":"20261129","end_date":p,
                "pre_date":"20261129","actual_date":"20261129"},
                {"ts_code":"000002.SZ","ann_date":"20261129","end_date":p,
                "pre_date":"20261129","actual_date":None}]
        if self.empty_once:
            self.empty_once=False;return []
        row={k:None for k in c.FIELDS[api]}
        row.update(ts_code=params["ts_code"],end_date=params["period"],ann_date="20261129")
        if api!="fina_indicator":
            row.update(report_type="1",comp_type="1",end_type="1",f_ann_date="20261129")
        if api=="income":row["revenue"]=0
        return [row]

class CaptureTests(unittest.TestCase):
    def test_resume_commit_and_fin19_source_inventory(self):
        with tempfile.TemporaryDirectory() as temp,contextlib.redirect_stdout(io.StringIO()):
            root=Path(temp);weekend,old=fixture.FinancialStandardizationTests().fixture(root)
            archive=root/"archive";raw=archive/"a-share-backtest/01_raw_data"
            raw.parent.mkdir(parents=True);old.rename(raw)
            (weekend/"unfinished.csv").write_text("task,status\n")
            work=root/"work";capture.workspace(archive,work)
            provider=FakeProvider()
            with patch.object(capture,"today",return_value=date(2026,11,30)),patch.object(capture,"now",return_value="2026-11-30T08:00:00+00:00"):
                plan=capture.discover(archive,work,"2026-11-30","2026-11-28",["20260930"],[],provider)
                self.assertEqual((plan["events"],len(plan["tasks"])),(1,4))
                approval=capture.sha((work/"plan.json").read_bytes())
                self.assertEqual(capture.discover(archive,work,"2026-11-30","2026-11-28",["20260930"],[],provider),plan)
                self.assertEqual(len(provider.calls),1)
                provider.empty_once=True
                report=capture.collect(work,approval,2,provider)
                self.assertEqual((report["status"],report["completed_tasks"]),("RETRY_REQUIRED",0))
                self.assertEqual(capture.collect(work,approval,2,provider)["completed_tasks"],2)
                with self.assertRaises(FileNotFoundError):
                    capture.seal(work,approval)
                self.assertFalse((work/"sealed").exists())
                self.assertEqual(capture.collect(work,approval,2,provider)["status"],"COMPLETE")
                n=len(provider.calls)
                self.assertEqual(capture.collect(work,approval,2,provider)["calls_this_run"],0)
                self.assertEqual(len(provider.calls),n)
                sealed=capture.seal(work,approval)
                self.assertEqual(sealed["tasks"],4)
                self.assertEqual(sealed["files"]["disclosure_date"],3)
                with self.assertRaises(ValueError):
                    capture.publish(archive,work,"0"*64)
                commit=capture.publish(archive,work,sealed["commit_sha256"])
                self.assertEqual(capture.publish(archive,work,sealed["commit_sha256"]),commit)
            specs=[x for x in f.sources(weekend,raw) if x[0]=="daily"]
            self.assertEqual(len(specs),5)
            path=raw/commit["relative"]/"income.jsonl.gz"
            rows=[json.loads(l) for l in gzip.decompress(path.read_bytes()).splitlines()]
            self.assertEqual(rows[0]["revenue"],0)
            self.assertIsNone(rows[0]["n_income"])
            # All five payloads plus commit must be included in one receipt.
            rel=Path(commit["relative"])
            added=[(rel/x).as_posix() for x in ["commit.json",*[k+".jsonl.gz" for k in c.KINDS]]]
            receipt={"decision":"NEW_RAW_FILES_REVIEW","old_raw_delta":{"added":added},
                "financial_cutoff":"2026-11-28","target_market_day":"2026-11-30"}
            with patch.object(refresh,"datetime",wraps=refresh.datetime) as clock:
                from datetime import datetime,timezone
                clock.fromisoformat.side_effect=datetime.fromisoformat
                clock.now.return_value=datetime(2026,11,30,10,tzinfo=timezone.utc)
                self.assertEqual(refresh.validate_additions(receipt,raw),[(rel/"commit.json").as_posix()])
                receipt["old_raw_delta"]["added"].pop()
                with self.assertRaises(ValueError):refresh.validate_additions(receipt,raw)
            # An incomplete (uncommitted) batch is not admitted.
            orphan=raw/c.ROOT/"day=20261130"/("batch="+"a"*64)
            orphan.mkdir(parents=True);(orphan/"income.jsonl.gz").write_bytes(b"partial")
            self.assertEqual(len([x for x in f.sources(weekend,raw) if x[0]=="daily"]),5)
            with self.assertRaises(ValueError):
                f.build(weekend,raw,root/"older",date(2026,11,28))
            ledger=root/"ledger";f.build(weekend,raw,ledger,date(2026,11,30))
            import sqlite3
            with sqlite3.connect(ledger/"financial.sqlite3") as db:
                self.assertEqual(db.execute("SELECT count(*) FROM sources WHERE source_class='daily'").fetchone()[0],5)
                self.assertEqual(db.execute("SELECT accepted_rows FROM sources WHERE source_class='daily' AND api='income'").fetchone()[0],1)

    def test_no_new_disclosure_does_not_publish_financial_batch(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";archive.mkdir()
            work=root/"work";capture.workspace(archive,work)
            provider=FakeProvider()
            with patch.object(capture,"today",return_value=date(2026,11,30)),patch.object(capture,"now",return_value="2026-11-30T08:00:00+00:00"):
                plan=capture.discover(archive,work,"2026-11-30","2026-11-30",["20260930"],[],provider)
                self.assertEqual(plan["tasks"],[])
                approval=capture.sha((work/"plan.json").read_bytes())
                sealed=capture.seal(work,approval)
                self.assertEqual(sealed["status"],"DISCLOSURE_ONLY_NO_FINANCE_CHANGE")
                with self.assertRaises(ValueError):
                    capture.publish(archive,work,sealed["commit_sha256"])
                self.assertEqual(len(provider.calls),1)

    def test_wrong_grain_and_truncation(self):
        row={k:None for k in c.FIELDS["income"]};row.update(ts_code="000001.SZ",end_date="20260930")
        with self.assertRaises(ValueError):c.rows_valid("income",[row],"20260930","000002.SZ")
        with self.assertRaises(ValueError):c.rows_valid("income",[row]*100,"20260930","000001.SZ")
        row.pop("revenue")
        with self.assertRaises(ValueError):c.rows_valid("income",[row],"20260930","000001.SZ")
