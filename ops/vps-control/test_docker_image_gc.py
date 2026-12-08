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

if __name__ == "__main__":
    unittest.main()
