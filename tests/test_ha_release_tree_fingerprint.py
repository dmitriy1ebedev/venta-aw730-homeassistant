import tempfile
import json
import unittest
from pathlib import Path
from scripts import ha_release_transaction as tx

class FingerprintTest(unittest.TestCase):
    def test_exact_package_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            for p in (a, b):
                (p / "manifest.json").write_text("{}")
                (p / "humidifier.py").write_text("code")
            (a / "__pycache__").mkdir()
            (a / "__pycache__" / "ignored.pyc").write_bytes(b"cache")
            expected = tx.component_fingerprint(a)
            self.assertEqual(expected, tx.component_fingerprint(b))
            (b / "humidifier.py").write_text("new!")
            self.assertNotEqual(expected, tx.component_fingerprint(b))
            (b / "humidifier.py").write_text("code")
            (b / "extra.py").write_text("extra")
            self.assertNotEqual(expected, tx.component_fingerprint(b))
            (b / "extra.py").unlink()
            (b / "link.py").symlink_to(a / "humidifier.py")
            with self.assertRaisesRegex(ValueError, "unsafe_component_content"):
                tx.component_fingerprint(b)

    def test_verify_rejects_modified_file_with_same_version(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = root / "ledger"
            live = root / "custom_components" / tx.DOMAIN
            live.mkdir(parents=True)
            (live / "manifest.json").write_text(json.dumps({"domain":tx.DOMAIN,"version":tx.NEW}))
            (live / "humidifier.py").write_text("candidate")
            p = tx.paths(root, ledger, tx.NEW)
            p["base"].mkdir(parents=True, mode=0o700)
            tx.private_write(p["meta"], json.dumps({
                "status":"INSTALLED_NEEDS_RESTART", "originals":{},
                "version":tx.NEW, "old_version":tx.EXPECTED_OLD,
                "candidate_tree":tx.component_fingerprint(live),
            }).encode())
            self.assertEqual(tx.verify(root, ledger, check_health=False)["status"], "PRODUCTION_VERIFY_PASS")
            (live / "humidifier.py").write_text("different")
            with self.assertRaisesRegex(ValueError, "installed_component_fingerprint_mismatch"):
                tx.verify(root, ledger, check_health=False)

if __name__ == "__main__":
    unittest.main()
