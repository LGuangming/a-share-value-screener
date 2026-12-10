"""Offline checks of the immutable handoff reader; no privileged operations."""
import importlib.util,json,tempfile,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("handoff",root/"ops/vps-control/handoff-oos-2026-dividend.py")
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
class TestHandoff(unittest.TestCase):
    def test_fixture_and_tamper(self):
        with tempfile.TemporaryDirectory() as t:
            base=Path(t);p=base/"year=2026/month=01/day=20260105";p.mkdir(parents=True)
            row={k:None for k in h.FIELDS.split(",")};row.update(ts_code="600000.SH",ex_date="20260105",div_proc="实施")
            raw=p/"payload.json";raw.write_text(json.dumps([row]))
            digest=h.digest(raw);data=p/f"dividend-{digest}.json";raw.rename(data)
            m={"version":1,"status":"DIVIDEND_CAPTURE_RESEARCH_NOT_CERTIFIED","source":"Tushare official dividend ex_date","ex_date":"2026-01-05","fields":h.FIELDS,"request":{"ex_date":"20260105"},"sha256":digest,"file":data.name,"bytes":data.stat().st_size,"rows":1,"empty_response":False,"captured_at_utc":"2026-12-10T01:00:00+00:00"}
            (p/"manifest.json").write_text(json.dumps(m))
            files,n,e=h.scan(base,["2026-01-05"]);self.assertEqual((len(files),n,e),(2,1,0))
            self.assertEqual(h.manifest(base,["2026-01-05"],files,n,e)["rows"],1)
            with self.assertRaises(ValueError):h.scan(base,["2026-01-05","2026-01-05"])
            data.write_text("[]")
            with self.assertRaises(ValueError):h.receipt(base,"2026-01-05")
    def test_frozen_dates(self):
        self.assertEqual(len(h.DAYS),223);self.assertEqual(h.DAYS,sorted(set(h.DAYS)))
        self.assertEqual(h.DAYS[0],"2026-01-05");self.assertEqual(h.DAYS[-1],"2026-12-04")
if __name__=="__main__":unittest.main()
