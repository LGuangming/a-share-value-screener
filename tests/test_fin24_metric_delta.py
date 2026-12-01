import contextlib
from datetime import date
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from scripts import fin19_standardize as f
from scripts import fin19_metrics as metrics
from scripts import fin24_metric_delta as delta
import test_fin19_standardize as fixture

class MetricDeltaTests(unittest.TestCase):
    def test_reuse_change_add_and_full_reference(self):
        with tempfile.TemporaryDirectory() as d,contextlib.redirect_stdout(io.StringIO()):
            root=Path(d);weekend,raw=fixture.FinancialStandardizationTests().fixture(root)
            folder=raw/"financial/balancesheet"
            def add(name,rows):
                p=folder/(name+".jsonl.gz")
                fixture.write_gz(p,rows)
                p.with_name(name+".manifest.json").write_text(json.dumps(dict(
                    kind="balancesheet",format_version=1,source="Tushare official per-symbol",
                    currency="CNY",financial_amount_unit="RMB yuan",rows=len(rows),
                    compressed_bytes=p.stat().st_size,sha256=f.digest(p))))
            add("initial",[dict(fixture.ROW,ts_code="000002.SZ")])
            old=root/"old-ledger";base=root/"old-metrics"
            f.build(weekend,raw,old,date(2026,11,28));metrics.build(old,base)
            # Append a corrected version and a new mainboard code; later source
            # order can also shift IDs of other dependencies, so reuse is conservative.
            add("zz-next",[dict(fixture.ROW,ts_code="000001.SZ",total_cur_assets=85,
                ann_date="20261130",f_ann_date="20261130"),
                dict(fixture.ROW,ts_code="000003.SZ")])
            new=root/"new-ledger";reference=root/"reference"
            f.build(weekend,raw,new,date(2026,11,30));metrics.build(new,reference)
            sha=lambda p:f.digest(p/"manifest.json")
            result=delta.build(old,sha(old),base,sha(base),new,sha(new),root/"delta",reference,sha(reference))
            self.assertEqual(result["reused_codes"],1)
            self.assertEqual(result["changed_codes"],["000001.SZ"])
            self.assertEqual(result["added_codes"],["000003.SZ"])
            self.assertTrue(result["full_reference_equivalence"])
            self.assertFalse(result["eligible_for_fin20_publication"])
            with sqlite3.connect(root/"delta/metrics.sqlite3") as db:
                self.assertEqual(db.execute("SELECT value FROM metrics WHERE code='000001.SZ' AND metric='ncav'").fetchone()[0],45)
                self.assertEqual(db.execute("SELECT value FROM metrics WHERE code='000002.SZ' AND metric='ncav'").fetchone()[0],40)
            with self.assertRaises(ValueError):
                delta.build(old,"0"*64,base,sha(base),new,sha(new),root/"bad")
            same=delta.build(old,sha(old),base,sha(base),old,sha(old),root/"same",base,sha(base))
            self.assertEqual((same["reused_codes"],same["recalculated_codes"]),(2,0))
            self.assertTrue(same["full_reference_equivalence"])
