"""BR04 V10 offline plan, scheduler and fail-closed regression."""
import hashlib
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import bridge
import worker

class V10Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.root=self.base/"run";self.root.mkdir()
        self.spool=self.base/"spool"
        for part in ("requests","results"):(self.spool/"operations"/part).mkdir(parents=True)
        self.cfg={"repository_id":42,"profiles":{},"operation_targets":{"run":{"root":str(self.root),"operations":["stat","list","log_summary","ensure_directory","verify_directory","repair_directories","run_plan","plan_status"],"plans":["health"]}},"plans":{"health":{"target":"run","interval_seconds":900,"steps":[{"operation":"ensure_directory","relative":"signals","mode":"0700"},{"operation":"verify_directory","relative":"signals","mode":"0700"}]}}}
    def doc(self,op="run_plan",**kw):
        return {"schema":bridge.SCHEMA,"task":"operate","target":"run","operation":op,"plan":"health",**kw}
    def identity(self):
        return {"schema":"ashare-periodic-plan-v1","plan":"health","target":"run"}
    def test_plan_validation(self):
        with patch.object(bridge,"OPERATION_ROOT",self.base):
            bridge.validate_operation_targets(self.cfg["operation_targets"])
        worker.validate_plans(self.cfg)
        for bad in ({"plan":"unknown"},{"plan":"../health"}):
            d={**self.doc(),**bad}
            if bad["plan"]=="unknown":self.assertFalse(bridge.operation_allowed(d,self.cfg))
            else:
                with self.assertRaises(ValueError):bridge.validate_operation(d)
        self.cfg["plans"]["health"]["interval_seconds"]=1
        with self.assertRaises(ValueError):worker.validate_plans(self.cfg)
    def test_periodic_self_repair_and_schedule(self):
        (self.root/"signals").mkdir();(self.root/"signals").chmod(0o755)
        with patch.object(bridge,"SPOOL",self.spool),patch.object(worker.time,"time",return_value=1000):
            self.assertTrue(worker.run_due_plan(self.cfg,1000))
            self.assertEqual(stat.S_IMODE((self.root/"signals").stat().st_mode),0o700)
            r=worker.execute_operation(self.doc("plan_status"),self.cfg)
            self.assertEqual(r["plan_state"],"completed")
            self.assertEqual(r["verified_steps"],1)
            self.assertEqual(r["next_due_unix"],1900)
            self.assertFalse(worker.run_due_plan(self.cfg,1899))
        (self.root/"signals").rmdir()
        with patch.object(bridge,"SPOOL",self.spool),patch.object(worker.time,"time",return_value=1900):
            self.assertTrue(worker.run_due_plan(self.cfg,1900))
        self.assertTrue((self.root/"signals").is_dir())
    def test_plan_receipt_roundtrip(self):
        d=self.doc()
        old={"lane":"operations","repository_id":42,"issue_id":9,"profile":"typed-operation","request_sha256":hashlib.sha256(bridge.dump(d).encode()).hexdigest(),"operation_request":d}
        with patch.object(bridge,"SPOOL",self.spool):
            bridge.publish_queue(old);worker.run("operations",self.cfg)
            r=bridge.queue_result(old)
        self.assertEqual(r["status"],"completed")
        self.assertEqual(r["steps_completed"],2)
        self.assertEqual(r["verified_steps"],1)
        self.assertEqual(r["plan"],"health")
    def test_resume_idempotent_inflight(self):
        p=self.cfg["plans"]["health"];dest=self.base/"receipt.json"
        (self.root/"signals").mkdir(mode=0o700)
        old={"plan_sha256":worker.plan_digest(p,self.cfg),"steps_completed":0,"step_inflight":0,"verified_steps":0,"repair_steps":0,"started_unix":100}
        r=worker.execute_plan(self.doc(),self.cfg,dest,self.identity(),old)
        self.assertEqual(r["steps_completed"],2)
    def test_command_interruption_is_not_replayed(self):
        p=self.cfg["plans"]["health"];del p["interval_seconds"]
        p["steps"]=[{"operation":"run_command","command":"safe"}]
        spec=self.cfg["operation_targets"]["run"];spec["operations"].append("run_command");spec["commands"]=["safe"]
        self.cfg["profiles"]["safe"]={"script":"/opt/ashare-control/profiles/safe","timeout_seconds":30}
        old={"plan_sha256":worker.plan_digest(p,self.cfg),"steps_completed":0,"step_inflight":0}
        with patch.object(worker,"execute_operation") as call:
            r=worker.execute_plan(self.doc(),self.cfg,self.base/"receipt.json",self.identity(),old)
        self.assertEqual(r["status"],"interrupted_unknown_do_not_retry");call.assert_not_called()
    def test_periodic_commands_forbidden(self):
        self.cfg["plans"]["health"]["steps"]=[{"operation":"run_command","command":"safe"}]
        with self.assertRaises(ValueError):worker.validate_plans(self.cfg)
    def test_target_drift_stops_replay(self):
        p=self.cfg["plans"]["health"]
        old={"plan_sha256":worker.plan_digest(p,self.cfg),"steps_completed":0,"step_inflight":0}
        self.cfg["operation_targets"]["run"]["root"]=str(self.base/"other")
        r=worker.execute_plan(self.doc(),self.cfg,self.base/"receipt.json",self.identity(),old)
        self.assertEqual(r["reason"],"plan_changed")
    def test_verify_never_changes_directory(self):
        p=self.root/"signals";p.mkdir();p.chmod(0o755)
        d={"schema":bridge.SCHEMA,"task":"operate","target":"run","operation":"verify_directory","relative":"signals","mode":"0700"}
        r=worker.execute_operation(d,self.cfg)
        self.assertEqual(r["reason"],"mode_mismatch")
        self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o755)
    def test_periodic_plan_failure_stops(self):
        p=self.root/"signals";p.write_text("keep")
        with patch.object(bridge,"SPOOL",self.spool),patch.object(worker.time,"time",return_value=1000):
            self.assertTrue(worker.run_due_plan(self.cfg,1000))
            r=worker.execute_operation(self.doc("plan_status"),self.cfg)
        self.assertEqual(r["plan_state"],"failed")
        self.assertEqual(r["steps_completed"],0)
        self.assertEqual(p.read_text(),"keep")
    def test_remote_cannot_add_plan_steps(self):
        with self.assertRaises(ValueError):bridge.validate_operation({**self.doc(),"steps":[{"operation":"run_command","command":"safe"}]})

if __name__=="__main__":unittest.main()
