from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest,json
import bridge,worker,h1_runner
from test_bridge import Fake,request,NOW

class V3Tests(unittest.TestCase):
    def test_parallel_independent_lanes_same_lane_blocked(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);state=root/"state";state.mkdir();spool=root/"spool"
            for lane in ("research","collection"):
                for k in ("requests","results"):(spool/lane/k).mkdir(parents=True)
            cfg={"repository_id":8,"actor_ids":[123],"profiles":{},
                 "async_profiles":{"collect-dividend-full":"collection","bt04-signals-full":"research","bt05-backtest-full":"research"}}
            gh=Fake(request("run_profile",profile="collect-dividend-full"))
            with patch.object(bridge,"SPOOL",spool):
                bridge.run(cfg,gh,state,NOW)
                gh.issue={**request("run_profile",profile="bt04-signals-full"),"id":78,"number":8}
                bridge.run(cfg,gh,state,NOW)
                self.assertTrue((spool/"collection/requests/issue-77.json").exists())
                self.assertTrue((spool/"research/requests/issue-78.json").exists())
                gh.issue={**request("run_profile",profile="bt05-backtest-full"),"id":79,"number":9}
                bridge.run(cfg,gh,state,NOW)
                self.assertFalse((spool/"research/requests/issue-79.json").exists())
                gh.issue={**request("task_status"),"id":80,"number":10}
                bridge.run(cfg,gh,state,NOW)
                self.assertEqual(len(gh.reports[-1][1]["recent_tasks"]),2)

    def test_reports_allowlist_and_scope(self):
        doc={"status":"BT05_H1_RECONCILE_V1","candidate":100,"blocked":3,"cash_bonus_same_day":4,
             "raw":"secret","path":"/root/token","formal_backtest_ready":True}
        safe=bridge.clean_report("h1_reconcile",doc)
        self.assertEqual(safe["blocked"],3)
        self.assertFalse(safe["formal_backtest_ready"])
        self.assertNotIn("secret",json.dumps(safe))
        self.assertNotIn("path",safe)
        self.assertEqual(h1_runner.DAILY,1600)
        self.assertEqual(h1_runner.START.isoformat(),"2020-07-01")
        self.assertEqual(h1_runner.EXECUTION["stop_loss_rate"],.05)
        self.assertEqual(list(h1_runner.batches(list(range(201)))),[list(range(100)),list(range(100,200)),[200]])

    def test_collection_profile_allowlist(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"config.json"
            def write(name):
                path.write_text(json.dumps({"repository_id":8,"profiles":{
                    name:{"script":"/opt/ashare-control/profiles/"+name,"timeout_seconds":7200}}}))
            def trusted(p,*a):return Path(p)
            with patch.object(bridge,"trusted_file",side_effect=trusted):
                write("collect-dividend-full")
                self.assertIn("collect-dividend-full",worker.config(path,"collection")["profiles"])
                write("bt04-signals-full")
                with self.assertRaises(ValueError):worker.config(path,"collection")

if __name__=="__main__":unittest.main()
