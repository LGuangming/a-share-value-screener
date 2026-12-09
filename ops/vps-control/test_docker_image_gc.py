#!/usr/bin/python3
"""DC10-A offline tests: no Docker, network or host mutations."""
from pathlib import Path
import runpy
import unittest

MODULE = runpy.run_path(str(Path(__file__).with_name("docker-image-gc.py")))
classify = MODULE["classify"]
managed_kind = MODULE["managed_kind"]
prefix = MODULE["PREFIX"]

def img(n, refs):
    return {"id": "sha256:" + str(n) * 64, "refs": refs,
            "created": "2026-12-01T00:00:00Z", "revision": None}

class ImageRetentionTests(unittest.TestCase):
    def test_exact_repositories_only(self):
        self.assertEqual(managed_kind([prefix + "web@sha256:" + "a"*64]), "web")
        self.assertEqual(managed_kind([prefix + "worker-test-pr28:test"]), "test-worker")
        self.assertIsNone(managed_kind([prefix + "worker-future:test"]))
        self.assertIsNone(managed_kind([prefix + "worker:bootstrap-owner-test"]))
        self.assertIsNone(managed_kind([prefix + "worker:test", "other:latest"]))
        self.assertIsNone(managed_kind([prefix + "worker:test", prefix + "web:test"]))
        self.assertIsNone(managed_kind([]))

    def test_container_and_current_compose_protection(self):
        a = img(1, [prefix + "web:latest"])
        b = img(2, [prefix + "worker:latest"])
        rows = classify([a, b], {a["id"]}, {b["id"]})
        self.assertEqual([r["reason"] for r in rows], ["container_or_current_compose"]*2)

    def test_no_deletion_without_verified_history(self):
        a = img(1, [prefix + "worker:old"])
        b = img(2, ["postgres:18.7-alpine"])
        rows = classify([a, b], set(), set())
        self.assertEqual([r["decision"] for r in rows], ["retain", "retain"])
        self.assertEqual(rows[0]["reason"], "deployment_history_and_task_references_unverified")
        self.assertEqual(rows[1]["reason"], "unmanaged_or_ambiguous")

    def test_invalid_image_id(self):
        a = img(1, [])
        a["id"] = "unsafe"
        with self.assertRaises(ValueError):
            classify([a], set(), set())

class DockerMetadataTests(unittest.TestCase):
    def test_optional_image_config_and_aliases(self):
        parse = MODULE["parse_image"]
        image_id = "sha256:" + "a"*64
        for config in (None, {}, {"Labels": None}):
            row = parse({"Id": image_id, "RepoTags": None,
                         "RepoDigests": None, "Config": config})
            self.assertEqual(row["id"], image_id)
            self.assertEqual(row["refs"], [])
            self.assertIsNone(row["revision"])
            self.assertEqual(classify([row], set(), set())[0]["decision"], "retain")

    def test_native_metadata_preserves_digest_alias_and_revision(self):
        image_id = "sha256:" + "b"*64
        ref = prefix + "worker@" + image_id
        row = MODULE["parse_image"]({
            "Id": image_id, "RepoTags": [], "RepoDigests": [ref],
            "Created": "2026-12-01T00:00:00Z",
            "Config": {"Labels": {"org.opencontainers.image.revision": "c"*40}}})
        self.assertEqual(row["refs"], [ref])
        self.assertEqual(row["revision"], "c"*40)

    def test_full_listing_ids_only(self):
        normalize = MODULE["listing_id"]
        self.assertEqual(normalize("d"*64), "sha256:" + "d"*64)
        self.assertEqual(normalize("sha256:" + "d"*64), "sha256:" + "d"*64)
        for invalid in ("d"*12, "invalid", ""):
            with self.assertRaises(ValueError):
                normalize(invalid)

    def test_invalid_aliases_remain_blocked(self):
        with self.assertRaises(ValueError):
            MODULE["parse_image"]({"Id": "sha256:" + "a"*64,
                                   "RepoTags": "not a list"})

class HistoryPreviewTests(unittest.TestCase):
    def fixture(self):
        rows = [img(1, [prefix + "web@sha256:" + "a"*64]),
                img(2, [prefix + "worker@sha256:" + "b"*64]),
                img(3, [prefix + "web@sha256:" + "c"*64]),
                img(4, [prefix + "worker@sha256:" + "d"*64])]
        for i, row in enumerate(rows):
            row["revision"] = ("a" if i < 2 else "b") * 40
        report = {"images": rows, "captured_unix": 1, "blockers": [],
                  "configured": {role: {"id": row["id"], "ref": row["refs"][0]}
                                 for role, row in zip(("web", "worker"), rows)}}
        receipt = {"complete": True, "revision": "a"*40,
                   "deployment_authorized": False,
                   "web_image": rows[0]["refs"][0], "worker_image": rows[1]["refs"][0]}
        return report, receipt, rows

    def test_current_and_rollback_protected_without_success_claim(self):
        report, receipt, rows = self.fixture()
        preview = MODULE["history_preview"](report, receipt,
            [(".env.rollback-test", [r["refs"][0] for r in rows[2:]])])
        self.assertTrue(preview["current"]["release_receipt_matches"])
        self.assertFalse(preview["current"]["deployment_authorized"])
        self.assertFalse(preview["current"]["successful_deploy_certified"])
        self.assertTrue(preview["rollback_records"][0]["pair"]["local_pair_verified"])
        self.assertFalse(preview["rollback_records"][0]["successful_deploy_certified"])
        self.assertEqual(len(preview["protected_image_ids"]), 4)
        self.assertFalse(preview["apply_enabled"])

    def test_partial_and_missing_rollback_kept_uncertified(self):
        report, receipt, rows = self.fixture()
        preview = MODULE["history_preview"](report, receipt, [
            ("partial", [rows[2]["refs"][0]]),
            ("absent", [prefix + "web@sha256:" + "e"*64,
                        prefix + "worker@sha256:" + "f"*64])])
        self.assertIsNone(preview["rollback_records"][0]["pair"])
        self.assertFalse(preview["rollback_records"][1]["pair"]["local_pair_verified"])
        self.assertIn(rows[2]["id"], preview["protected_image_ids"])

    def test_current_revision_mismatch_blocks(self):
        report, receipt, rows = self.fixture()
        rows[1]["revision"] = "c"*40
        with self.assertRaises(ValueError):
            MODULE["history_preview"](report, receipt, [])

    def test_receipt_mismatch_not_certified(self):
        report, receipt, rows = self.fixture()
        receipt["web_image"] = rows[2]["refs"][0]
        preview = MODULE["history_preview"](report, receipt, [])
        self.assertFalse(preview["current"]["release_receipt_matches"])
        self.assertFalse(preview["current"]["successful_deploy_certified"])

if __name__ == "__main__":
    unittest.main()
