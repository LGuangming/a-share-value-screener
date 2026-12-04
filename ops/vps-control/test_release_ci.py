import unittest
from release_ci import verify_run

class TestCI(unittest.TestCase):
    def test_evidence(self):
        sha="a"*40
        repo="LGuangming/a-share-value-screener"
        run=dict(id=1,head_sha=sha,head_branch="research",event="push",
                 workflow_id=42,status="completed",conclusion="success",
                 repository={"full_name":repo},head_repository={"full_name":repo})
        def check(r):
            return verify_run(r,sha,repository=repo,workflow_id=42,branch="research")
        self.assertEqual(check(run),(sha,"success"))
        for key,value in dict(id=0,head_sha="b"*40,head_branch="other",
                              event="pull_request",workflow_id=43,status="queued",
                              conclusion="failure",head_repository={"full_name":"fork/repo"},
                              repository={}).items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(dict(run,**{key:value}))

if __name__ == "__main__":
    unittest.main()
