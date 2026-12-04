import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import worker

class V5WorkerPolicy(unittest.TestCase):
    def check(self,name,lane,timeout,script=None):
        with TemporaryDirectory() as d:
            p=Path(d)/"worker.json"
            p.write_text(json.dumps({"repository_id":1,"profiles":{
                name:{"script":script or "/opt/ashare-control/profiles/"+name,
                      "timeout_seconds":timeout}}}))
            with patch.object(worker.bridge,"trusted_file",side_effect=lambda p,*a:Path(p)):
                return worker.config(p,lane)
    def test_v5(self):
        self.check("bt05-h1-v5-baseline","research",43200)
    def test_other_timeout(self):
        with self.assertRaises(ValueError):
            self.check("other","research",43200)
    def test_wrong_lane(self):
        with self.assertRaises(ValueError):
            self.check("bt05-h1-v5-baseline","collection",7200)
    def test_wrong_wrapper(self):
        with self.assertRaises(ValueError):
            self.check("bt05-h1-v5-baseline","research",43200,"/opt/ashare-control/profiles/other")
    def test_limit(self):
        with self.assertRaises(ValueError):
            self.check("bt05-h1-v5-baseline","research",43201)
if __name__=="__main__":
    unittest.main()
