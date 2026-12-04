from datetime import date
import unittest
from value_screener.backtest_engine import Bar,BacktestConfig
from value_screener.bt05_portfolio import Portfolio,FeeSchedule
from value_screener.bt05_delistings import Delisting,Delistings

A="002118.SZ"
B="600588.SH"
D=[date(2025,1,n) for n in (2,3,6,7,8)]
def bar(c,d):
    return Bar(c,d,10.,10.,10.,10.,10000.,11.,9.)
class DelistingTests(unittest.TestCase):
    def build(self):
        cfg=BacktestConfig(max_positions=1,holding_sessions=1)
        events=Delistings([Delisting(A,D[2],D[1],D[3],"test evidence")])
        return cfg,events,Portfolio(cfg,FeeSchedule.fixed(cfg),delistings=events)
    def test_zero_recovery_not_sale_and_slot_released(self):
        cfg,events,p=self.build()
        p.step(D[0],{A:bar(A,D[0])},{A},{A:1.},[A])
        p.step(D[1],{A:bar(A,D[1])},{A},{A:1.},[])
        self.assertIn(A,p.holdings)
        r=p.step(D[2],{},set(),{},[B])
        self.assertIn(A,p.holdings)
        self.assertEqual(p.blocked_sells,1)
        self.assertEqual(r["corporate_actions"],[])
        cash=p.cash
        p=Portfolio.restore(cfg,FeeSchedule.fixed(cfg),p.checkpoint(),delistings=events)
        r=p.step(D[3],{B:Bar(B,D[3],1.,1.,1.,1.,10000.,1.1,.9)},{B},{B:1.},[A])
        self.assertNotIn(A,p.holdings)
        self.assertEqual(r["corporate_actions"][0]["type"],"DELISTING_ZERO_RECOVERY_STRESS")
        self.assertFalse(any(f["side"]=="SELL" for f in r["fills"]))
        self.assertEqual(p.closed,0)
        self.assertEqual(p.delisting_count,1)
        self.assertAlmostEqual(p.delisting_pnl,cash-cfg.initial_cash)
        self.assertEqual(p.metrics()["economic_exits"],1)
        self.assertEqual(p.metrics()["economic_win_rate"],0.)
        self.assertIn(B,p.holdings)
        self.assertGreaterEqual(p.cash,0.)
    def test_conflicting_bar_rejected(self):
        cfg,events,p=self.build()
        p.step(D[0],{A:bar(A,D[0])},{A},{A:1.},[A])
        p.step(D[1],{A:bar(A,D[1])},{A},{A:1.},[])
        p.step(D[2],{},set(),{},[])
        with self.assertRaisesRegex(ValueError,"Delisting evidence conflicts"):
            p.step(D[3],{A:bar(A,D[3])},{A},{A:1.},[])
    def test_future_announcement_not_applied_early(self):
        cfg,events,p=self.build()
        self.assertFalse(events.ended(A,D[0]))
        self.assertFalse(events.ended(A,D[2]))
        self.assertTrue(events.ended(A,D[3]))
        with self.assertRaises(ValueError):
            Delisting(A,D[4],D[1],D[3],"invalid")
if __name__=="__main__":unittest.main()
