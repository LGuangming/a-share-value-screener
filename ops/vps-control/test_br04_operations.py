"""BR04-A2 offline worker, authorization, replay and path tests."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime,timezone
import bridge
import worker

class OperationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.root=self.base/"run"
        self.root.mkdir()
        self.cfg={"repository_id":42,"profiles":{},"operation_targets":{"run":{"root":str(self.root),"operations":["mkdir","ensure_directory_mode"]}}}
    def doc(self,operation="mkdir",relative="signals",mode="0700",target="run"):
        return {"schema":bridge.SCHEMA,"task":"operate","target":target,"operation":operation,"relative":relative,"mode":mode}
    def test_root_scope(self):
        with patch.object(bridge,"OPERATION_ROOT",self.base):
            bridge.validate_operation_targets(self.cfg["operation_targets"])
            for path in (self.base,Path("/etc"),self.base/"../escape"):
                with self.assertRaises(ValueError):
                    bridge.validate_operation_targets({"bad":{"root":str(path),"operations":["mkdir"]}})
    def test_invalid_requests(self):
        for kwargs in ({"relative":""},{"relative":"../escape"},{"relative":"/etc"},{"mode":"0777"},{"operation":"shell"}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                bridge.validate_operation(self.doc(**kwargs))
    def test_create_and_repeat(self):
        d=self.doc()
        self.assertTrue(worker.execute_operation(d,self.cfg)["changed"])
        self.assertFalse(worker.execute_operation(d,self.cfg)["changed"])
        self.assertEqual(stat.S_IMODE((self.root/"signals").stat().st_mode),0o700)
    def test_repair_explicit_only(self):
        p=self.root/"signals";p.mkdir();p.chmod(0o755)
        self.assertEqual(worker.execute_operation(self.doc(),self.cfg)["reason"],"mode_mismatch")
        self.assertTrue(worker.execute_operation(self.doc("ensure_directory_mode"),self.cfg)["changed"])
        self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o700)
    def test_disabled_target(self):
        self.assertEqual(worker.execute_operation(self.doc(target="disabled"),self.cfg)["reason"],"not_enabled")
        self.assertFalse((self.root/"signals").exists())
    def test_reject_symlink(self):
        outside=self.base/"outside";outside.mkdir();outside.chmod(0o755)
        (self.root/"alias").symlink_to(outside)
        for doc in (self.doc(relative="alias/sub"),self.doc("ensure_directory_mode","alias")):
            self.assertEqual(worker.execute_operation(doc,self.cfg)["status"],"failed")
        self.assertFalse((outside/"sub").exists())
        self.assertEqual(stat.S_IMODE(outside.stat().st_mode),0o755)
    def test_not_file_mutation(self):
        p=self.root/"file";p.write_text("keep");p.chmod(0o644)
        self.assertEqual(worker.execute_operation(self.doc("ensure_directory_mode","file"),self.cfg)["status"],"failed")
        self.assertEqual(p.read_text(),"keep")
        self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o644)
    def test_nested_parent_must_exist(self):
        self.assertEqual(worker.execute_operation(self.doc(relative="absent/sub"),self.cfg)["reason"],"not_found")
    def test_wire_identity(self):
        now=datetime.now(timezone.utc);doc=self.doc()
        issue={"title":bridge.TITLE,"state":"open","user":{"id":1,"type":"User"},"number":1,"id":9,"created_at":now.isoformat(),"body":json.dumps(doc)}
        req=bridge.parse_request(issue,{1},now)
        self.assertIsNotNone(req)
        self.assertIsNone(bridge.parse_request(issue,{2},now))
        self.assertEqual(req[3],hashlib.sha256(bridge.dump(doc).encode()).hexdigest())
    def test_queue_and_replay(self):
        spool=self.base/"spool"
        for part in ("requests","results"):(spool/"operations"/part).mkdir(parents=True)
        doc=self.doc()
        old={"lane":"operations","repository_id":42,"issue_id":9,"profile":"typed-operation","request_sha256":hashlib.sha256(bridge.dump(doc).encode()).hexdigest(),"operation_request":doc}
        with patch.object(bridge,"SPOOL",spool):
            bridge.publish_queue(old)
            bridge.publish_queue(old)
            worker.run("operations",self.cfg)
            result=bridge.queue_result(old)
            self.assertEqual(result["status"],"completed")
            self.assertTrue(result["changed"])
            (self.root/"signals").rmdir()
            worker.run("operations",self.cfg)
            self.assertFalse((self.root/"signals").exists())
            receipt=spool/"operations"/"results"/"issue-9.json"
            tampered=bridge.bounded_json(receipt)
            tampered["operation_request"]["mode"]="0750"
            receipt.write_text(bridge.dump(tampered))
            with self.assertRaises(ValueError):bridge.queue_result(old)
    def test_request_hash_mismatch(self):
        p=self.base/"issue-9.json"
        d={"schema":"ashare-local-job-v1","repository_id":42,"issue_id":9,"profile":"typed-operation","request_sha256":"0"*64,"lane":"operations","operation_request":self.doc()}
        p.write_text(bridge.dump(d))
        with self.assertRaises(ValueError):worker.read_request(p,"operations",42)

if __name__=="__main__":unittest.main()
