"""Research policy safety regressions."""
import unittest
from datetime import date
from unittest.mock import patch
from value_screener import bt05_research as bt05
from value_screener.bt05_rounding_overlay import repair
from value_screener.bt05_dividend_capture import identity

class ResearchPolicies(unittest.TestCase):
    def test_resume_only_exact_key_and_age_unchanged(self):
        d=date(2024,1,2);code="000001.SZ"
        row=(code,d,10.,11.,9.,10.,100.,1.,11.,9.,True,True,True,1,
            True,date(2023,12,29),"within_snapshot_listing_dates_not_certified","NORMAL","historical_merged_not_certified")
        with patch.object(bt05,"day_rows",return_value=iter([row])):
            ages={code:120}
            _,bars,eligible,_=next(bt05.partition_days(None,None,None,[d],ages,120))
            self.assertTrue(bars[code].suspended);self.assertNotIn(code,eligible);self.assertEqual(ages[code],120)
        with patch.object(bt05,"day_rows",return_value=iter([row])):
            ages={code:120}
            _,bars,eligible,_=next(bt05.partition_days(None,None,None,[d],ages,120,{(code,d)}))
            self.assertFalse(bars[code].suspended);self.assertIn(code,eligible);self.assertEqual(ages[code],120)
    def test_rounding_cash_and_rejection(self):
        prior=date(2024,1,2);day=date(2024,1,3)
        row={"kind":"blocked","id":"a"*64,"code":"000001.SZ","ex":day.isoformat(),"source_ref":"fixture"}
        inv={"candidate_id":row["id"],"gap_sessions":0,"raw_rows":1,"prior_close":10.,"before_factor":1.,"after_factor":1.0204}
        raw={"div_proc":"实施","cash_div_tax":.2,"stk_div":0.,"record_date":"20240102","imp_ann_date":"20240101","pay_date":"20240103","div_listdate":None,"stk_bo_rate":0.,"stk_co_rate":0.}
        result=repair(row,inv,[raw],[prior,day],.2)
        self.assertIsNotNone(result)
        self.assertEqual(result["id"],identity({k:v for k,v in result.items() if k!="id"}))
        self.assertAlmostEqual(result["cash_per_old_share_net"],.16)
        self.assertIsNone(repair(row,dict(inv,after_factor=1.03),[raw],[prior,day],.2))
        self.assertIsNone(repair(row,inv,[dict(raw,cash_div_tax=None)],[prior,day],.2))
        self.assertIsNone(repair(row,dict(inv,gap_sessions=1),[raw],[prior,day],.2))
        self.assertIsNone(repair(row,inv,[dict(raw,record_date="20240101")],[prior,day],.2))
if __name__=="__main__":unittest.main()
