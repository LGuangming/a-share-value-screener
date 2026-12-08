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

if __name__ == "__main__":
    unittest.main()
