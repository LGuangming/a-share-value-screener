import unittest
from value_screener.bt05_concentration import concentration

class ConcentrationTests(unittest.TestCase):
    def test_nav_and_realized(self):
        r=concentration(100.,[("2024-01-02",110.),("2024-01-03",99.),("2024-02-01",108.9)],[15.,-8.,3.])
        self.assertAlmostEqual(r["total_return"],.089)
        self.assertAlmostEqual(r["max_drawdown"],-.1)
        self.assertAlmostEqual(r["realized_net_pnl"],10.)
        self.assertAlmostEqual(r["trade_concentration"]["TOP_1"]["static_nav_return_after_subtraction"],-.061)
        self.assertAlmostEqual(r["month_concentration"]["TOP_1"]["return_with_selected_month_growth_set_to_one"],-.01)
        self.assertEqual(r["drawdown_peak_date"],20240102)
        self.assertEqual(r["drawdown_trough_date"],20240103)
    def test_duplicate_day(self):
        with self.assertRaises(ValueError):concentration(100.,[("2024-01-02",100.),("2024-01-02",110.)],[])
    def test_rolling_windows(self):
        curve=[(f"2024-{i:02d}-28",100*1.01**i) for i in range(1,13)]
        r=concentration(100.,curve,[])
        self.assertEqual(r["rolling_12_month_windows"],1)
        self.assertAlmostEqual(r["rolling_12_month_min_return"],1.01**12-1)
        self.assertIsNone(r["trade_concentration"]["TOP_1"]["gross_profit_share"])
if __name__=="__main__":unittest.main()
