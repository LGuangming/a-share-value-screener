"""DC10-C offline plan tests."""
import copy
import unittest

import deployment_history as history
import docker_image_gc_plan as gc
from test_deployment_history import pair

NOW = 1800000000


def fixture():
    pairs = [pair(n) for n in range(1, 5)]
    journal = history.empty()
    for i, p in enumerate(pairs, 1):
        journal["records"].append({"pair": p, "verified_unix": NOW-500000+i,
                                  "run_id": i, "attempt": 1,
                                  "event_id": format(i, "064x")})
    rows = []
    for p in pairs:
        for role, image in p["images"].items():
            rows.append({**image, "refs": [image["ref"]], "kind": role,
                         "created": "2020-01-01T00:00:00Z",
                         "reason": "container_or_current_compose"
                         if p == pairs[-1] else "unverified"})
    preview = {"current": {**pairs[-1], "release_receipt_matches": True},
               "protected_image_ids": [r["id"] for r in rows]}
    return {"images": rows}, preview, journal, pairs


class PlanTests(unittest.TestCase):
    def test_empty_journal_retains_everything(self):
        inventory, preview, _, _ = fixture()
        report = gc.plan(inventory, preview, history.empty(), history, NOW)
        self.assertEqual(report["review_only_count"], 0)
        self.assertTrue(all(r["decision"] == "retain" for r in report["images"]))

    def test_only_old_complete_pair_for_review(self):
        inventory, preview, journal, pairs = fixture()
        report = gc.plan(inventory, preview, journal, history, NOW)
        review = {r["id"] for r in report["images"] if r["decision"] == "review_only"}
        self.assertEqual(review, {r["id"] for r in pairs[0]["images"].values()})
        self.assertTrue(all(r["rollback_config_reference"] for r in report["images"]
                            if r["decision"] == "review_only"))
        self.assertFalse(report["apply_enabled"])
        self.assertEqual(report["deletable_count"], 0)
        self.assertTrue(all(not r["deletion_permitted"] for r in report["images"]))

    def test_current_mismatch_blocks_review(self):
        inventory, preview, journal, _ = fixture()
        journal["records"].pop()
        self.assertEqual(gc.plan(inventory, preview, journal, history, NOW)["review_only_count"], 0)

    def test_receipt_mismatch_blocks_review(self):
        inventory, preview, journal, _ = fixture()
        preview["current"]["release_receipt_matches"] = False
        self.assertEqual(gc.plan(inventory, preview, journal, history, NOW)["review_only_count"], 0)

    def test_alias_age_container_and_revision_block_both_legs(self):
        inventory, preview, journal, _ = fixture()
        for updates in ({"created": "bad date"}, {"created": "2099-01-01T00:00:00Z"},
                        {"reason": "container_or_current_compose"}, {"revision": None},
                        {"refs": [inventory["images"][0]["ref"], "unmanaged:tag"]}):
            candidate = copy.deepcopy(inventory)
            candidate["images"][0].update(updates)
            self.assertEqual(gc.plan(candidate, preview, journal, history, NOW)["review_only_count"], 0)

    def test_recent_successful_use_protects_old_image(self):
        inventory, preview, journal, _ = fixture()
        for rec in journal["records"]:
            rec["verified_unix"] = NOW-100
        self.assertEqual(gc.plan(inventory, preview, journal, history, NOW)["review_only_count"], 0)

    def test_missing_pair_leg_blocks_review(self):
        inventory, preview, journal, _ = fixture()
        removed = inventory["images"].pop(0)
        preview["protected_image_ids"].remove(removed["id"])
        self.assertEqual(gc.plan(inventory, preview, journal, history, NOW)["review_only_count"], 0)

    def test_missing_retained_pair_blocks_old_pair_review(self):
        inventory, preview, journal, pairs = fixture()
        missing = pairs[1]["images"]["worker"]["id"]
        inventory["images"] = [r for r in inventory["images"] if r["id"] != missing]
        preview["protected_image_ids"].remove(missing)
        report = gc.plan(inventory, preview, journal, history, NOW)
        self.assertFalse(report["gates"]["three_distinct_certified_pairs_local"])
        self.assertEqual(report["review_only_count"], 0)

    def test_unknown_and_test_images_always_retained(self):
        inventory, preview, journal, _ = fixture()
        for i, kind in enumerate((None, "test-worker"), 5):
            inventory["images"].append({"id": "sha256:"+str(i)*64,
                "kind": kind, "revision": None, "refs": [], "created": None,
                "reason": "unmanaged"})
        report = gc.plan(inventory, preview, journal, history, NOW)
        self.assertTrue(all(r["decision"] == "retain" for r in report["images"][-2:]))


if __name__ == "__main__":
    unittest.main()
