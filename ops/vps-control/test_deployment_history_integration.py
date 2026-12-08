"""Offline apply-evidence tests; no host or Docker calls."""
import copy
import unittest

import deployment_history_integration as integration
from test_deployment_history import pair


def fixture():
    before, after = pair(1), pair(2)
    old, new = [{k: v["images"][k]["ref"] for k in integration.ROLES}
                for v in (before, after)]
    revision = after["revision"]
    stdout = "\n".join([
        "VERIFIED: successful production run 123, revision " + revision,
        "Revision: " + revision,
        "Web: " + old["web"] + " -> " + new["web"],
        "Worker: " + old["worker"] + " -> " + new["worker"],
        integration.READY, integration.READY,
        "PASS: pair installed; rollback config /opt/ashare/config/.env.rollback-Ab123456",
        integration.SUCCESS,
    ])
    receipt = {"complete": True, "deployment_authorized": False,
               "run_id": "123", "attempt": "1", "revision": revision,
               **{k+"_image": ref for k, ref in new.items()}}
    images = [{"id": v["id"], "revision": v["revision"], "refs": [v["ref"]]}
              for p in (before, after) for v in p["images"].values()]
    inventory = {"images": images, "configured": after["images"]}
    backup = "\n".join(k.upper()+"_IMAGE="+ref for k, ref in old.items())
    return stdout, receipt, inventory, backup


class IntegrationTests(unittest.TestCase):
    def test_real_contract_and_string_publication_ids(self):
        stdout, receipt, inventory, backup = fixture()
        evidence = integration.parse_apply(stdout, 0)
        event = integration.build_event(evidence, receipt, inventory, backup, 100)
        self.assertEqual(event["before"], pair(1))
        self.assertEqual(event["after"], pair(2))
        self.assertEqual(event["run_id"], 123)
        self.assertEqual(event["attempt"], 1)
        self.assertEqual(event["event_id"], integration.build_event(
            evidence, receipt, inventory, backup, 101)["event_id"])

    def test_no_update_or_failure(self):
        stdout, _, _, _ = fixture()
        self.assertIsNone(integration.parse_apply(integration.UNCHANGED, 0))
        self.assertIsNone(integration.parse_apply(stdout, 1))
        with self.assertRaises(ValueError):
            integration.parse_apply(stdout+"\n"+integration.ROLLBACK, 0)
        with self.assertRaises(ValueError):
            integration.parse_apply(stdout+"\n"+integration.UNCHANGED, 0)

    def test_missing_readiness_or_final_receipt(self):
        stdout, _, _, _ = fixture()
        for changed in (stdout.replace(integration.READY, "", 1),
                        stdout.replace(integration.SUCCESS, ""),
                        stdout.replace("Ab123456", "../escape"),
                        stdout+"\n"+integration.SUCCESS):
            with self.assertRaises(ValueError):
                integration.parse_apply(changed, 0)

    def test_receipt_mismatch_blocks(self):
        stdout, receipt, inventory, backup = fixture()
        evidence = integration.parse_apply(stdout, 0)
        for k, v in (("run_id", "124"), ("attempt", True),
                     ("deployment_authorized", True), ("complete", False),
                     ("revision", "c"*40), ("web_image", receipt["worker_image"])):
            altered = {**receipt, k: v}
            with self.assertRaises(ValueError):
                integration.build_event(evidence, altered, inventory, backup, 100)

    def test_current_pair_changed_or_backup_mismatch(self):
        stdout, receipt, inventory, backup = fixture()
        evidence = integration.parse_apply(stdout, 0)
        altered = copy.deepcopy(inventory)
        altered["configured"] = pair(1)["images"]
        with self.assertRaises(ValueError):
            integration.build_event(evidence, receipt, altered, backup, 100)
        with self.assertRaises(ValueError):
            integration.build_event(evidence, receipt, inventory,
                                    backup+"\nWEB_IMAGE=duplicate", 100)

    def test_local_image_missing_blocks(self):
        stdout, receipt, inventory, backup = fixture()
        evidence = integration.parse_apply(stdout, 0)
        inventory["images"].pop()
        with self.assertRaises(ValueError):
            integration.build_event(evidence, receipt, inventory, backup, 100)


if __name__ == "__main__":
    unittest.main()
