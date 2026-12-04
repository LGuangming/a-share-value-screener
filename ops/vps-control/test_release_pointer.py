import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import release_pointer as p

class TestPointer(unittest.TestCase):
    def test_transitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            a,b="a"*40,"b"*40
            for rev in (a,b):
                (root/"versions"/rev).mkdir(parents=True)
            # Exercise pointer logic separately from privileged ownership checks.
            with patch.object(p,"trusted_dir",side_effect=lambda x: Path(x)):
                self.assertIsNone(p.current(root))
                self.assertIsNone(p.switch(root,a,expected=None))
                self.assertEqual(p.switch(root,b,expected=a),a)
                with self.assertRaises(ValueError):
                    p.switch(root,a,expected=a)
                p.rollback(root,b,a)
                self.assertEqual(p.current(root),a)
                with self.assertRaises(ValueError):
                    p.rollback(root,a,None)
                with self.assertRaises(ValueError):
                    p.switch(root,"../bad",expected=a)

if __name__=="__main__":
    unittest.main()
