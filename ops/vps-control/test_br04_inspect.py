"""BR04-A1 unit tests; no network, VPS, token or third-party dependencies."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
import json

spec=importlib.util.spec_from_file_location("bridge",Path(__file__).with_name("bridge.py"))
b=importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

class InspectTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.cfg={"inspect_targets":{"research":{"root":str(self.root),"operations":["stat","list","log_summary"]}}}
    def request(self,operation,relative="",target="research"):
        return b.inspect_request({"operation":operation,"relative":relative,"target":target},self.cfg)
    def test_relative_rejects_escape(self):
        for value in ("../x","/etc/passwd","a/../../b","a//b",".hidden","a/./b",None,"a\\b"):
            with self.subTest(value=value),self.assertRaises(ValueError):b.inspect_relative(value)
    def test_config_rejects_system_root(self):
        with self.assertRaises(ValueError):
            b.validate_inspect_targets(self.cfg["inspect_targets"])
        with patch.object(b,"INSPECT_ROOTS",(self.root,)):
            b.validate_inspect_targets(self.cfg["inspect_targets"])
            self.cfg["inspect_targets"]["research"]["operations"].append("shell")
            with self.assertRaises(ValueError):b.validate_inspect_targets(self.cfg["inspect_targets"])
    def test_stat(self):
        (self.root/"x.txt").write_text("abc")
        self.assertEqual(self.request("stat","x.txt")["inspection"]["size_bytes"],3)
        self.assertEqual(self.request("stat")["inspection"]["type"],"directory")
    def test_missing_and_disabled(self):
        self.assertEqual(self.request("stat","missing")["reason"],"not_found")
        self.assertEqual(self.request("stat",target="disabled")["status"],"rejected")
    def test_no_symlink_or_fifo(self):
        (self.root/"escape.log").symlink_to("/etc/passwd")
        os.mkfifo(self.root/"pipe.log")
        for name in ("escape.log","pipe.log"):
            self.assertEqual(self.request("log_summary",name)["status"],"unavailable")
    def test_log_summary_does_not_return_raw_text(self):
        (self.root/"error.log").write_text("token=secret-test-string\nPermission denied: private path\nMemoryError\n")
        result=self.request("log_summary","error.log")
        self.assertEqual(result["inspection"]["signatures"],{"permission_denied":1,"out_of_memory":1})
        self.assertNotIn("secret-test-string",str(result))
        self.assertNotIn("private path",str(result))
    def test_log_tail_bound(self):
        (self.root/"long.log").write_bytes(b"Permission denied\n"+b"x"*70000+b"\nMemoryError\n")
        info=self.request("log_summary","long.log")["inspection"]
        self.assertEqual(info["bytes_examined"],65536)
        self.assertTrue(info["tail_only"])
        self.assertEqual(info["signatures"],{"out_of_memory":1})
    def test_list_cap_and_excludes_symlinks(self):
        (self.root/"z").symlink_to("/etc")
        (self.root/"a").mkdir()
        self.assertEqual(self.request("list")["inspection"]["entries"],[{"name":"a","type":"directory"}])
        for n in range(110):(self.root/f"f{n}").touch()
        info=self.request("list")["inspection"]
        self.assertTrue(info["truncated"])
        self.assertLessEqual(len(info["entries"]),100)
    def test_wire_schema(self):
        now=datetime.now(timezone.utc)
        body={"schema":b.SCHEMA,"task":"inspect","target":"research","operation":"stat","relative":""}
        issue={"title":b.TITLE,"state":"open","user":{"id":1,"type":"User"},"number":1,"id":1,"created_at":now.isoformat(),"body":json.dumps(body)}
        self.assertIsNotNone(b.parse_request(issue,{1},now))
        self.assertIsNone(b.parse_request(issue,{2},now))
        for changes in ({"relative":"../x"},{"operation":"shell"},{"extra":"x"}):
            issue["body"]=json.dumps({**body,**changes})
            self.assertIsNone(b.parse_request(issue,{1},now))

if __name__=="__main__":unittest.main()
