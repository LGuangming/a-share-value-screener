import json
import unittest
from datetime import date
from dataclasses import replace
from pathlib import Path
from value_screener.bt05_actions import Actions
from value_screener.bt05_rights_stress import RightsStress,RightsEvent
from value_screener.bt05_portfolio import Portfolio,FeeSchedule
from value_screener.backtest_engine import BacktestConfig,Bar,Position

FIXTURE=Path(__file__).parent/"fixtures/bt05-i7-rights-no-subscription.json"

def event(i=0):
    d=json.loads(FIXTURE.read_text())["events"][i]
    return RightsEvent(**{**d,**{k:date.fromisoformat(d[k]) for k in ("record","ex","listed")}})

class RightsStressTest(unittest.TestCase):
    def position(self,rights=True):
        e=event()
        cfg=BacktestConfig(holding_sessions=20,stop_loss_rate=None)
        actions=Actions(blocked=[(e.ex,e.code)])
        p=Portfolio(cfg,FeeSchedule.fixed(cfg),actions,rights_stress=RightsStress([e]) if rights else None)
        p.holdings[e.code]=Position(e.code,1000,e.record,0,10.,5.)
        p.cash=89995.
        p.factors[e.code]=e.factor_before
        p.marks[e.code]=e.record_close
        p.previous=date(2020,8,18)
        p.index=7
        return e,p

    def bar(self,e):
        return Bar(e.code,e.ex,8.6,9.1,8.5,9.07,600000,9.5,7.7,True)

    def test_public_terms_reconcile(self):
        self.assertEqual(event().factor_basis,"issued")
        self.assertEqual(event(1).factor_basis,"offered")
        with self.assertRaisesRegex(ValueError,"factor"):
            replace(event(),factor_after=20.)

    def test_no_cash_no_shares_no_cost_change(self):
        e,p=self.position()
        record=p.step(e.ex,{e.code:self.bar(e)},set(),{e.code:e.factor_after},[])
        self.assertEqual(p.cash,89995.)
        self.assertEqual(p.holdings[e.code].size,1000)
        self.assertEqual(p.holdings[e.code].entry_price,10.)
        self.assertEqual(p.factors[e.code],e.factor_after)
        self.assertEqual(p.receivables,[])
        self.assertEqual(p.dividends_recognized,0.)
        self.assertEqual(record["equity"]["equity"],89995.+9070.)
        self.assertEqual(record["corporate_actions"][0]["type"],"RIGHTS_NO_SUBSCRIPTION_STRESS")
        self.assertEqual(record["corporate_actions"][0]["subscription_cash"],0.)
        restored=Portfolio.restore(p.cfg,p.fees,p.checkpoint(),p.actions,p.delistings,p.rights_stress)
        self.assertEqual(restored.checkpoint(),p.checkpoint())

    def test_original_gate_and_factor_mismatch(self):
        e,p=self.position(False)
        with self.assertRaisesRegex(ValueError,"Unsupported corporate action"):
            p.step(e.ex,{e.code:self.bar(e)},set(),{e.code:e.factor_after},[])
        e,p=self.position()
        with self.assertRaisesRegex(ValueError,"Unreconciled documented rights"):
            p.step(e.ex,{e.code:self.bar(e)},set(),{e.code:e.factor_after+.01},[])
        e,p=self.position()
        p.marks[e.code]=e.record_close+.01
        with self.assertRaisesRegex(ValueError,"Unreconciled documented rights"):
            p.step(e.ex,{e.code:self.bar(e)},set(),{e.code:e.factor_after},[])

    def test_no_release_of_unrelated_blocker(self):
        e,p=self.position()
        code="000717.SZ"
        p.holdings[code]=Position(code,100,e.record,0,3.,5.)
        p.marks[code]=3.
        p.factors[code]=5.
        p.actions.blocked[e.ex].add(code)
        with self.assertRaisesRegex(ValueError,"000717"):
            p.step(e.ex,{e.code:self.bar(e)},set(),{e.code:e.factor_after},[])

    def test_buy_gate_is_preserved(self):
        e,p=self.position()
        p.holdings={};p.marks={};p.factors={};p.candidates=[e.code]
        b=replace(self.bar(e),suspended=False)
        record=p.step(e.ex,{e.code:b},{e.code},{e.code:e.factor_after},[])
        self.assertEqual(record["fills"],[])
        self.assertEqual(p.blocked_buys,1)

if __name__=="__main__":unittest.main()
