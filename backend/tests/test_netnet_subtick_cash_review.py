import unittest
from datetime import date
from value_screener import netnet_subtick_cash_review as r
from value_screener.bt05_actions import Actions
class TestSubtickReview(unittest.TestCase):
    def test_exact_event_only(self):
        other="600001.SH"
        a=Actions(blocked=[(r.EX,r.CODE),(r.EX,other)])
        p={"events":[{"code":r.CODE,"ex":r.EX.isoformat(),"id":r.CANDIDATE_ID,"kind":"blocked","reason":"factor_ratio_not_reconciled"}],"withholding_assumption":.2}
        e={"candidate_sha256":r.CANDIDATE_SHA,"candidate_id":r.CANDIDATE_ID,"status":"NETNET_ACTION_EVIDENCE","formal_backtest_ready":False,"reason":"FACTOR_RATIO_NOT_RECONCILED","code":600708,"day":20240725,"bars":{k:{"close":c,"factor":r.FACTOR,"factor_valid":True,"ohlcv_valid":True} for k,c in (("day_20240724",1.74),("day_20240725",1.76))}}
        b=r.overlay(a,p,r.CANDIDATE_SHA,e,[r.RECORD,r.EX])
        self.assertEqual(b.blocked[r.EX],{other})
        self.assertEqual(a.blocked[r.EX],{r.CODE,other})
        event=b.by_ex[r.EX][r.CODE]
        self.assertEqual(event.cash_per_old_share_net,.004)
        self.assertEqual(event.share_multiplier,1.)
        self.assertEqual(event.factor_before,event.factor_after)
        e["bars"]["day_20240725"]["factor"]=12.
        with self.assertRaises(ValueError):r.overlay(a,p,r.CANDIDATE_SHA,e,[r.RECORD,r.EX])
