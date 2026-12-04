"""BR04 V11 cross-lane sequencing and crash/replay tests."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime,timezone
import bridge
import worker

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.spool=self.base/"spool"
        for lane in bridge.LANES:
            for part in ("requests","results"):(self.spool/lane/part).mkdir(parents=True)
        self.cfg={"repository_id":42,"profiles":{},"async_profiles":{"capture":"collection","research":"research"},"pipelines":{"test":["capture","research"]}}
        self.path=self.base/"issue-9.json"
        self.spec=bridge.pipeline_spec(self.cfg,"test")
        self.old={"repository_id":42,"issue_id":9,"issue_number":1,"request_sha256":"a"*64,"delivery":"pipeline","pipeline":"test","pipeline_steps":self.spec,"pipeline_sha256":bridge.pipeline_digest(self.spec),"pipeline_index":0,"pipeline_history":[],"pipeline_child":None}
        self.patch=patch.object(bridge,"SPOOL",self.spool);self.patch.start();self.addCleanup(self.patch.stop)
    def advance(self):return bridge.advance_pipeline(self.path,self.old,self.cfg)
    def finish_child(self,code=0):
        child=self.old["pipeline_child"]
        request=bridge.bounded_json(bridge.spool_path(child["lane"],"requests",child["issue_id"]))
        worker.store(bridge.spool_path(child["lane"],"results",child["issue_id"]),{**request,"schema":"ashare-local-result-v1","status":"completed" if code==0 else "failed","exit_code":code})
    def test_cross_lane_sequence(self):
        self.assertTrue(self.advance())
        first=self.old["pipeline_child"]
        self.assertEqual(first["lane"],"collection")
        self.assertFalse(self.advance())
        self.assertEqual(list((self.spool/"research"/"requests").glob("issue-*.json")),[])
        self.finish_child();self.assertTrue(self.advance())
        self.assertTrue(self.advance());second=self.old["pipeline_child"]
        self.assertEqual(second["lane"],"research")
        self.assertNotEqual(first["issue_id"],second["issue_id"])
        self.finish_child();self.assertTrue(self.advance())
        self.assertEqual(self.old["result"]["status"],"completed")
        self.assertEqual(self.old["result"]["steps_completed"],2)
    def test_publish_recovery_identity(self):
        with patch.object(bridge,"publish_queue",side_effect=OSError("simulated crash")):
            with self.assertRaises(OSError):self.advance()
        self.old=bridge.bounded_json(self.path)
        child=self.old["pipeline_child"]
        self.assertFalse(self.advance())
        self.assertEqual(self.old["pipeline_child"],child)
        self.assertEqual(len(list((self.spool/"collection"/"requests").glob("issue-*.json"))),1)
    def test_failed_child_stops_pipeline(self):
        self.advance();self.finish_child(7);self.advance()
        self.assertEqual(self.old["result"]["status"],"failed")
        self.assertEqual(self.old["result"]["steps_completed"],0)
        self.assertEqual(self.old["result"]["stages"][0]["exit_code"],7)
        self.assertEqual(list((self.spool/"research"/"requests").glob("issue-*.json")),[])
    def test_drift_waits_for_published_child(self):
        self.advance();self.cfg["pipelines"]["test"]=["research"]
        self.assertFalse(self.advance())
        self.finish_child();self.advance()
        self.assertEqual(self.old["result"]["reason"],"pipeline_changed")
        self.assertEqual(list((self.spool/"research"/"requests").glob("issue-*.json")),[])
    def test_config_rejects_unapproved_and_duplicate_profiles(self):
        for steps in (["arbitrary"],["capture","capture"],[]):
            self.cfg["pipelines"]["test"]=steps
            with self.assertRaises(ValueError):bridge.validate_pipelines(self.cfg)
    def test_reserved_namespace(self):
        import json
        now=datetime.now(timezone.utc)
        issue={"title":bridge.TITLE,"state":"open","user":{"id":1,"type":"User"},"number":1,"id":9,"created_at":now.isoformat(),"body":json.dumps({"schema":bridge.SCHEMA,"task":"run_pipeline","pipeline":"test"})}
        self.assertIsNotNone(bridge.parse_request(issue,{1},now))
        issue["id"]=bridge.PIPELINE_CHILD_BASE
        self.assertIsNone(bridge.parse_request(issue,{1},now))
    def test_parent_checkpoint_tamper(self):
        self.old["pipeline_steps"][0]["profile"]="other"
        with self.assertRaises(ValueError):self.advance()
    def test_worker_accepts_child_and_no_repeat(self):
        self.advance();child=self.old["pipeline_child"]
        calls=[]
        def executor(profile,spec,lane,credential):
            calls.append(profile);return {"status":"completed","exit_code":0}
        worker.run("collection",{"repository_id":42,"profiles":{"capture":{}}},executor=executor)
        worker.run("collection",{"repository_id":42,"profiles":{"capture":{}}},executor=executor)
        self.assertEqual(calls,["capture"])
        self.assertTrue(self.advance())
        self.assertEqual(self.old["pipeline_index"],1)

if __name__=="__main__":unittest.main()
