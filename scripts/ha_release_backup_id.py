"""Resolve the exact fresh Home Assistant backup ID for a patch release.

Read-only: scans completed native backups (Home Assistant or the bounded
MCPshka snapshot taken before a mutating service call) and requires a fresh,
unprotected archive whose `backup.json` carries a valid slug. Prints the slug
for the release recipe's `capture`. Never guesses: a missing, stale, encrypted
or ambiguous candidate fails the release instead of selecting a bad backup.
"""
from __future__ import annotations

import argparse
import json
import re
import tarfile
import time
from pathlib import Path

DEFAULT_BACKUPS = Path("/opt/homeassistant/config/backups")
MAX_AGE_SECONDS = 7200
MAX_METADATA = 16385
ARCHIVE_PATTERN = "*.tar"
SLUG = re.compile(r"[a-f0-9]{8}\Z")


def _slug(path: Path, now: float, max_age: int) -> str | None:
    if path.is_symlink() or not path.is_file():
        return None
    if not 0 <= now - path.stat().st_mtime <= max_age:
        return None
    try:
        with tarfile.open(path, "r:") as archive:
            member = archive.extractfile("./backup.json")
            metadata = json.loads(member.read(MAX_METADATA)) if member is not None else None
    except (tarfile.TarError, OSError, ValueError):
        return None
    if not isinstance(metadata, dict) or metadata.get("protected") is True:
        return None
    slug = metadata.get("slug")
    return slug if isinstance(slug, str) and SLUG.fullmatch(slug) else None


def resolve(root: Path, *, max_age: int = MAX_AGE_SECONDS, now: float | None = None) -> str:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("native_backup_directory_missing")
    moment = time.time() if now is None else now
    found = []
    for path in root.glob(ARCHIVE_PATTERN):
        slug = _slug(path, moment, max_age)
        if slug is not None:
            found.append((path.stat().st_mtime, slug))
    if not found:
        raise ValueError("fresh_native_backup_missing")
    newest = max(stamp for stamp, _ in found)
    slugs = {slug for stamp, slug in found if stamp == newest}
    if len(slugs) != 1:
        raise ValueError("fresh_native_backup_not_unique")
    return slugs.pop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--backups-root", type=Path, default=DEFAULT_BACKUPS)
    args = parser.parse_args(argv)
    try:
        slug = resolve(args.backups_root)
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "FAILED", "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps({"status": "BACKUP_ID", "backup_id": slug}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
