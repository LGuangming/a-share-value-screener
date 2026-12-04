import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import worker
import bridge

class ResearchTimeout(unittest.TestCase):
    def check(self,name,timeout,lane="research",script=None):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"config.json"
            p.write_text(json.dumps({"repository_id":42,"profiles":{name:{
                "script":script or "/opt/ashare-control/profiles/"+name,
                "timeout_seconds":timeout}}}))
            with patch.object(bridge,"trusted_file",side_effect=lambda path,*args:Path(path)):
                return worker.config(p,lane)
    def test_approved_v5(self):
        self.check("bt05-h1-v5-baseline",43200)
    def test_v5_upper_bound(self):
        with self.assertRaises(ValueError):
            self.check("bt05-h1-v5-baseline",43201)
    def test_no_other_profile_expansion(self):
        self.check("research-probe",7200)
        with self.assertRaises(ValueError):
            self.check("research-probe",7201)
    def test_v5_script_identity(self):
        with self.assertRaises(ValueError):
            self.check("bt05-h1-v5-baseline",43200,script="/opt/ashare-control/profiles/other")
    def test_collection_bound(self):
        with self.assertRaises(ValueError):
            self.check("collect-reference",7201,"collection")
if __name__=="__main__":unittest.main()
