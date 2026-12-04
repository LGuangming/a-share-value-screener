import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from value_screener import bt05_dividend_review as rev


class ReviewWorksheetTests(unittest.TestCase):
    def fixture(self):
        return rev.rows({"candidate_sha256":"a"*64,"rows":[
            {"candidate":{"id":"1","code":"601686.SH","kind":"cash_only","ex":"2025-01-23",
                          "cash_per_old_share_gross":.15},
             "provider_evidence":{"diagnostic":"one_distinct_implementation","raw_rows":[{"sha256":"c"*64}]}},
            {"candidate":{"id":"2","code":"003035.SZ","kind":"blocked","ex":"2025-01-24"},
             "provider_evidence":{"diagnostic":"no_provider_row","raw_rows":[]}}
        ]},"b"*64)

    def test_no_default_approvals_and_explicit_review(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"review.csv"
            expected=self.fixture()
            rev.export(p,expected)
            self.assertEqual(rev.import_review(p,expected,"operator")["accepted_ids"],[])
            edited=[dict(r) for r in expected]
            edited[0].update(decision="accept",issuer_evidence_url="https://example.org/notice",
                             review_note="Fixture assertion; not actual evidence")
            q=Path(d)/"edited.csv"
            rev.export(q,edited)
            result=rev.import_review(q,expected,"operator")
            self.assertEqual(result["accepted_ids"],["1"])
            self.assertEqual(result["worklist_sha256"],"b"*64)
            self.assertEqual(result["decisions"][1]["decision"],"block")

    def test_reject_changed_fields_missing_duplicate_and_unsubstantiated_approval(self):
        with TemporaryDirectory() as d:
            expected=self.fixture()
            scenarios=[
                [dict(expected[0],cash_per_old_share_gross="0.2"),expected[1]],
                [expected[0]],expected+[expected[0]],
                [dict(expected[0],decision="accept"),expected[1]],
                [expected[0],dict(expected[1],decision="accept",
                 issuer_evidence_url="https://example.org/notice",review_note="fixture")],
                [dict(expected[0],decision="accept",issuer_evidence_url="file:///tmp/a",
                      review_note="fixture"),expected[1]],
                [dict(expected[0],decision=""),expected[1]],
            ]
            for i,scenario in enumerate(scenarios):
                p=Path(d)/f"invalid-{i}.csv"
                rev.export(p,scenario)
                with self.subTest(i=i),self.assertRaises(ValueError):
                    rev.import_review(p,expected,"operator")

if __name__=="__main__":
    unittest.main()
