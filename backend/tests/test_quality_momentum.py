import unittest
from datetime import date,timedelta
from value_screener.quality_momentum import calculate, market_factors, percentile, comparable_period

class QualityMomentumTests(unittest.TestCase):
    def test_ties_and_reporting_period(self):
        self.assertEqual(percentile({"a":1,"b":1,"c":2}),{"a":.25,"b":.25,"c":1.})
        self.assertEqual(comparable_period(date(2026,12,4)),date(2026,9,30))
        self.assertEqual(comparable_period(date(2027,1,4)),date(2026,9,30))

    def test_rank_complete_inputs_and_no_future_statement(self):
        day=date(2026,12,4); period=comparable_period(day)
        codes=[f"60000{i}.SH" for i in range(6)]
        meta={c:{"name":c,"industry":"制造"} for c in codes}
        market={c:{"price":10.,"momentum60":.1+i*.05,"amount20_yuan":60e6} for i,c in enumerate(codes)}
        fin={c:{"report_date":period,"income_end_date":period,"cashflow_end_date":period,
                "ann_date":date(2026,10,25),"balance":{"total_assets":100},
                "income":{"n_income":i+1},"cashflow":{"n_cashflow_act":i+1},
                "quote":{"pb":6-i}} for i,c in enumerate(codes)}
        fin[codes[5]]["ann_date"]=day
        rows,coverage=calculate(day,meta,market,fin)
        self.assertEqual(coverage["ready"],5)
        self.assertEqual([r["ts_code"] for r in rows],[codes[4]])
        self.assertAlmostEqual(rows[0]["score"],1.)
        fin[codes[4]]["quote"]["pb"]=None
        rows,coverage=calculate(day,meta,market,fin)
        self.assertEqual(coverage["ready"],4)
        self.assertEqual(rows[0]["ts_code"],codes[3])

    def test_adjustment_invariance_and_gap(self):
        days=[date(2026,1,1)+timedelta(days=i) for i in range(61)]
        meta={"600001.SH":{}}
        rows=[("600001.SH",d,100+i,1.,60000.,1.) for i,d in enumerate(days)]
        scaled=[(c,d,p/2,v,a,2.) if i>=30 else (c,d,p,v,a,f)
                for i,(c,d,p,v,a,f) in enumerate(rows)]
        a=market_factors(iter(rows),meta,days)["600001.SH"]
        b=market_factors(iter(scaled),meta,days)["600001.SH"]
        self.assertAlmostEqual(a["momentum60"],b["momentum60"])
        self.assertAlmostEqual(a["momentum60"],.6)
        self.assertEqual(a["amount20_yuan"],60e6)
        self.assertEqual(market_factors(iter(rows[:30]+rows[31:]),meta,days),{})

    def test_no_coverage_not_zero_candidates(self):
        with self.assertRaises(RuntimeError):
            calculate(date(2026,12,4),{}, {}, {})
