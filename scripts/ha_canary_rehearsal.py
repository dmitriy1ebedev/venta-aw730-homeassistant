"""Offline-only Venta installation and exact rollback rehearsal."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
from tempfile import TemporaryDirectory
import zipfile

DOMAIN = "venta_homekit_native"
PREFIX = ("custom_components", DOMAIN)
LIMIT = 32 * 1024 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


def content(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("unsafe component directory")
    result = {}
    total = 0
    for p in root.rglob("*"):
        if p.is_symlink():
            raise ValueError("symlink in component")
        if p.is_dir():
            continue
        if not p.is_file():
            raise ValueError("nonregular component file")
        total += p.stat().st_size
        if total > LIMIT:
            raise ValueError("component exceeds size budget")
        result[p.relative_to(root).as_posix()] = digest(p.read_bytes())
    return result


def component_version(root):
    p = root / "manifest.json"
    if p.is_symlink() or not p.is_file() or p.stat().st_size > 32_768:
        raise ValueError("invalid manifest file")
    manifest = json.loads(p.read_bytes())
    if manifest.get("domain") != DOMAIN or not re.fullmatch(r"\d+\.\d+\.\d+", manifest.get("version", "")):
        raise ValueError("invalid manifest identity")
    return manifest["version"]


def stage(archive, expected_sha, dest):
    if archive.is_symlink() or not archive.is_file() or archive.stat().st_size > LIMIT:
        raise ValueError("unsafe archive file")
    raw = archive.read_bytes()
    if digest(raw) != expected_sha:
        raise ValueError("candidate digest mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        seen = set()
        total = 0
        for member in z.infolist():
            parts = PurePosixPath(member.filename).parts
            mode = (member.external_attr >> 16) & 0xFFFF
            if (parts[:2] != PREFIX or len(parts) < 3 or ".." in parts
                    or "\\" in member.filename or member.is_dir()
                    or member.filename != "/".join(parts)
                    or stat.S_IFMT(mode) not in (0, stat.S_IFREG)):
                raise ValueError("unsafe archive member")
            relative = parts[2:]
            if relative in seen:
                raise ValueError("duplicate archive member")
            seen.add(relative)
            total += member.file_size
            if total > LIMIT or len(seen) > 400:
                raise ValueError("archive exceeds size budget")
            p = dest.joinpath(*relative)
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("xb") as out:
                out.write(z.read(member))
    if not (dest / "__init__.py").is_file():
        raise ValueError("invalid component structure")


def rehearse(archive, expected_sha, baseline, expected_old, expected_new, after_swap=None):
    """No production changes: copy, swap, verify and roll back only in temp."""
    original = content(baseline)
    if component_version(baseline) != expected_old:
        raise ValueError("baseline version mismatch")
    with TemporaryDirectory(prefix="venta-canary-") as tmp:
        temp = Path(tmp)
        live, parked, candidate = [temp / name for name in ("live", "parked", "candidate")]
        shutil.copytree(baseline, live)
        if content(live) != original:
            raise ValueError("baseline changed during capture")
        stage(archive, expected_sha, candidate)
        if component_version(candidate) != expected_new:
            raise ValueError("candidate version mismatch")
        expected = content(candidate)
        if expected == original:
            raise ValueError("candidate unchanged")
        live.rename(parked)
        candidate.rename(live)
        try:
            if after_swap is not None:
                after_swap(live)
            if component_version(live) != expected_new or content(live) != expected:
                raise ValueError("staged install verification failed")
        finally:
            live.rename(temp / "rejected")
            parked.rename(live)
            if content(live) != original or component_version(live) != expected_old:
                raise ValueError("rollback differs from baseline")
    return {"install_rehearsal": "PASS", "rollback_rehearsal": "PASS",
            "candidate_sha256": expected_sha, "baseline_version": expected_old,
            "candidate_version": expected_new, "production_changed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--fixture-component", type=Path, required=True)
    parser.add_argument("--baseline-version", required=True)
    parser.add_argument("--candidate-version", required=True)
    args = parser.parse_args()
    print(json.dumps(rehearse(args.archive, args.sha256, args.fixture_component,
                                      args.baseline_version, args.candidate_version)))


if __name__ == "__main__":
    main()
