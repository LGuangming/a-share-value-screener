import unittest
from datetime import date
from value_screener.fundamental_backtest_signals import signals_for_day, enriched_events, usable_metadata, NET, QUALITY
class FundamentalSignalsTests(unittest.TestCase):
    def test_disclosure_and_missing_stress(self):
        row={"ts_code":"600001.SH","end_date":"20240930","f_ann_date":"20241030","ann_date":"20241030","report_type":"1","total_cur_assets":100,"total_liab":10,"total_assets":120}
        events=list(enriched_events([row],"balancesheet",{("600001.SH","20240930"):{date(2024,10,30)}}))
        valid=[e for e in events if e[4]=="calendar_correlated_not_pit_certified"]
        self.assertEqual(len(valid),1);self.assertEqual(valid[0][0],date(2024,10,31));self.assertIsNone(valid[0][8])
    def test_rank_and_no_future(self):
        day=date(2025,1,10);period=date(2024,9,30);ann=date(2024,10,30)
        meta={"600001.SH":{"name":"600001.SH","industry":"机械"}}
        row=("600001.SH",5,1,1,60000000,.15,period,ann,100000,1000,120000,1000,1000,1000,100,period,ann,10000,period,ann,8000)
        sig,stats=signals_for_day(day,[row],meta)
        self.assertEqual({s["strategy_id"] for s in sig},{NET,QUALITY})
        self.assertEqual(stats["net_ready"],1);self.assertEqual(stats["quality_ready"],1)
        with self.assertRaises(ValueError):signals_for_day(day,[row[:7]+(day,)+row[8:]],meta)
    def test_industry_unknown(self):
        self.assertEqual(usable_metadata({"a":{"industry":None},"b":{"industry":"银行"},"c":{"industry":"机械"}}),{"c":{"industry":"机械"}})
if __name__=="__main__":unittest.main()
