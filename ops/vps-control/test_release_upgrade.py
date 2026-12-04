import unittest
from unittest.mock import patch, Mock
from contextlib import ExitStack
from pathlib import Path
import release_upgrade as u

class TestUpgrade(unittest.TestCase):
    def test_activation_paths(self):
        for health in ([True,True],[False],[True,False]):
            with self.subTest(health=health), ExitStack() as stack:
                mocks={}
                a,b="a"*40,"b"*40
                for name,value in dict(trusted_dir=Path("/release"),current=a,
                    fetch_verified_run=(b,"success"),admit=b,bundle=({},{"x":"hash"}),
                    stage=Path("/release/versions")/b,switch=a,rollback=b).items():
                    mocks[name]=stack.enter_context(patch.object(u,name,return_value=value))
                args=dict(root="/release",repo="/repo",base=a,revision=b,run_id=1,
                    workflow_id=2,branch="research",token="fixture",
                    verify_workflow=Mock(return_value=True),health_check=Mock(side_effect=health))
                if health==[True,True]:
                    self.assertEqual(u.upgrade(**args)["status"],"activated")
                    mocks["rollback"].assert_not_called()
                else:
                    with self.assertRaises(ValueError):
                        u.upgrade(**args)
                    if health==[False]:
                        mocks["switch"].assert_not_called()
                    else:
                        mocks["rollback"].assert_called_once_with(Path("/release"),b,a)
