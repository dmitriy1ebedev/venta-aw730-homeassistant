"""Release backup selector: fresh custom backup only, never a guess."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import ha_release_backup_id as selector


def write_backup(directory: Path, name: str, metadata: dict | bytes | None) -> Path:
    path = directory / name
    with tarfile.open(path, "w") as archive:
        if isinstance(metadata, bytes):
            payload = metadata
        elif metadata is None:
            payload = b"{}"
        else:
            payload = json.dumps(metadata).encode()
        info = tarfile.TarInfo("./backup.json")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    return path


class BackupSelectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = time.time()

    def test_newest_fresh_custom_backup_is_selected(self):
        write_backup(self.root, "Custom_backup_old.tar", {"slug": "aaaaaaaa"})
        older = self.root / "Custom_backup_old.tar"
        os.utime(older, (self.now - 600, self.now - 600))
        write_backup(self.root, "Custom_backup_new.tar", {"slug": "bbbbbbbb"})
        newer = self.root / "Custom_backup_new.tar"
        os.utime(newer, (self.now - 10, self.now - 10))
        self.assertEqual(selector.resolve(self.root, now=self.now), "bbbbbbbb")

    def test_stale_backup_is_refused(self):
        stale = write_backup(self.root, "Custom_backup_stale.tar", {"slug": "cccccccc"})
        os.utime(stale, (self.now - 7300, self.now - 7300))
        with self.assertRaisesRegex(ValueError, "fresh_native_backup_missing"):
            selector.resolve(self.root, now=self.now)

    def test_protected_and_foreign_archives_are_ignored(self):
        write_backup(self.root, "Automatic_backup_2026.tar",
                     {"slug": "dddddddd", "protected": True})
        write_backup(self.root, "Custom_backup_bad.tar", {"slug": "not-a-slug"})
        write_backup(self.root, "Custom_backup_garbage.tar", b"not json")
        with self.assertRaisesRegex(ValueError, "fresh_native_backup_missing"):
            selector.resolve(self.root, now=self.now)

    def test_unprotected_snapshot_with_any_name_is_accepted(self):
        path = write_backup(self.root, "MCPshka_0123456789abcdef.tar",
                            {"slug": "abcdef12", "protected": False, "type": "partial"})
        os.utime(path, (self.now - 5, self.now - 5))
        self.assertEqual(selector.resolve(self.root, now=self.now), "abcdef12")

    def test_symlink_and_member_without_metadata_are_ignored(self):
        real = write_backup(self.root, "Custom_backup_real.tar", {"slug": "eeeeeeee"})
        os.utime(real, (self.now - 30, self.now - 30))
        link = self.root / "Custom_backup_link.tar"
        link.symlink_to(real)
        empty = self.root / "Custom_backup_empty.tar"
        with tarfile.open(empty, "w") as archive:
            info = tarfile.TarInfo("./other.json")
            info.size = 2
            archive.addfile(info, io.BytesIO(b"{}"))
        self.assertEqual(selector.resolve(self.root, now=self.now), "eeeeeeee")

    def test_equally_new_candidates_are_reported_as_ambiguous(self):
        first = write_backup(self.root, "Custom_backup_a.tar", {"slug": "11111111"})
        second = write_backup(self.root, "Custom_backup_b.tar", {"slug": "22222222"})
        for path in (first, second):
            os.utime(path, (self.now - 5, self.now - 5))
        with self.assertRaisesRegex(ValueError, "fresh_native_backup_not_unique"):
            selector.resolve(self.root, now=self.now)

    def test_missing_directory_is_refused(self):
        with self.assertRaisesRegex(ValueError, "native_backup_directory_missing"):
            selector.resolve(self.root / "absent", now=self.now)

    def test_cli_prints_the_captured_identifier(self):
        write_backup(self.root, "Custom_backup_ok.tar", {"slug": "abcdef01"})
        result = subprocess.run(
            [sys.executable, str(Path(selector.__file__)), "--version", "1.3.10",
             "--backups-root", str(self.root)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload, {"status": "BACKUP_ID", "backup_id": "abcdef01"})
        self.assertRegex(result.stdout, r'"backup_id": "([a-f0-9]{8})"')


if __name__ == "__main__":
    unittest.main()
