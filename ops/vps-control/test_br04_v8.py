"""Offline BR04 V8 tests: no network, paid services or actual VPS."""
import hashlib
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import bridge
import worker

class V8Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.root=self.base/"run";self.root.mkdir()
        self.cfg={"repository_id":42,"profiles":{},"operation_targets":{"run":{"root":str(self.root),"operations":sorted(bridge.OPERATION_NAMES),"commands":["test"]}}}
    def doc(self,op,**kw):
        return {"schema":bridge.SCHEMA,"task":"operate","target":"run","operation":op,**kw}
    def step(self,op,**kw):return {"operation":op,**kw}
    def request(self,doc):
        return {"schema":"ashare-local-job-v1","repository_id":42,"issue_id":9,"profile":"typed-operation","request_sha256":hashlib.sha256(bridge.dump(doc).encode()).hexdigest(),"lane":"operations","operation_request":doc}
    def test_ensure_directory_repair(self):
        p=self.root/"signals";p.mkdir();p.chmod(0o755)
        d=self.doc("ensure_directory",relative="signals",mode="0700")
        self.assertTrue(worker.execute_operation(d,self.cfg)["changed"])
        self.assertFalse(worker.execute_operation(d,self.cfg)["changed"])
        self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o700)
    def test_note_no_overwrite(self):
        d=self.doc("write_note",relative="progress.note.txt",text="ok")
        self.assertTrue(worker.execute_operation(d,self.cfg)["changed"])
        self.assertFalse(worker.execute_operation(d,self.cfg)["changed"])
        self.assertEqual(worker.execute_operation({**d,"text":"different"},self.cfg)["reason"],"content_mismatch")
        self.assertEqual((self.root/"progress.note.txt").read_text(),"ok")
        for name in ("script.py","../escape.note.txt"):
            with self.assertRaises(ValueError):bridge.validate_operation({**d,"relative":name})
    def test_hash_and_summary(self):
        p=self.root/"error.log";p.write_bytes(b"Permission denied\nsecret-token-value\nMemoryError\n")
        h=worker.execute_operation(self.doc("hash_file",relative="error.log"),self.cfg)
        self.assertEqual(h["sha256"],hashlib.sha256(p.read_bytes()).hexdigest())
        r=worker.execute_operation(self.doc("log_summary",relative="error.log"),self.cfg)
        self.assertEqual(r["signatures"],{"permission_denied":1,"out_of_memory":1})
        self.assertNotIn("secret-token-value",str(r))
    def test_command_alias_only(self):
        self.assertFalse(bridge.operation_allowed(self.doc("run_command",command="unknown"),self.cfg))
        for bad in ("bash -c","../../bin/bash"):
            with self.assertRaises(ValueError):bridge.validate_operation(self.doc("run_command",command=bad))
        with self.assertRaises(ValueError):bridge.validate_operation(self.doc("run_command",command="test",args=["--anything"]))
    def test_command_capture_and_timeout(self):
        script=self.base/"test";script.write_text("#!/bin/sh\nprintf 'Permission denied\\nsecret-value\\n'\nexit 7\n");script.chmod(0o700)
        with patch.object(bridge,"trusted_file",return_value=script):
            r=worker.command_once({"script":str(script),"timeout_seconds":3},self.root)
        self.assertEqual(r["exit_code"],7);self.assertEqual(r["signatures"],{"permission_denied":1})
        self.assertNotIn("secret-value",str(r))
        script.write_text("#!/bin/sh\nsleep 5\n")
        with patch.object(bridge,"trusted_file",return_value=script):
            r=worker.command_once({"script":str(script),"timeout_seconds":1},self.root)
        self.assertEqual(r["status"],"timeout")
    def test_retry_explicit_code(self):
        self.cfg["profiles"]["test"]={"script":"unused","timeout_seconds":1,"max_attempts":3,"retry_exit_codes":[7]}
        with patch.object(worker,"command_once",side_effect=[{"status":"failed","exit_code":7},{"status":"completed","exit_code":0}]) as call,patch.object(worker.time,"sleep"):
            r=worker.execute_operation(self.doc("run_command",command="test"),self.cfg)
            self.assertEqual(r["attempts"],2);self.assertEqual(call.call_count,2)
        with patch.object(worker,"command_once",return_value={"status":"timeout"}) as call:
            r=worker.execute_operation(self.doc("run_command",command="test"),self.cfg)
            self.assertEqual(r["attempts"],1);self.assertEqual(call.call_count,1)
    def test_workflow_checkpoint(self):
        d=self.doc("workflow",steps=[self.step("ensure_directory",relative="signals",mode="0700"),self.step("write_note",relative="signals/progress.note.txt",text="ok")])
        req=self.request(d);identity={**req,"schema":"ashare-local-result-v1"}
        dest=self.base/"result.json"
        # Simulate process loss after a filesystem side effect, before its receipt.
        (self.root/"signals").mkdir(mode=0o700)
        r=worker.workflow(req,self.cfg,dest,identity,{"steps_completed":0,"step_inflight":0})
        self.assertEqual(r["steps_completed"],2)
        self.assertEqual((self.root/"signals/progress.note.txt").read_text(),"ok")
    def test_interrupted_command_not_replayed(self):
        d=self.doc("workflow",steps=[self.step("run_command",command="test"),self.step("ensure_directory",relative="later",mode="0700")])
        req=self.request(d);identity={**req,"schema":"ashare-local-result-v1"}
        with patch.object(worker,"execute_operation") as execute:
            r=worker.workflow(req,self.cfg,self.base/"result.json",identity,{"steps_completed":0,"step_inflight":0})
        self.assertEqual(r["status"],"interrupted_unknown_do_not_retry");execute.assert_not_called()
        self.assertFalse((self.root/"later").exists())
    def test_workflow_authorization_and_failure(self):
        d=self.doc("workflow",steps=[self.step("run_command",command="unknown")])
        self.assertFalse(bridge.operation_allowed(d,self.cfg))
        d=self.doc("workflow",steps=[self.step("hash_file",relative="missing"),self.step("ensure_directory",relative="later",mode="0700")])
        req=self.request(d)
        r=worker.workflow(req,self.cfg,self.base/"result.json",{**req,"schema":"ashare-local-result-v1"})
        self.assertEqual(r["status"],"failed");self.assertEqual(r["steps_completed"],0)
        self.assertFalse((self.root/"later").exists())
    def test_nested_workflow_rejected(self):
        with self.assertRaises(ValueError):bridge.validate_operation(self.doc("workflow",steps=[self.step("workflow",steps=[])]))

if __name__=="__main__":unittest.main()
