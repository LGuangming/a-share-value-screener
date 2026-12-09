"""Reconcile bundled read-only holdout observations against actual research receipts."""
import json
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[2]
class OosPublication(unittest.TestCase):
    def test_receipt_equity_reconciliation(self):
        doc=json.loads((ROOT/"strategies/oos-2026-results.json").read_text())
        curves=json.loads((ROOT/"strategies/oos-2026-series.json").read_text())
        self.assertIs(doc["formal_backtest_ready"],False)
        self.assertIs(curves["formal_backtest_ready"],False)
        for name,key,metric in (("netnet","netnet","netnet"),("ma","frozen","frozen_v2"),("ma","original","original")):
            report=doc[name]["report"]
            m=report[metric]
            self.assertIs(report["formal_backtest_ready"],False)
            self.assertEqual(curves["series"][key]["detail_sha256"],report["equity_detail_sha256"])
            points=[(p["day"],p["equity"]) for p in curves["series"][key]["points"]]
            self.assertEqual(len(points),report["sessions"])
            self.assertEqual(points[0][0].replace("-",""),str(report["start"]))
            self.assertEqual(points[-1][0].replace("-",""),str(report["end"]))
            dates=[d for d,_ in points]
            self.assertEqual(dates,sorted(set(dates)))
            peak=100000.;worst=0.
            for _,v in points:
                self.assertGreaterEqual(v,0)
                peak=max(peak,v);worst=min(worst,v/peak-1)
            self.assertAlmostEqual(m["total_return"],points[-1][1]/100000-1,places=8)
            self.assertAlmostEqual(m["max_drawdown"],worst,places=8)
            self.assertAlmostEqual(m["annualized_return"],(points[-1][1]/100000)**(252/len(points))-1,places=8)
if __name__=="__main__":unittest.main()
