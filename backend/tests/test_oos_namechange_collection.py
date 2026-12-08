"""Offline fixtures for the narrow namechange collector. No network or credentials."""
import contextlib, importlib.util, io, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location("collector",ROOT/"ops/vps-control/collect-oos-2026-namechange.py")
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
class Client:
    def __init__(self,rows):self.rows=rows;self.calls=[]
    def query(self,api,params,fields,retries):
        self.calls.append((api,params,fields,retries))
        return self.rows
def row(code="600182.SH",ann="20261110"):
    return dict(ts_code=code,name="测试",start_date="20261111",end_date=None,ann_date=ann,change_reason="测试")
def req(code):
    return {"id":code,"params":{"ts_code":code},"purpose":"TARGET_HISTORY"}
def window():
    return {"id":"ann-202611","params":{"start_date":"20261101","end_date":"20261130"},"purpose":"OVERLAP_PREFLIGHT"}
class Tests(unittest.TestCase):
    def test_schema_and_dates(self):
        c.validate_rows([row()],req("600182.SH"))
        for rows,request in [([row("600183.SH")],req("600182.SH")),([row(ann="20261201")],window()),([row()]*1000,window()),([{"ts_code":"600182.SH"}],window())]:
            with self.assertRaises(ValueError):c.validate_rows(rows,request)
    def test_plan(self):
        codes=sorted([f"600{i:03d}.SH" for i in range(39)]+["600182.SH"])
        p={"schema":"oos-namechange-bounded-requests-v1","fields":c.FIELDS,
           "source_plan_sha256":"dd1aa011cc0c22e79b6669bc437ff1510bb451f00f43239e9693439afb8ff63d",
           "source_snapshot_sha256":"45e5166003991ee5e134297430b9a1d248154c28f1f7f56af55a5c657a5fd52d",
           "provider_complete":False,"formal_backtest_ready":False,"request_count":42,
           "requests":[window(),{"id":"ann-202612","params":{"start_date":"20261201","end_date":"20261204"},"purpose":"RECENT_ANNOUNCEMENTS"}]+[req(x) for x in codes],
           "overlap_anchor_sha256s":[c.identity(i) for i in range(12)],"overlap_anchor_rows":12}
        self.assertEqual(len(c.validate_plan(p)[0]),42)
        p["requests"][-1]=req("600182.SH")
        # The last code is already 600182.SH; change to duplicate the first.
        p["requests"][-1]=p["requests"][2]
        with self.assertRaises(ValueError):c.validate_plan(p)
    def test_overlap_block_and_reuse(self):
        with tempfile.TemporaryDirectory() as t:
            base=Path(t);root=base/"capture";client=Client([row()])
            calls=[]
            def reserve(*args):calls.append(args)
            with patch.multiple(c,BASE=base,ROOT=root),contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(c.collect({"daily_budget":100},[window()],{c.identity(row()),"a"*64},client,reserve),3)
                self.assertEqual(c.collect({"daily_budget":100},[window()],{c.identity(row()),"a"*64},client,reserve),3)
                self.assertEqual(len(client.calls),1)
                self.assertEqual(len(calls),1)
                self.assertEqual(client.calls[0][-1],1)
                self.assertEqual(c.read_receipt(root,window())[0]["rows"],1)
    def test_exhaustion_and_interrupted(self):
        with tempfile.TemporaryDirectory() as t:
            base=Path(t);root=base/"capture";client=Client([])
            (base/"budget.json").write_text(json.dumps({"day":c.datetime.now(c.CN).date().isoformat(),"reserved":100}))
            with patch.multiple(c,BASE=base,ROOT=root),contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(c.collect({"daily_budget":100},[window()],set(),client,lambda *args:self.fail("unexpected reserve")),0)
                self.assertEqual(len(client.calls),0)
                (root/window()["id"]).mkdir()
                with self.assertRaises(ValueError):c.read_receipt(root,window())
if __name__=="__main__":unittest.main()
