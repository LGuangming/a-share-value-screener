import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from release_bundle import bundle

class TestBundle(unittest.TestCase):
    def test_git_objects(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def git(*args):
                return subprocess.check_output(["git","-C",tmp,*args])
            git("init","-q")
            git("config","user.name","Test")
            git("config","user.email","test@example.invalid")
            (root/"backend").mkdir()
            p=root/"backend"/"example.py"
            p.write_bytes(b"x=1\n")
            git("add",".")
            git("commit","-qm","fixture")
            rev=git("rev-parse","HEAD").decode().strip()
            p.write_bytes(b"x=2\n")
            files,manifest=bundle(root,rev)
            self.assertEqual(files,{"backend/example.py":b"x=1\n"})
            self.assertEqual(manifest["backend/example.py"],hashlib.sha256(b"x=1\n").hexdigest())
            p.unlink()
            p.symlink_to("/etc/passwd")
            git("add",".")
            git("commit","-qm","symlink")
            with self.assertRaises(ValueError):
                bundle(root,git("rev-parse","HEAD").decode().strip())
