import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import release_stage as s

class TestStage(unittest.TestCase):
    def test_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"versions").mkdir()
            name="backend/value_screener/bt05_example.py"
            data=b"x=1\n"
            digest=hashlib.sha256(data).hexdigest()
            with patch.object(s,"trusted_dir",side_effect=lambda x:Path(x)):
                for files,manifest in [({name:data},{name:"bad"}),({"../bad.py":data},{"../bad.py":digest}),({name:data},{})]:
                    with self.assertRaises(ValueError):
                        s.stage(root,"a"*40,files,manifest)
                self.assertEqual(list((root/"versions").iterdir()),[])
                dest=s.stage(root,"a"*40,{name:data},{name:digest})
                try:
                    self.assertEqual((dest/name).read_bytes(),data)
                    self.assertEqual((dest/name).stat().st_mode & 0o777,0o444)
                    self.assertFalse((root/"current").exists())
                    with self.assertRaises(ValueError):
                        s.stage(root,"a"*40,{name:data},{name:digest})
                finally:
                    for p in [dest,dest/"backend",dest/"backend/value_screener"]:
                        p.chmod(0o700)
