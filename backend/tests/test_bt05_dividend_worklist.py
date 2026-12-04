import unittest
from value_screener.bt05_dividend_worklist import diagnose


class DividendWorklistTests(unittest.TestCase):
    def row(self, **extra):
        r={"div_proc":"实施","cash_div_tax":0.15,"record_date":"20250122",
           "ex_date":"20250123","pay_date":"20250123","ann_date":"20250116","imp_ann_date":"20250118",
           "base_date":"20250120","base_share":1000.}
        r.update(extra)
        return r

    def test_missing_and_nonimplemented(self):
        self.assertEqual(diagnose([])["diagnostic"],"no_provider_row")
        self.assertEqual(diagnose([self.row(div_proc="预案")])["diagnostic"],"no_implemented_row")

    def test_duplicate_and_conflict(self):
        a=self.row()
        self.assertEqual(diagnose([a,a])["distinct_implemented_rows"],1)
        same=diagnose([a,self.row(ann_date="20250117")])
        self.assertEqual(same["diagnostic"],"multiple_implementations_same_economic_fields_review")
        self.assertTrue(same["ann_date_only_equivalent"])
        self.assertFalse(diagnose([a,self.row(ann_date="20250119")])["ann_date_only_equivalent"])
        self.assertFalse(diagnose([a,self.row(ann_date="20250117",end_date="20240930")])["ann_date_only_equivalent"])
        diff=diagnose([a,self.row(cash_div_tax=0.1461)])
        self.assertEqual(diff["diagnostic"],"multiple_implementations_economic_fields_differ")
        self.assertEqual(diff["varying_economic_fields"],["cash_div_tax"])
        self.assertEqual(len(diff["raw_rows"]),2)

    def test_v5_base_date_equivalence(self):
        a=self.row()
        b=self.row(ann_date="20250117",base_date="20250121")
        d=diagnose([a,b])
        self.assertEqual(d["implementation_equivalence"],"ann_date_and_base_date")
        self.assertFalse(d["ann_date_only_equivalent"])
        self.assertIsNone(diagnose([a,self.row(base_date="20250124")])["implementation_equivalence"])
        self.assertIsNone(diagnose([a,self.row(base_date="20250121",base_share=1001.)])["implementation_equivalence"])
