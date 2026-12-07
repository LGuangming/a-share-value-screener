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
    def test_entry_exposure_cap_and_restore(self):
        from value_screener.bt05_portfolio import Portfolio,FeeSchedule
        from value_screener.backtest_engine import Bar,BacktestConfig
        cfg=BacktestConfig()
        d1=date(2024,1,2);d2=date(2024,1,3)
        codes=[f"600{i:03d}.SH" for i in range(5)]
        def bars(d):
            return {c:Bar(c,d,10.,10.,10.,10.,10000.,11.,9.) for c in codes}
        factors={c:1. for c in codes}
        for cap in (.2,.4,.6,.8,1.):
            p=Portfolio(cfg,FeeSchedule.fixed(cfg),exposure_cap=cap)
            p.step(d1,bars(d1),set(codes),factors,codes)
            p.step(d2,bars(d2),set(codes),factors,[])
            invested=sum(x.size*10. for x in p.holdings.values())
            self.assertLessEqual(invested,100000*cap)
            self.assertGreater(invested,100000*cap-6000)
            restored=Portfolio.restore(cfg,FeeSchedule.fixed(cfg),p.checkpoint(),exposure_cap=cap)
            self.assertEqual(restored.exposure_cap,cap)
            self.assertEqual(restored.checkpoint(),p.checkpoint())
    def test_rejection_reason(self):
        prior=date(2024,1,2);day=date(2024,1,3)
        row={"kind":"blocked","id":"a"*64,"code":"000001.SZ","ex":day.isoformat(),"source_ref":"fixture"}
        inv={"candidate_id":row["id"],"gap_sessions":0,"raw_rows":1,"prior_close":10.,"before_factor":1.,"after_factor":1.0204}
        raw={"div_proc":"实施","cash_div_tax":.2,"stk_div":0.,"record_date":"20240102","imp_ann_date":"20240101","pay_date":"20240103","div_listdate":None,"stk_bo_rate":0.,"stk_co_rate":0.}
        why=[]
        self.assertIsNone(repair(row,dict(inv,gap_sessions=1),[raw],[prior,day],.2,why))
        self.assertEqual(why,["GAP_OR_ROW_COUNT"])
        why=[]
        self.assertIsNone(repair(row,dict(inv,after_factor=1.03),[raw],[prior,day],.2,why))
        self.assertEqual(why,["ROUNDING_INTERVAL"])
        why=[]
        self.assertIsNone(repair(row,inv,[dict(raw,cash_div_tax=None)],[prior,day],.2,why))
        self.assertEqual(why,["INVALID_OR_MISSING_CASH_OR_TOTAL_SHARES"])
    def test_subcent_cash_evidence_and_settlement(self):
        import json,tempfile
        from pathlib import Path
        from value_screener.bt05_actions import Actions
        from value_screener.bt05_portfolio import Portfolio,FeeSchedule
        from value_screener.backtest_engine import Bar,BacktestConfig
        from value_screener.technical_research import sha256
        prior=date(2024,1,2);day=date(2024,1,3);pay=date(2024,1,4);warm=date(2023,12,29)
        code="000001.SZ"
        row={"kind":"blocked","id":"a"*64,"code":code,"ex":day.isoformat(),"source_ref":"fixture"}
        inv={"candidate_id":row["id"],"gap_sessions":0,"raw_rows":1,"prior_close":10.,"before_factor":1.,"after_factor":1.}
        raw={"div_proc":"实施","cash_div_tax":.003,"stk_div":0.,"record_date":"20240102","imp_ann_date":"20240101","pay_date":"20240104","div_listdate":None,"stk_bo_rate":0.,"stk_co_rate":0.}
        evidence={"classification":"SUBCENT_CASH_ROUNDS_TO_PRIOR_CLOSE","gross_cash":.003,"share_rate":0.,"prior_close":10.,"factor_before":1.,"factor_after":1.,"rounded_reference_price":10.}
        self.assertIsNone(repair(row,inv,[raw],[warm,prior,day,pay],.2))
        repaired=repair(row,inv,[raw],[warm,prior,day,pay],.2,zero_evidence=(evidence,"b"*64))
        self.assertIsNotNone(repaired)
        self.assertEqual(repaired["kind"],"cash_only")
        self.assertEqual(repaired["share_multiplier"],1.)
        doc={"status":"DIVIDEND_CANDIDATES_NOT_REVIEWED","formal_backtest_ready":False,"from":prior.isoformat(),"through":pay.isoformat(),"withholding_assumption":.2,
             "counts":{"candidate":1,"blocked":0},"events":[repaired]}
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"actions.json";p.write_text(json.dumps(doc))
            actions,_=Actions.load(p,[warm,prior,day,pay],prior,pay,sha256(p))
            cfg=BacktestConfig();portfolio=Portfolio(cfg,FeeSchedule.fixed(cfg),actions)
            def bars(d):return {code:Bar(code,d,10.,10.,10.,10.,10000.,11.,9.)}
            portfolio.step(warm,bars(warm),{code},{code:1.},[code])
            portfolio.step(prior,bars(prior),{code},{code:1.},[])
            shares=portfolio.holdings[code].size
            cash=portfolio.cash
            ex=portfolio.step(day,bars(day),{code},{code:1.},[])
            self.assertAlmostEqual(ex["dividend_receivable"],shares*.0024)
            self.assertEqual(portfolio.holdings[code].size,shares)
            self.assertAlmostEqual(portfolio.cash,cash)
            paid=portfolio.step(pay,bars(pay),{code},{code:1.},[])
            self.assertAlmostEqual(paid["dividend_receivable"],0.)
            self.assertAlmostEqual(portfolio.cash,cash+shares*.0024)
            self.assertEqual(portfolio.action_count,1)
            # A modified amount cannot be legitimized by simply rebuilding row identity.
            bad=dict(repaired,cash_per_old_share_gross=.01,cash_per_old_share_net=.008)
            bad["id"]=identity({k:v for k,v in bad.items() if k!="id"})
            p.write_text(json.dumps(dict(doc,events=[bad])))
            with self.assertRaises(ValueError):Actions.load(p,[warm,prior,day,pay],prior,pay,sha256(p))
    def test_random_rank_preserves_pool_and_seed(self):
        codes=[f"600{i:03d}.SH" for i in range(20)]
        d=date(2024,1,2)
        ranked=bt05.random_rank(codes,d,11)
        self.assertEqual(sorted(ranked),sorted(codes))
        self.assertEqual(ranked,bt05.random_rank(list(reversed(codes)),d,11))
        self.assertNotEqual(ranked,bt05.random_rank(codes,d,23))
if __name__=="__main__":unittest.main()
