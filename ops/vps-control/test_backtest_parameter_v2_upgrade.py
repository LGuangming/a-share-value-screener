import importlib.util
from pathlib import Path
import unittest
path=Path(__file__).with_name("upgrade-backtest-parameter-v2.py")
spec=importlib.util.spec_from_file_location("p2",path)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class UpgradeTests(unittest.TestCase):
    def test_only_flag_added(self):
        old=m.p1.transform(m.p1.BASE)
        new=m.transform(old)
        self.assertEqual(new.replace('      BACKTEST_FUNDAMENTAL_QUEUE_ENABLED: "1"\n',''),old)
        with self.assertRaises(ValueError):m.transform(new)
        with self.assertRaises(ValueError):m.transform(m.p1.BASE)
    def test_delta(self):
        base={"services":{"web":{"environment":{"BACKTEST_PARAMETER_QUEUE_ENABLED":"1"},"image":"pinned"}}}
        import copy
        after=copy.deepcopy(base);after["services"]["web"]["environment"][m.SETTING]="1"
        m.delta(base,after)
        after["services"]["web"]["image"]="wrong"
        with self.assertRaises(ValueError):m.delta(base,after)
    def test_worker_preserves_p1_paths(self):
        self.assertIn(str(m.p1.STAGE/"engine"),m.UNIT)
        self.assertIn(str(m.QUEUE),m.UNIT)
        self.assertIn("--fundamental-engine",m.UNIT)
        self.assertNotIn("ReadWritePaths",m.UNIT)
if __name__=="__main__":unittest.main()
