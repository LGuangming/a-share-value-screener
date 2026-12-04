import unittest
from release_policy import validate_release

class ReleasePolicyTest(unittest.TestCase):
    def test_admission(self):
        sha = "a"*40
        good = [("backend/value_screener/bt05_actions.py","100644","M")]
        self.assertEqual(validate_release(sha,sha,"success",good),sha)
        for revision, ci, status, changes in [
            ("main",sha,"success",good),
            (sha,"b"*40,"success",good),
            (sha,sha,"failure",good),
            (sha,sha,"success",[]),
            (sha,sha,"success",[("ops/vps-control/bridge.py","100644","M")]),
            (sha,sha,"success",[("backend/value_screener/bt05_actions.py","120000","M")]),
            (sha,sha,"success",[("backend/value_screener/bt05_actions.py","100644","D")]),
            (sha,sha,"success",good+good),
        ]:
            with self.subTest(changes=changes,status=status):
                with self.assertRaises(ValueError):
                    validate_release(revision,ci,status,changes)

if __name__ == "__main__":
    unittest.main()
