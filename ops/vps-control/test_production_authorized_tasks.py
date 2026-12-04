#!/usr/bin/python3
"""Offline receipt contract tests. No Docker, filesystem writes or network."""
import copy
import json
from pathlib import Path
import runpy
import unittest

parse=runpy.run_path(str(Path(__file__).with_name("production_authorized_tasks.py")))["parse_screen"]
def fixture():
    return {"status":"dry_run","trade_date":"2026-12-04",
        "candidate_counts":{"ma_trend_research_v0":5,"oversold_reversion_v0":0},
        "coverage":{"eligible":10,"observed_today":9,
                    "ready":{"ma_trend_research_v0":8,"oversold_reversion_v0":9}}}
class ReceiptTests(unittest.TestCase):
    def test_valid_zero_candidates(self):
        d=fixture()
        self.assertEqual(parse("diagnostic\n"+json.dumps(d),"dry_run")["trade_date"],d["trade_date"])
    def test_reject_invalid(self):
        for key,value in (("status","published"),("trade_date","2026-13-04"),("candidate_counts",{})):
            d=fixture();d[key]=value
            with self.assertRaises((ValueError,KeyError)):parse(json.dumps(d),"dry_run")
        d=fixture();d["coverage"]["ready"]["ma_trend_research_v0"]=0
        with self.assertRaises(ValueError):parse(json.dumps(d),"dry_run")
        d=fixture();d["candidate_counts"]["ma_trend_research_v0"]=100
        with self.assertRaises(ValueError):parse(json.dumps(d),"dry_run")
if __name__=="__main__":unittest.main()
