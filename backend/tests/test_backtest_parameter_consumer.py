import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

path=Path(__file__).resolve().parents[2]/"ops/vps-control/backtest-parameter-consumer.py"
spec=importlib.util.spec_from_file_location("consumer",path)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class ConsumerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve()
        for name in ("requests","statuses","work","results"): (self.root/name).mkdir()
        self.p=dict(strategy_id=m.REVERSAL,initial_cash=100000,holding_sessions=10,max_positions=5,exposure_cap_percent=40,stop_loss_percent=None,min_reversal_signals=10)
        self.id=m.job_id(self.p)
        self.path=self.root/"requests"/(self.id+".json")
        self.status=self.root/"statuses"/(self.id+".json")
        self.doc=dict(schema=m.SCHEMA,profile=m.PROFILE,engine_revision=m.REVISION,job_id=self.id,parameters=self.p,args=m.arguments(self.p),submitted_at="2026-12-07T00:00:00Z",formal_backtest_ready=False)
        self.save()
    def tearDown(self):self.tmp.cleanup()
    def save(self):self.path.write_text(json.dumps(self.doc))
    def run_job(self,runner):return m.consume(self.root,self.root,self.root,self.root,runner,lambda out,p,i,rid,target:target.write_text(json.dumps({"run_id":rid})))
    def fake(self,engine,python,research,out,p):
        self.assertEqual(p,self.p)
        self.assertEqual(json.loads(self.status.read_text())["state"],"running")
        (out/"report.json").write_text(json.dumps(dict(status="PARAMETER_RUN_COMPLETED_NOT_CERTIFIED",formal_backtest_ready=False,sessions=1338,parameters=m.expected_params(p),run_id="a"*64,metrics=dict(total_return=.2,annualized_return=.04,max_drawdown=-.1,closed_trades=10))))
    def test_complete_and_no_rerun(self):
        self.assertEqual(self.run_job(self.fake),"COMPLETED")
        self.assertEqual(json.loads(self.status.read_text())["state"],"completed")
        self.assertTrue((self.root/"results"/(self.id+".json")).is_file())
        self.assertEqual(self.run_job(self.fake),"IDLE")
    def test_reject_tampering(self):
        self.doc["args"]=["run","evil"];self.save()
        self.assertEqual(self.run_job(lambda *a:self.fail("must not run")),"INVALID_REQUEST")
        self.assertEqual(json.loads(self.status.read_text())["error_code"],"INVALID_REQUEST")
    def test_symlink(self):
        self.path.unlink();self.path.symlink_to("/etc/passwd")
        self.assertEqual(self.run_job(lambda *a:self.fail("must not run")),"INVALID_REQUEST")
    def test_interruption(self):
        m.publish(self.status,self.id,"running")
        self.assertEqual(self.run_job(lambda *a:self.fail("must not run")),"IDLE")
        self.assertEqual(json.loads(self.status.read_text())["state"],"interrupted")
    def test_wrong_report(self):
        def wrong(*a):
            self.fake(*a)
            p=a[3]/"report.json";doc=json.loads(p.read_text());doc["parameters"]["initial_cash"]=1;p.write_text(json.dumps(doc))
        self.assertEqual(self.run_job(wrong),"FAILED")
        self.assertEqual(json.loads(self.status.read_text())["state"],"failed")
    def test_types_and_mapping(self):
        for key,v in [("initial_cash",True),("max_positions",0),("exposure_cap_percent",40.0),("strategy_id",m.TREND)]:
            with self.assertRaises(ValueError):m.validate(dict(self.p,**{key:v}))
        self.assertEqual(m.arguments(self.p),["run",m.REVERSAL,"100000","10","5","40","none","10"])

    def test_fundamental_identity_separate_and_density_rejected(self):
        p=dict(self.p,strategy_id="quality_momentum_v0",min_reversal_signals=None)
        self.assertEqual(m.engine_identity(p),(m.FUND_PROFILE,m.FUND_REVISION))
        self.assertEqual(m.expected_params(p)["strategy"],"QUALITY")
        self.assertNotEqual(m.job_id(p),self.id)
        self.assertEqual(m.validate(p),p)
        with self.assertRaises(ValueError):m.validate(dict(p,min_reversal_signals=10))

    def test_netnet_long_range_and_legacy_identity(self):
        p=dict(self.p,strategy_id="netnet_v1",min_reversal_signals=None)
        self.assertEqual(m.engine_identity(p),(m.FUND_PROFILE,m.FUND_REVISION))
        long=dict(p,holding_sessions=120,max_positions=15)
        self.assertEqual(m.validate(long),long)
        self.assertEqual(m.engine_identity(long),(m.NETNET_LONG_PROFILE,m.NETNET_LONG_REVISION))
        self.assertNotEqual(m.job_id(p),m.job_id(long))
        self.assertEqual(m.validate(dict(p,holding_sessions=250,max_positions=20))["holding_sessions"],250)
        for q in (dict(p,holding_sessions=251),dict(p,max_positions=21),dict(long,strategy_id="quality_momentum_v0"),dict(long,strategy_id=m.TREND)):
            with self.assertRaises(ValueError):m.validate(q)
