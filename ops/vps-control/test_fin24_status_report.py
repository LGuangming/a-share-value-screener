import unittest
import bridge
import fin24_status_report as c
class Report(unittest.TestCase):
    def test_allowlist(self):
        d={"status":"LOCAL_FIN24_STATUS_V1","state":"observed","active_day":"2026-12-04","scan_day":"2026-12-04","active_asof":"2026-11-28","snapshot_id":"a"*64,"review_block":False,"last_status":"APPLIED","secret":"never","path":"/root/private"}
        out=bridge.clean_report("fin24_status",d)
        self.assertEqual(out["active_day"],d["active_day"])
        self.assertFalse(out["review_block"])
        self.assertNotIn("secret",out);self.assertNotIn("path",out)
        self.assertFalse(out["formal_backtest_ready"])
    def test_reject_unknown_status(self):
        with self.assertRaises(ValueError):bridge.clean_report("fin24_status",{"status":"bad","state":"observed"})
    def test_no_arbitrary_strings(self):
        d={"status":"LOCAL_FIN24_STATUS_V1","state":"observed","snapshot_id":"secret","last_status":"private"}
        out=bridge.clean_report("fin24_status",d)
        self.assertNotIn("snapshot_id",out);self.assertNotIn("last_status",out)
    def test_production_identity(self):
        d={"db":"ashare","user":"postgres","owner":"fin24_display_owner","lab":False,"pointer":"a"*64,"active_day":"2026-12-04","scan_day":"2026-12-04","active_asof":"2026-11-28"}
        self.assertEqual(c.validate_db(d)["snapshot_id"],"a"*64)
        with self.assertRaises(ValueError):c.validate_db({**d,"lab":True})
    def test_read_only(self):
        self.assertIn("READ ONLY",c.SQL)
        self.assertNotIn("UPDATE ",c.SQL)
if __name__=="__main__":unittest.main()
