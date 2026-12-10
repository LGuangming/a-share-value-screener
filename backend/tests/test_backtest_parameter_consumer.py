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

    def test_historical_date_job_identity_and_validation(self):
        p=dict(self.p,strategy_id="netnet_v1",holding_sessions=120,max_positions=15,min_reversal_signals=None)
        dated=dict(p,start_date="2024-01-01",end_date="2024-12-31")
        self.assertEqual(m.validate(dated),dated)
        self.assertEqual(m.engine_identity(dated),(m.NETNET_DATE_PROFILE,m.NETNET_DATE_REVISION))
        self.assertNotEqual(m.job_id(dated),m.job_id(p))
        self.assertEqual(m.arguments(dated)[-2:],["2024-01-01","2024-12-31"])
        for bad in (dict(p,start_date="2024-01-01"),dict(dated,start_date="2024-02-30"),dict(dated,start_date="2025-01-01"),dict(dated,end_date="2026-01-01"),dict(dated,strategy_id="quality_momentum_v0")):
            with self.assertRaises(ValueError):m.validate(bad)
    def test_date_report_rejects_wrong_scope(self):
        import hashlib
        p=dict(self.p,strategy_id="netnet_v1",holding_sessions=120,max_positions=15,min_reversal_signals=None,start_date="2024-01-01",end_date="2024-12-31")
        out=self.root/"work";r=out/"netnet_v1";r.mkdir()
        for name in ("projection.json","summary.json"):(r/name).write_text("{}")
        h=hashlib.sha256(b"{}").hexdigest()
        expected=m.expected_params(p);expected.pop("strategy");expected.pop("min_reversal_signals")
        doc=dict(status="NETNET_CUSTOM_DATE_RANGE_RESEARCH",formal_backtest_ready=False,requested_start=20240101,requested_end=20241231,actual_start=20240102,actual_end=20241231,parameters=expected,results={"netnet_v1":dict(status="COMPLETED_NOT_CERTIFIED",formal_backtest_ready=False,run_id="a"*64,sessions=242,metrics={"total_return":.3},projection_sha256=h,summary_sha256=h)})
        f=out/"report.json";f.write_text(json.dumps(doc))
        self.assertEqual(m.verify_report(out,p),"a"*64)
        doc["actual_start"]=20231231;f.write_text(json.dumps(doc))
        with self.assertRaises(ValueError):m.verify_report(out,p)

    def test_v4_installer_import_and_unit(self):
        import subprocess,sys
        base=path.parent
        for name in ("upgrade-backtest-netnet-date-v4.py","upgrade-backtest-netnet-long-v3.py","upgrade-backtest-parameter-v2.py","activate-backtest-parameter-v1.py"):
            compile((base/name).read_text(),name,"exec")
        # Help imports the actual installer and its dependencies without administrative actions.
        subprocess.run([sys.executable,"-I","-B",str(base/"upgrade-backtest-netnet-date-v4.py"),"--help"],check=True,capture_output=True)
        spec=importlib.util.spec_from_file_location("date_installer",base/"upgrade-backtest-netnet-date-v4.py")
        installer=importlib.util.module_from_spec(spec)
        old=sys.dont_write_bytecode
        try:
            sys.dont_write_bytecode=True
            spec.loader.exec_module(installer)
        finally:sys.dont_write_bytecode=old
        unit=installer.UNIT
        lines=[x for x in unit.splitlines() if x.startswith("ExecStart=") and x!="ExecStart="]
        self.assertEqual(len(lines),1)
        cmd=lines[0]
        for name in ("--engine","--fundamental-engine","--netnet-long-engine","--netnet-date-engine"):
            self.assertEqual(cmd.split().count(name),1)
        self.assertIn(str(installer.DEST/"consumer/backtest-parameter-consumer.py"),cmd)
        self.assertIn("--netnet-date-engine "+str(installer.DEST/"engine"),cmd)
        self.assertIn("ReadOnlyPaths="+str(installer.DEST),unit.splitlines())
        self.assertEqual(installer.REV,m.NETNET_DATE_REVISION)

    def test_v5_oos_frozen_contract_and_legacy(self):
        p=dict(self.p,strategy_id="netnet_v1",holding_sessions=120,max_positions=15,exposure_cap_percent=100,min_reversal_signals=None,start_date="2026-04-01",end_date="2026-09-30")
        self.assertEqual(m.validate(p),p)
        self.assertEqual(m.engine_identity(p),(m.NETNET_OOS_PROFILE,m.NETNET_OOS_REVISION))
        self.assertEqual(m.arguments(p),["run","2026-04-01","2026-09-30"])
        self.assertEqual(m.job_id(p),"9a8a421d27effe4f9f72b06e1d892defabcc904bb3af08204ea601cd04149408")
        h=dict(p,start_date="2024-01-01",end_date="2024-12-31")
        self.assertEqual(m.job_id(h),"4743ca562c189be4a9f174c48fa303a6c5846ce960a8df0b52134d3a03a54c7c")
        for change in (dict(initial_cash=200000),dict(holding_sessions=119),dict(max_positions=14),dict(stop_loss_percent=5),dict(exposure_cap_percent=80),dict(start_date="2025-12-01"),dict(end_date="2026-11-30"),dict(start_date="2026-02-30"),dict(strategy_id="quality_momentum_v0")):
            with self.assertRaises(ValueError):m.validate(dict(p,**change))

    def test_v5_installer_unit(self):
        import subprocess,sys
        file=path.parent/"upgrade-backtest-netnet-oos-v5.py"
        compile(file.read_text(),file.name,"exec")
        subprocess.run([sys.executable,"-I","-B",str(file),"--help"],check=True,capture_output=True)
        spec=importlib.util.spec_from_file_location("oos_installer",file)
        i=importlib.util.module_from_spec(spec)
        old=sys.dont_write_bytecode
        try:
            sys.dont_write_bytecode=True
            spec.loader.exec_module(i)
        finally:sys.dont_write_bytecode=old
        cmds=[x for x in i.UNIT.splitlines() if x.startswith("ExecStart=") and x!="ExecStart="]
        self.assertEqual(len(cmds),1)
        for arg in ("--engine","--fundamental-engine","--netnet-long-engine","--netnet-date-engine","--netnet-oos-engine"):
            self.assertEqual(cmds[0].split().count(arg),1)
        self.assertIn(str(i.DEST/"consumer/backtest-parameter-consumer.py"),cmds[0])
        self.assertEqual(i.REV,m.NETNET_OOS_REVISION)
        self.assertIn("ReadOnlyPaths="+str(i.DEST),i.UNIT.splitlines())
