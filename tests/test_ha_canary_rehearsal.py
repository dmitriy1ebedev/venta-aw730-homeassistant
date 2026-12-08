"""No Home Assistant configuration or device is used by these tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from scripts.ha_canary_rehearsal import PREFIX, digest, rehearse


class RehearsalTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.baseline = root / "old"
        self.baseline.mkdir()
        (self.baseline / "manifest.json").write_text(
            '{"version":"1.3.0","domain":"venta_homekit_native"}')
        (self.baseline / "__init__.py").write_text("# original\n")
        self.archive = root / "candidate.zip"
        self.make_archive()

    def make_archive(self, extra=None):
        prefix = "/".join(PREFIX) + "/"
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr(prefix + "manifest.json",
                             '{"version":"1.3.0","domain":"venta_homekit_native"}')
            archive.writestr(prefix + "__init__.py", "# candidate\n")
            if extra:
                archive.writestr(prefix + extra, "invalid")

    def run_rehearsal(self, sha=None, before="1.3.0", after="1.3.0", hook=None):
        return rehearse(self.archive, sha or digest(self.archive.read_bytes()),
                        self.baseline, before, after, hook)

    def test_exact_hash_differentiates_same_version_and_rolls_back(self):
        result = self.run_rehearsal()
        self.assertEqual(result["rollback_rehearsal"], "PASS")
        self.assertFalse(result["production_changed"])
        self.assertEqual((self.baseline / "__init__.py").read_text(), "# original\n")

    def test_wrong_version_and_checksum_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "baseline version mismatch"):
            self.run_rehearsal(before="1.2.0")
        with self.assertRaisesRegex(ValueError, "candidate version mismatch"):
            self.run_rehearsal(after="1.4.0")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.run_rehearsal(sha="0" * 64)

    def test_traversal_is_rejected(self):
        self.make_archive("../escape")
        with self.assertRaisesRegex(ValueError, "unsafe archive"):
            self.run_rehearsal()

    def test_swap_corruption_does_not_change_original_fixture(self):
        def corrupt(staged):
            (staged / "__init__.py").write_text("# changed\n")
        with self.assertRaisesRegex(ValueError, "verification failed"):
            self.run_rehearsal(hook=corrupt)
        self.assertEqual((self.baseline / "__init__.py").read_text(), "# original\n")
