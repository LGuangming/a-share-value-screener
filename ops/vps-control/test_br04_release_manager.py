"""Release gate unit tests; no root, systemd or live VPS mutations."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import release_manager as r

class ReleaseManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.d={"phase":"approved","revision":"a"*40,"version":11,"previous_version":10,"previous_bridge_sha256":"b"*64}
    def test_pin_and_next_version(self):
        r.validate_revision("a"*40,11,10)
        for rev,v in (("main",11),("a"*39,11),("a"*40,12),("a"*40,10)):
            with self.assertRaises(ValueError):r.validate_revision(rev,v,10)
    def test_state_atomic_roundtrip(self):
        with patch.object(r,"ROOT",self.base),patch.object(r,"trusted",side_effect=lambda p:p):
            r.save(self.d);self.assertEqual(r.state(),self.d)
            self.assertFalse((self.base/"state.tmp").exists())
    def test_defer_busy_without_installer(self):
        with patch.object(r,"state",return_value=self.d),patch.object(r,"validate_candidate",return_value=(self.base,self.base/"installer")),patch.object(r,"trusted",side_effect=lambda p:p),patch.object(r,"read_version",return_value=10),patch.object(r,"sha256",return_value="b"*64),patch.object(r,"idle",return_value=(False,"worker_active")),patch.object(r,"save") as save,patch.object(r,"execute") as run:
            r.apply()
        self.assertEqual(save.call_args.args[0]["phase"],"deferred")
        run.assert_not_called()
    def test_interrupted_never_replayed(self):
        with patch.object(r,"state",return_value={**self.d,"phase":"applying"}),patch.object(r,"save") as save,patch.object(r,"execute") as run:
            r.apply()
        self.assertEqual(save.call_args.args[0]["phase"],"interrupted")
        run.assert_not_called()
    def test_changed_baseline_rejected(self):
        with patch.object(r,"state",return_value=self.d),patch.object(r,"validate_candidate",return_value=(self.base,self.base/"installer")),patch.object(r,"trusted",side_effect=lambda p:p),patch.object(r,"read_version",return_value=11),patch.object(r,"save") as save,patch.object(r,"execute") as run:
            with self.assertRaises(ValueError):r.apply()
        self.assertEqual(save.call_args.args[0]["phase"],"failed")
        run.assert_not_called()
    def test_failed_release_not_retried(self):
        with patch.object(r,"state",return_value={**self.d,"phase":"failed"}),patch.object(r,"execute") as run:
            r.apply()
        run.assert_not_called()

if __name__=="__main__":unittest.main()
