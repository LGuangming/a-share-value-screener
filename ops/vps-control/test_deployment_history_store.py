"""DC10-B5 storage tests, using temporary directories only."""
import fcntl
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import deployment_history as history
import deployment_history_store as store
from test_deployment_history import event


class JournalStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.path = self.root / store.NAME

    def test_explicit_initialization_no_clobber(self):
        with self.assertRaises(FileNotFoundError):
            store.update_at(self.fd, event(1, 2, 1))
        store.initialize_at(self.fd)
        self.assertEqual(store.read_at(self.fd), history.empty())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        before = self.path.read_bytes()
        with self.assertRaises(FileExistsError):
            store.initialize_at(self.fd)
        self.assertEqual(self.path.read_bytes(), before)

    def test_registration_and_duplicate_no_rewrite(self):
        store.initialize_at(self.fd)
        e = event(1, 2, 1)
        doc, status = store.update_at(self.fd, e)
        self.assertEqual(status, "registered")
        self.assertEqual(store.read_at(self.fd), doc)
        before = self.path.stat()
        self.assertEqual(store.update_at(self.fd, e), (doc, "duplicate"))
        self.assertEqual(self.path.stat().st_ino, before.st_ino)
        self.assertEqual(self.path.stat().st_mtime_ns, before.st_mtime_ns)

    def test_failed_apply_does_not_write(self):
        store.initialize_at(self.fd)
        before = self.path.stat().st_ino
        self.assertEqual(store.update_at(self.fd, {"outcome": "failed"}),
                         (history.empty(), "not_registered"))
        self.assertEqual(self.path.stat().st_ino, before)

    def test_corrupt_or_duplicate_keys_fail_closed(self):
        store.initialize_at(self.fd)
        for data in (b"not JSON", b'{"schema":"x","schema":"y","records":[]}'):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):
                store.update_at(self.fd, event(1, 2, 1))
            self.assertEqual(self.path.read_bytes(), data)

    def test_untrusted_mode_and_symlink_rejected(self):
        store.initialize_at(self.fd)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            store.read_at(self.fd)
        target = self.root / "target.json"
        self.path.rename(target)
        self.path.symlink_to(target)
        before = target.read_bytes()
        with self.assertRaises(OSError):
            store.update_at(self.fd, event(1, 2, 1))
        self.assertEqual(target.read_bytes(), before)

    def test_competing_lock_fails_without_mutation(self):
        store.initialize_at(self.fd)
        before = self.path.read_bytes()
        other = os.open(self.root / store.LOCK, os.O_RDWR)
        try:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                store.update_at(self.fd, event(1, 2, 1))
        finally:
            os.close(other)
        self.assertEqual(self.path.read_bytes(), before)

    def test_replace_failure_preserves_old_file_and_cleans_temp(self):
        store.initialize_at(self.fd)
        before = self.path.read_bytes()
        with patch.object(store.os, "replace", side_effect=OSError("simulated")):
            with self.assertRaises(OSError):
                store.update_at(self.fd, event(1, 2, 1))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         sorted([store.LOCK, store.NAME]))

    def test_size_limit_preserves_original(self):
        store.initialize_at(self.fd)
        before = self.path.read_bytes()
        with patch.object(store, "MAX_BYTES", len(before) + 1):
            with self.assertRaises(ValueError):
                store.update_at(self.fd, event(1, 2, 1))
        self.assertEqual(self.path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
