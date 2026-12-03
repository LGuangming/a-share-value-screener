import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import release_health as h

class TestHealth(unittest.TestCase):
    def test_command(self):
        with patch.object(h,"trusted_dir",side_effect=Path), patch.object(h.pwd,"getpwnam",return_value=Mock(pw_uid=1001,pw_gid=1001)), patch.object(h.subprocess,"run") as run:
            run.return_value.returncode=0
            self.assertTrue(h.health_check(Path("/release")))
            cmd=run.call_args.args[0]
            for arg in ("--property=User=ashare-research","--property=NoNewPrivileges=yes","--property=PrivateNetwork=yes","--property=ProtectSystem=strict","--property=RuntimeMaxSec=60"):
                self.assertIn(arg,cmd)
            self.assertEqual(run.call_args.kwargs["timeout"],90)
            run.return_value.returncode=1
            self.assertFalse(h.health_check(Path("/release")))
        with patch.object(h,"trusted_dir",side_effect=Path), patch.object(h.pwd,"getpwnam",return_value=Mock(pw_uid=0,pw_gid=0)):
            with self.assertRaises(ValueError):
                h.health_check(Path("/release"))
