import importlib.util
from pathlib import Path
import copy
import unittest

p=Path(__file__).with_name("activate-backtest-parameter-v1.py")
spec=importlib.util.spec_from_file_location("p1_activation",p)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class ActivationTests(unittest.TestCase):
    def test_exact_transform(self):
        s=m.transform(m.BASE)
        self.assertIn("BACKTEST_PARAMETER_QUEUE_ENABLED",s)
        self.assertEqual(s.count("services:"),1)
        self.assertEqual(s.count("  web:"),1)
        with self.assertRaises(ValueError):m.transform(m.BASE+"\n")
        with self.assertRaises(ValueError):m.transform(s)
    def test_delta(self):
        old={"services":{"web":{"environment":{"DATABASE_DRIVER":"postgres"},"volumes":[{"source":"/data/archive","target":"/data/archive"}]},"worker":{"image":"fixed"}}}
        new=copy.deepcopy(old)
        new["services"]["web"]["environment"].update(m.SETTINGS)
        new["services"]["web"]["volumes"] += [{"type":"bind","source":s,"target":t,"read_only":ro,"bind":{"create_host_path":False}} for s,(t,ro) in m.MOUNTS.items()]
        m.check_delta(old,new)
        bad=copy.deepcopy(new);bad["services"]["worker"]["image"]="other"
        with self.assertRaises(ValueError):m.check_delta(old,bad)
        bad=copy.deepcopy(new);bad["services"]["web"]["volumes"][-1]["read_only"]=False
        with self.assertRaises(ValueError):m.check_delta(old,bad)
        bad=copy.deepcopy(new);bad["services"]["web"]["environment"]["DATABASE_DRIVER"]="other"
        with self.assertRaises(ValueError):m.check_delta(old,bad)

if __name__=="__main__":unittest.main()
