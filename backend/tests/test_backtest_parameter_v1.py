import importlib.util
from pathlib import Path
import unittest

path=Path(__file__).resolve().parents[2]/"ops/research/run-backtest-parameter-v1.py"
spec=importlib.util.spec_from_file_location("parameter_worker",path)
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class ParameterContract(unittest.TestCase):
    def test_valid(self):
        p=mod.parse([mod.REVERSAL,"100000","10","5","40","none","10"])
        self.assertEqual(p["exposure_cap"],.4)
        self.assertEqual(p["min_reversal_signals"],10)
        self.assertIsNone(p["stop_loss_rate"])
        self.assertEqual(mod.parse([mod.TREND,"100000","20","1","100","5","none"])["stop_loss_rate"],.05)
    def test_reject(self):
        base=[mod.REVERSAL,"100000","10","5","40","none","10"]
        for index,value in [(0,"../../other"),(1,"nan"),(1,"99999999"),(2,"21"),(3,"0"),(4,"30"),(5,"0"),(6,"7"),(0,mod.TREND)]:
            args=base.copy();args[index]=value
            with self.subTest(index=index,value=value),self.assertRaises(ValueError):
                mod.parse(args)
        with self.assertRaises(ValueError):mod.parse(base+["extra"])
