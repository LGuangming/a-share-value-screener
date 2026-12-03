import unittest
from datetime import date
from value_screener.bt05_dividend_reconcile import candidate, equivalent_implementation

class H1V5Equivalence(unittest.TestCase):
    def setUp(self):
        self.a = dict(ts_code="601880.SH", end_date="20241231",
            ann_date="20250627", div_proc="实施", stk_div=0.,
            stk_bo_rate=None, stk_co_rate=None, cash_div=.0239,
            cash_div_tax=.0239, record_date="20250721", ex_date="20250722",
            pay_date="20250722", div_listdate=None, imp_ann_date="20250715",
            base_date="20250714", base_share=2357176.7213)
        self.b = dict(self.a, ann_date="20250328", base_date="20250721")

    def test_real_case(self):
        day = date(2025,7,22)
        result = candidate("601880.SH", day,
            (date(2025,7,21),2.7894,1.57), (day,2.8254,1.57),
            [self.a,self.b],.2,"fixture")
        self.assertEqual(result["kind"],"cash_only")
        self.assertEqual(len(result["raw_row_sha256s"]),2)
        self.assertEqual(result["implementation_equivalence"],"ann_date_and_base_date")

    def test_conflicts(self):
        for changes in (dict(base_share=1),dict(cash_div_tax=.03),
                        dict(base_date="20250722"),dict(base_date=None),
                        dict(ann_date="20250716"),dict(pay_date="20250723")):
            with self.subTest(changes=changes):
                row, hashes = equivalent_implementation([self.a,dict(self.b,**changes)])
                self.assertIsNone(row)
                self.assertEqual(len(hashes),2)

if __name__ == "__main__":
    unittest.main()
