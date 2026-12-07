import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

script = Path(__file__).resolve().parents[2] / "ops/vps-control/export-backtest-research.py"
spec = importlib.util.spec_from_file_location("export_research", script)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class TestResearchPublication(unittest.TestCase):
    def test_actual_negative_result_and_tampered_checkpoint(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ids = sorted(mod.STRATEGIES)
            run = {"start":"2025-01-02","end":"2025-01-03","strategies":ids,
                   "config":{"initial_cash":100}, "fee_periods":[],
                   "code_sha256":{"test.py":"a"*64}, "limitations":["test_only"]}
            rid = mod.identity(run)
            run["run_id"] = rid
            dates = ["2025-01-02","2025-01-03"]
            def record(day, value):
                return {"equity":{"day":day,"equity":value,"cash":value,"positions":0},"trades":[]}
            body = {"run_id":rid,"month":"2025-01","previous_hash":None,"sessions":dates,
                    "records":{k:[record(dates[0],100),record(dates[1],90 if i==0 else 110)]
                               for i,k in enumerate(ids)}}
            h = mod.identity(body)
            metrics = lambda end: {"completed_sessions":2,"closed_trades":0,"open_positions":0,
                "total_return":end/100-1,"max_drawdown":min(0,end/100-1),
                "annualized_return":(end/100)**126-1}
            summary = {"run_id":rid,"status":mod.STATUS,"formal_backtest_ready":False,"sessions":2,
                       "checkpoints":[{"file":"month-2025-01.json","sha256":h}],
                       "results":{k:{"metrics":metrics(90 if i==0 else 110),"final_positions":{}}
                                  for i,k in enumerate(ids)}}
            def save(name,obj):
                (root/name).write_text(json.dumps(obj),encoding="utf8")
            save("run.json",run);save("summary.json",summary)
            save("month-2025-01.json",{"body":body,"sha256":h})
            result = mod.export_run(root)
            self.assertLess(result[ids[0]]["metrics"]["total_return"],0)
            self.assertGreater(result[ids[1]]["metrics"]["total_return"],0)
            selections = [f"{k}={rid}={root}" for k in ids]
            self.assertEqual(mod.select_runs(selections), result)
            with self.assertRaisesRegex(ValueError,"Selected run identity mismatch"):
                mod.select_runs([f"{ids[0]}={'f'*64}={root}",selections[1]])
            self.assertAlmostEqual(result[ids[0]]["monthly"][0]["return"],-.1)
            body["records"][ids[0]][0]["equity"]["equity"]=99
            save("month-2025-01.json",{"body":body,"sha256":h})
            with self.assertRaisesRegex(ValueError,"chain mismatch"):
                mod.export_run(root)
            summary["formal_backtest_ready"]=True
            save("summary.json",summary)
            with self.assertRaisesRegex(ValueError,"Unsupported"):
                mod.export_run(root)

if __name__ == "__main__":
    unittest.main()
