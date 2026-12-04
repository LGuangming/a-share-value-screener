"""Offline V9 owner-side inspection, evidence and repair regression."""
import hashlib
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import bridge
import worker

class V9Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.root=self.base/"run";self.root.mkdir()
        self.cfg={"repository_id":42,"profiles":{},"operation_targets":{"run":{"root":str(self.root),"operations":["stat","list","log_summary","ensure_directory","repair_directories","workflow"]}},"inspect_targets":{"run":{"root":str(self.root),"operations":["stat","list","log_summary"]}}}
    def doc(self,op,task="operate",**kw):
        return {"schema":bridge.SCHEMA,"task":task,"target":"run","operation":op,**kw}
    def test_owner_inspect_roundtrip(self):
        d=self.doc("list",task="inspect",relative="")
        (self.root/"signals").mkdir(mode=0o700)
        (self.root/"alias").symlink_to(self.base)
        self.assertTrue(bridge.owner_inspection(d,self.cfg))
        spool=self.base/"spool"
        for part in ("requests","results"):(spool/"operations"/part).mkdir(parents=True)
        old={"lane":"operations","repository_id":42,"issue_id":9,"profile":"typed-operation","request_sha256":hashlib.sha256(bridge.dump(d).encode()).hexdigest(),"operation_request":d}
        with patch.object(bridge,"SPOOL",spool):
            bridge.publish_queue(old)
            worker.run("operations",self.cfg)
            r=bridge.queue_result(old)
        self.assertEqual(r["status"],"completed")
        self.assertEqual(r["inspection"]["entries"],[{"name":"signals","type":"directory"}])
    def test_both_allowlists_and_roots(self):
        d=self.doc("list",task="inspect",relative="")
        self.cfg["inspect_targets"]["run"]["root"]=str(self.base)
        self.assertFalse(bridge.owner_inspection(d,self.cfg))
        self.cfg["inspect_targets"]["run"]["root"]=str(self.root)
        self.cfg["operation_targets"]["run"]["operations"].remove("list")
        self.assertFalse(bridge.owner_inspection(d,self.cfg))
        self.assertEqual(worker.execute_operation(d,self.cfg)["status"],"rejected")
    def test_stat_root_and_log_redaction(self):
        r=worker.execute_operation(self.doc("stat",relative=""),self.cfg)
        self.assertEqual(r["inspection"]["type"],"directory")
        (self.root/"error.log").write_text("Permission denied\nsecret-value\n")
        r=worker.execute_operation(self.doc("log_summary",task="inspect",relative="error.log"),self.cfg)
        self.assertEqual(r["inspection"]["signatures"],{"permission_denied":1})
        self.assertNotIn("secret-value",str(r))
    def test_repair_batch_idempotent(self):
        p=self.root/"signals";p.mkdir();p.chmod(0o755)
        d=self.doc("repair_directories",directories=[{"relative":"signals","mode":"0700"},{"relative":"signals/checkpoints","mode":"0750"}])
        r=worker.execute_operation(d,self.cfg)
        self.assertEqual(r["directories_changed"],2)
        self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o700)
        self.assertEqual(worker.execute_operation(d,self.cfg)["directories_changed"],0)
    def test_repair_fail_closed(self):
        outside=self.base/"outside";outside.mkdir()
        (self.root/"alias").symlink_to(outside)
        d=self.doc("repair_directories",directories=[{"relative":"alias","mode":"0700"},{"relative":"later","mode":"0700"}])
        self.assertEqual(worker.execute_operation(d,self.cfg)["status"],"failed")
        self.assertFalse((self.root/"later").exists())
        for relative in ("","../outside","/etc"):
            with self.assertRaises(ValueError):
                bridge.validate_operation(self.doc("repair_directories",directories=[{"relative":relative,"mode":"0700"}]))
    def test_repair_requires_ensure_directory_permission(self):
        self.cfg["operation_targets"]["run"]["operations"].remove("ensure_directory")
        d=self.doc("repair_directories",directories=[{"relative":"signals","mode":"0700"}])
        self.assertEqual(worker.execute_operation(d,self.cfg)["status"],"rejected")
    def test_receipt_evidence_rejects_escape(self):
        with self.assertRaises(ValueError):
            bridge.clean_inspection("list",{"entries":[{"name":"../secret","type":"file"}]})
        self.assertEqual(bridge.clean_inspection("list",{"entries":[{"name":"ok","type":"file","raw":"secret"}]}),{"entries":[{"name":"ok","type":"file"}],"truncated":False})
    def test_inspect_cannot_mutate(self):
        with self.assertRaises(ValueError):
            bridge.validate_operation(self.doc("repair_directories",task="inspect",directories=[{"relative":"signals","mode":"0700"}]))

if __name__=="__main__":unittest.main()
