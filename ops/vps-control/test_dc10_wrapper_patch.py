"""Offline test of narrow, syntax-checked wrapper patch."""
import unittest
import dc10_wrapper_patch as patch

SOURCE = ("def other():\n    return 42\n\n"
          "def deploy():\n    try:\n" + patch.OLD_RUN + "\n"
          "        state,current=web_state()\n" + patch.OLD_HEALTH +
          "\n            pass\n    except Exception:\n        raise\n")


class WrapperPatchTests(unittest.TestCase):
    def test_preserves_other_function_and_adds_hook(self):
        candidate = patch.patch_source(SOURCE)
        self.assertTrue(candidate.startswith("def other():\n    return 42"))
        self.assertIn("capture=True", candidate)
        self.assertIn("record_after_apply(applied.stdout,applied.returncode)", candidate)
        self.assertIn("DC10_JOURNAL_GAP", candidate)
        self.assertIn("except subprocess.CalledProcessError", candidate)
        compile(candidate, "<test>", "exec")

    def test_missing_anchor_refused(self):
        with self.assertRaises(ValueError):
            patch.patch_source(SOURCE.replace("2025", "2026"))

    def test_already_patched_refused(self):
        with self.assertRaises(ValueError):
            patch.patch_source(patch.patch_source(SOURCE))


if __name__ == "__main__":
    unittest.main()
