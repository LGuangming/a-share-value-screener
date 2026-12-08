"""Offline journal tests; no host I/O or Docker calls."""
import copy
import unittest
import deployment_history as h


def pair(n):
    revision = str(n)*40
    return {"revision": revision, "images": {
        role: {"ref": h.PREFIX+role+"@sha256:"+str(n)*63+suffix,
               "id": "sha256:"+str(n)*63+suffix, "revision": revision}
        for role, suffix in (("web", "a"), ("worker", "b"))}}


def event(a, b, seq):
    return {"outcome": "applied", "apply_success_verified": True,
            "health_verified": True, "receipt_verified": True,
            "before": pair(a), "expected": pair(b), "after": pair(b),
            "verified_unix": seq, "run_id": seq, "attempt": 1,
            "event_id": format(seq, "064x")}


class HistoryTests(unittest.TestCase):
    def test_success_and_replay(self):
        source = h.empty()
        e = event(1, 2, 1)
        doc, status = h.record_success(source, e)
        self.assertEqual(status, "registered")
        self.assertEqual(source, h.empty())
        self.assertEqual(h.record_success(doc, e), (doc, "duplicate"))

    def test_unsuccessful_outcomes_not_registered(self):
        for state in h.NO_CHANGE:
            self.assertEqual(h.record_success(h.empty(), {"outcome": state}),
                             (h.empty(), "not_registered"))
        self.assertEqual(h.record_success(h.empty(), event(1, 1, 1)),
                         (h.empty(), "unchanged"))

    def test_expected_actual_mismatch_blocks(self):
        e = event(1, 2, 1)
        e["after"] = pair(3)
        with self.assertRaises(ValueError):
            h.record_success(h.empty(), e)

    def test_evidence_required(self):
        for key in ("apply_success_verified", "receipt_verified", "health_verified"):
            e = event(1, 2, 1)
            e[key] = False
            with self.assertRaises(ValueError):
                h.record_success(h.empty(), e)

    def test_distinct_recent_pairs_plus_uncertified_seeds(self):
        doc = h.empty()
        for i, (a, b) in enumerate(((1, 2), (2, 3), (3, 4), (4, 2)), 1):
            doc, status = h.record_success(doc, event(a, b, i))
            self.assertEqual(status, "registered")
        p = h.protection(doc, [pair(1)])
        self.assertEqual([v["revision"] for v in p["certified_pairs"]],
                         [str(n)*40 for n in (2, 4, 3)])
        self.assertEqual(len(p["protected_image_ids"]), 8)
        self.assertFalse(p["apply_enabled"])

    def test_same_revision_different_digests_is_distinct(self):
        a, b = pair(1), copy.deepcopy(pair(1))
        b["images"]["worker"]["id"] = "sha256:"+"f"*64
        self.assertNotEqual(h.identity(a), h.identity(b))

    def test_conflicting_event_and_bad_journal_rejected(self):
        doc, _ = h.record_success(h.empty(), event(1, 2, 1))
        with self.assertRaises(ValueError):
            h.record_success(doc, event(2, 3, 1))
        broken = copy.deepcopy(doc)
        broken["records"].append(broken["records"][0])
        with self.assertRaises(ValueError):
            h.validate(broken)


if __name__ == "__main__":
    unittest.main()
