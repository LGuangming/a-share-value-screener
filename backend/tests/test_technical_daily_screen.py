import unittest
from datetime import date,timedelta
from value_screener.technical_daily_screen import scan_rows, WINDOW
from value_screener.technical_strategies import TREND,REVERSAL

class TechnicalDailyTests(unittest.TestCase):
    def test_current_session_and_scale_invariance(self):
        dates=[date(2026,1,1)+timedelta(days=i) for i in range(WINDOW)]
        metadata={c:{"name":c,"industry":None} for c in ("000001.SZ","600001.SH")}
        rows=[]
        for code in sorted(metadata):
            for i,d in enumerate(dates):
                c=(100+i*.2+(1.2 if i in (59,80,119) else 0)) if code=="000001.SZ" else (100-i*.65 if i<119 else 29.)
                v=2000. if code=="600001.SH" and i==119 else 1000.
                rows.append((code,d,c,c*1.005,c*.995,c,v,60000.,1.))
        groups,coverage=scan_rows(iter(rows),metadata,dates)
        self.assertEqual([x["ts_code"] for x in groups[TREND]],["000001.SZ"])
        self.assertEqual([x["ts_code"] for x in groups[REVERSAL]],["600001.SH"])
        self.assertEqual(coverage["eligible"],2)
        self.assertEqual(coverage["ready"][TREND],2)
        self.assertAlmostEqual(groups[TREND][0]["price"],125.)
        split=[(*r[:2],*(x/2 for x in r[2:6]),*r[6:8],2.) if r[1]>=dates[70] else r for r in rows]
        scaled,_=scan_rows(iter(split),metadata,dates)
        self.assertEqual([x["ts_code"] for x in scaled[TREND]],["000001.SZ"])
        self.assertEqual([x["ts_code"] for x in scaled[REVERSAL]],["600001.SH"])
        self.assertAlmostEqual(groups[TREND][0]["score"],scaled[TREND][0]["score"])
        broken=[(*r[:-1],None) if r[0]=="000001.SZ" and r[1]==dates[-2] else r for r in rows]
        groups,_=scan_rows(iter(broken),metadata,dates)
        self.assertEqual(groups[TREND],[])
        self.assertEqual(len(groups[REVERSAL]),1)

    def test_no_history_not_a_successful_empty_scan(self):
        with self.assertRaises(RuntimeError):
            scan_rows(iter([]),{},[date(2026,1,1)+timedelta(days=i) for i in range(WINDOW)])
