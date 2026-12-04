import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from value_screener.bt05_actions import Actions, provider_document, PROVIDER_STATUS
from value_screener.bt05_dividend_capture import identity
from value_screener.technical_research import sha256


class ProviderActionsTests(unittest.TestCase):
    def fixture(self):
        row={"code":"601686.SH","kind":"cash_only","record":"2025-01-22",
             "ex":"2025-01-23","pay":"2025-01-23","share_multiplier":1.,
             "cash_per_old_share_gross":.15,"cash_per_old_share_net":.12,
             "factor_before":1.,"factor_after":1.03,"factor_ratio_expected":1.03,
             "factor_ratio_observed":1.03,"source_ref":"fixture only"}
        row["id"]=identity(row)
        block={"code":"003035.SZ","kind":"blocked","ex":"2025-01-23","source_ref":"fixture"}
        block["id"]=identity(block)
        return {"status":PROVIDER_STATUS,"formal_backtest_ready":False,
                "from":"2025-01-23","through":"2025-01-24",
                "withholding_assumption":.2,"events":[row,block],
                "counts":{"candidate":1,"blocked":1}}

    def test_explicit_hash_only_and_block_preserved(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"candidate.json"
            p.write_text(json.dumps(self.fixture()))
            sessions=[date(2025,1,i) for i in (22,23,24)]
            with self.assertRaises(ValueError):
                Actions.load(p,sessions,sessions[1],sessions[2])
            with self.assertRaises(ValueError):
                Actions.load(p,sessions,sessions[1],sessions[2],"0"*64)
            a,h=Actions.load(p,sessions,sessions[1],sessions[2],sha256(p))
            self.assertEqual(h,sha256(p))
            self.assertEqual(a.by_ex[sessions[1]]["601686.SH"].cash_per_old_share_net,.12)
            self.assertIn("003035.SZ",a.blocked[sessions[1]])

    def test_same_day_bonus_only_when_reconciled(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"candidate.json"
            doc=self.fixture()
            row=doc["events"][0]
            row.update(kind="cash_bonus_same_day",share_multiplier=1.2,
                       shares_tradable_on=row["ex"],factor_after=1.23,
                       factor_ratio_expected=1.23,factor_ratio_observed=1.23)
            def save():
                row["id"]=identity({k:v for k,v in row.items() if k!="id"})
                p.write_text(json.dumps(doc))
            save()
            sessions=[date(2025,1,i) for i in (22,23,24)]
            a,_=Actions.load(p,sessions,sessions[1],sessions[2],sha256(p))
            self.assertEqual(a.by_ex[sessions[1]]["601686.SH"].share_multiplier,1.2)
            self.assertIn("003035.SZ",a.blocked[sessions[1]])
            for field,value in (("shares_tradable_on","2025-01-24"),
                                ("share_multiplier",1.),("share_multiplier",2.),
                                ("record","2025-01-23"),("pay","2025-01-22"),
                                ("cash_per_old_share_net",.15),("kind","rights")):
                old=row[field]
                row[field]=value;save()
                with self.assertRaises(ValueError):
                    provider_document(p,sha256(p))
                row[field]=old

    def test_delayed_bonus_requires_known_session(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"candidate.json"
            doc=self.fixture()
            row=doc["events"][0]
            row.update(kind="cash_bonus_delayed",share_multiplier=1.2,
                       shares_tradable_on="2025-01-24",factor_after=1.23,
                       factor_ratio_expected=1.23,factor_ratio_observed=1.23)
            row["id"]=identity({k:v for k,v in row.items() if k!="id"})
            p.write_text(json.dumps(doc))
            sessions=[date(2025,1,i) for i in (22,23,24)]
            a,_=Actions.load(p,sessions,sessions[1],sessions[2],sha256(p))
            self.assertEqual(a.by_ex[sessions[1]]["601686.SH"].shares_tradable_on,sessions[2])
            with self.assertRaises(ValueError):
                Actions.load(p,sessions[:2],sessions[1],sessions[1],sha256(p))

    def test_pure_bonus_float_roundoff_does_not_relax_factor_gate(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"candidate.json"
            doc=self.fixture()
            row=doc["events"][0]
            row.update(kind="cash_bonus_delayed",share_multiplier=1.4,
                       shares_tradable_on="2025-01-24",cash_per_old_share_gross=0.,
                       cash_per_old_share_net=0.,factor_before=1.4838,factor_after=2.0776,
                       factor_ratio_expected=1.3999999999999997,
                       factor_ratio_observed=2.0776/1.4838)
            def save():
                row["id"]=identity({k:v for k,v in row.items() if k!="id"})
                p.write_text(json.dumps(doc))
            save()
            sessions=[date(2025,1,i) for i in (22,23,24)]
            a,_=Actions.load(p,sessions,sessions[1],sessions[2],sha256(p))
            self.assertEqual(a.by_ex[sessions[1]]["601686.SH"].share_multiplier,1.4)
            row["factor_ratio_expected"]=1.399
            save()
            with self.assertRaisesRegex(ValueError,"Invalid provider share availability or multiplier"):
                provider_document(p,sha256(p))
            row["factor_ratio_expected"]=1.4
            row["factor_after"]=2.2
            row["factor_ratio_observed"]=2.2/1.4838
            save()
            with self.assertRaisesRegex(ValueError,"Invalid provider cash/share candidate"):
                provider_document(p,sha256(p))

    def test_invalid_event_and_unsupported_kind_rejected(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"candidate.json"
            for field,value in (("cash_per_old_share_net",.15),("factor_ratio_observed",1.2),
                                ("kind","cash_bonus_same_day"),("share_multiplier",2.)):
                doc=self.fixture()
                row=doc["events"][0]
                row[field]=value
                row["id"]=identity({k:v for k,v in row.items() if k!="id"})
                p.write_text(json.dumps(doc))
                with self.assertRaises(ValueError):
                    provider_document(p,sha256(p))

if __name__=="__main__":
    unittest.main()
