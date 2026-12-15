"""Venta 1.2.0 Home Assistant release transaction (root-only production phases).

No live YAML→UI migration, no LocalTuya writes, no Apple Home re-pairing.
The owner approves this exact script and release recipe through MCPshka.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tarfile
import time

try:
    from .build_release import component_files
    from .ha_private_restore_audit import audit, required_paths
except ImportError:  # Direct production script invocation.
    from build_release import component_files
    from ha_private_restore_audit import audit, required_paths

DOMAIN = "venta_homekit_native"
EXPECTED_OLD = "1.0.4"
NEW = "1.2.0"
DEFAULT_CONFIG = Path("/opt/homeassistant/config")
DEFAULT_LEDGER = Path("/var/lib/venta-aw730-releases")
DEFAULT_SCRATCH = Path("/dev/shm")
MAX_GUARD_FILE = 2 * 1024 * 1024
EXPECTED_OLD_INIT_SHA256: str | None = None
EXPECTED_OLD_TREES = {
    "patch-1.3.7": "8a2f2d5b99472d86a918c4eefc30d0e1f79d64a69afeeb851fadad4e8bb4ef46",
    "patch-1.3.8": "dba36f6f073acad1274620c1a8e3a09fc00272dbc1e18718a5d131fc5b6177e6",
    "patch-1.3.9": "dba36f6f073acad1274620c1a8e3a09fc00272dbc1e18718a5d131fc5b6177e6",
    "patch-1.3.10": "dba36f6f073acad1274620c1a8e3a09fc00272dbc1e18718a5d131fc5b6177e6",
    "patch-1.3.11": "dba36f6f073acad1274620c1a8e3a09fc00272dbc1e18718a5d131fc5b6177e6",
    # a4a1129: component shipped by the verified 1.3.11 HA release.
    "patch-1.3.12": "c49f7f3c82dd8608522985c84678a40c609f5ae25924225b9a6ccb46fa4a2194",
    # cae2971: exact component transferred by the preceding 1.3.12 release.
    "patch-1.3.13": "f79513e3bec62ef2f7458b86b6147e244e398d6c0849f46cb316245d9751abe7",
    # 0ee57f1: exact component transferred by the preceding 1.3.13 release.
    "patch-1.3.14": "d0fd2289cfd4d4dc4c47e4fb83c88f67fd19646eaa89be79fb710069d66cb6c6",
    # 3fa4ee4: exact component transferred by 1.3.14.
    "patch-1.3.15": "5dd70d8e8898781140a401080d4f9ffe6695d9cb17bf7ac0e4fbc83a570c19dc",
    # b0e023c: exact component transferred by 1.3.15 (42 files, git tree of that commit).
    "patch-1.3.16": "cd4ddda3c1cf2c9f91641954e33faa297e29354eabd1973dde06b0be3b4542ee",
}
EXPECTED_OLD_TREE_SHA256: str | None = None
EXPECTED_BACKUP_ID: str | None = None

# Explicit allowlist of audited release pairs. The historical default
# stays unchanged; a patch profile is not a way to skip the release gate.
RELEASE_PROFILES = {
    "legacy": ("1.0.4", "1.2.0", None),
    "patch-1.3.1": (
        "1.3.0", "1.3.1",
        "2f8294865db635ddd8b9a7d4f5d7306f8bec0c8892bf870609f3e71b634fc36e",
    ),
    "patch-1.3.2": (
        "1.3.0", "1.3.2",
        "2f8294865db635ddd8b9a7d4f5d7306f8bec0c8892bf870609f3e71b634fc36e",
    ),
    "patch-1.3.3": (
        "1.3.0", "1.3.3",
        "2f8294865db635ddd8b9a7d4f5d7306f8bec0c8892bf870609f3e71b634fc36e",
    ),
    "patch-1.3.4": (
        "1.3.0", "1.3.4",
        "2f8294865db635ddd8b9a7d4f5d7306f8bec0c8892bf870609f3e71b634fc36e",
    ),
    "patch-1.3.5": (
        "1.3.0", "1.3.5",
        "2f8294865db635ddd8b9a7d4f5d7306f8bec0c8892bf870609f3e71b634fc36e",
    ),
    "patch-1.3.6": (
        "1.3.0", "1.3.6",
        "2f8294865db635ddd8b9a7d4f5d7306f8bec0c8892bf870609f3e71b634fc36e",
    ),
    "patch-1.3.7": (
        "1.3.6", "1.3.7",
        "1f6254382593a4a2edcda568839f27f59c06f650e468bece1713d5907cf085ac",
    ),
    "patch-1.3.8": (
        "1.3.7", "1.3.8",
        "2a5297c88ac9bfb0c0d13181ec4742d30e3143d66a336c352b15b86b865d9c39",
    ),
    "patch-1.3.9": (
        "1.3.7", "1.3.9",
        "2a5297c88ac9bfb0c0d13181ec4742d30e3143d66a336c352b15b86b865d9c39",
    ),
    "patch-1.3.10": (
        "1.3.7", "1.3.10",
        "2a5297c88ac9bfb0c0d13181ec4742d30e3143d66a336c352b15b86b865d9c39",
    ),
    "patch-1.3.11": (
        "1.3.7", "1.3.11",
        "2a5297c88ac9bfb0c0d13181ec4742d30e3143d66a336c352b15b86b865d9c39",
    ),
    "patch-1.3.12": (
        "1.3.11", "1.3.12",
        "ea1507ede1744659f69dd6fbae36eae38d212fbdf8cdd0813f392659c7f1bb38",
    ),
    "patch-1.3.13": (
        "1.3.12", "1.3.13",
        "ea1507ede1744659f69dd6fbae36eae38d212fbdf8cdd0813f392659c7f1bb38",
    ),
    "patch-1.3.14": (
        "1.3.13", "1.3.14",
        "e3d28fabb23f670553667b4f0859b7f1ef7d8f02437aad2e26e62e875bee04fc",
    ),
    "patch-1.3.15": (
        "1.3.14", "1.3.15",
        "dd63eb9dc3e5352bae4e882497cde71673ed840a1dc8c78eb7b592f8cab6fb93",
    ),
    "patch-1.3.16": (
        "1.3.15", "1.3.16",
        "dd63eb9dc3e5352bae4e882497cde71673ed840a1dc8c78eb7b592f8cab6fb93",
    ),
}
PATCH_TRANSFER_VERSIONS = frozenset({"1.3.2", "1.3.3", "1.3.4", "1.3.5", "1.3.6", "1.3.7", "1.3.8", "1.3.9", "1.3.10", "1.3.11", "1.3.12", "1.3.13", "1.3.14", "1.3.15", "1.3.16"})


def validate_live_code(component: Path, expected: str | None) -> None:
    if expected is not None and sha(safe_regular(component / "__init__.py")) != expected:
        raise ValueError("existing_code_fingerprint_mismatch")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_regular(path: Path, max_size: int = MAX_GUARD_FILE) -> bytes:
    if (
        path.is_symlink() or not path.is_file()
        or not stat.S_ISREG(path.stat().st_mode)
        or path.stat().st_size > max_size or path.stat().st_size < 1
    ):
        raise ValueError("missing_or_unsafe_release_input")
    return path.read_bytes()


def manifest_version(path: Path) -> str:
    value = json.loads(safe_regular(path, 32768))
    if value.get("domain") != DOMAIN or not isinstance(value.get("version"), str):
        raise ValueError("not_venta_component")
    return value["version"]


def source_version(source: Path) -> str:
    component = source / "custom_components" / DOMAIN
    if source.is_symlink() or component.is_symlink():
        raise ValueError("symlinked_release_source")
    version = manifest_version(component / "manifest.json")
    if version != NEW:
        raise ValueError("release_source_wrong_version")
    # Validate public packaging allowlist, symlinks, credentials and file caps.
    component_files(source)
    if (source / "VERSION").read_text(encoding="ascii").strip() != NEW:
        raise ValueError("VERSION_mismatch")
    return version


def native_bridge_binding(root: Path, entries: list[dict], exposed: str) -> bool:
    """Prove the exported humidifier belongs to the existing native entry."""
    native = [
        entry for entry in entries
        if entry.get("domain") == DOMAIN and not entry.get("disabled_by")
        and isinstance(entry.get("data"), dict)
        and entry["data"].get("native_only") is True
    ]
    if len(native) != 1:
        return False
    entry_id = native[0].get("entry_id")
    source = native[0]["data"].get("humidifier_entity")
    if (not isinstance(entry_id, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{6,80}", entry_id)
        or not isinstance(source, str)
        or not re.fullmatch(r"humidifier\.[a-z0-9_]+", source)
        or source == exposed):
        return False
    try:
        registry = json.loads(safe_regular(root / ".storage/core.entity_registry"))
        entities = registry["data"]["entities"]
        if not isinstance(entities, list):
            return False
        exposed_rows = [row for row in entities if isinstance(row, dict)
                        and row.get("entity_id") == exposed]
        source_rows = [row for row in entities if isinstance(row, dict)
                       and row.get("entity_id") == source]
    except (ValueError, KeyError, TypeError, OSError):
        return False
    return (len(exposed_rows) == len(source_rows) == 1
            and exposed_rows[0].get("platform") == DOMAIN
            and exposed_rows[0].get("config_entry_id") == entry_id
            and not exposed_rows[0].get("disabled_by")
            and source_rows[0].get("platform") == "localtuya"
            and not source_rows[0].get("disabled_by"))


def select_bridge(root: Path) -> str:
    """Existing bridge that exports precisely one Venta-like humidifier."""
    store = json.loads(safe_regular(root / ".storage/core.config_entries"))
    candidates = []
    entries = store.get("data", {}).get("entries", [])
    for entry in entries:
        if entry.get("domain") != "homekit" or entry.get("disabled_by"):
            continue
        options = entry.get("options") or {}
        filters = options.get("filter") or {}
        include = filters.get("include_entities") or []
        excluded = filters.get("exclude_entities") or []
        hums = [x for x in include if isinstance(x, str) and x.startswith("humidifier.")]
        if len(hums) == 1 and hums[0] not in excluded:
            candidates.append((entry.get("entry_id"), hums[0]))
    if len(candidates) != 1:
        raise ValueError("cannot_disambiguate_existing_homekit_bridge")
    bridge, entity = candidates[0]
    if not isinstance(bridge, str) or not re.fullmatch(r"[A-Za-z0-9_-]{6,80}", bridge):
        raise ValueError("homekit_bridge_id_invalid")
    # The existing legacy YAML remains in place throughout this release.
    legacy = safe_regular(root / "configuration.yaml", 2 * 1024 * 1024)
    if (b"venta_homekit_native:" in legacy
        and b"humidifier_entity:" in legacy
        and entity.encode() in legacy):
        return bridge
    if NEW in ("1.3.12", "1.3.13", "1.3.14", "1.3.15", "1.3.16") and native_bridge_binding(root, entries, entity):
        return bridge
    raise ValueError("legacy_yaml_binding_not_present")


def healthy() -> bool:
    p = subprocess.run(
        ["/usr/bin/docker", "inspect", "--format", "{{.State.Health.Status}}", "homeassistant"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        timeout=12, check=False,
    )
    return p.returncode == 0 and p.stdout.strip() == "healthy"


def newest_backup(root: Path, *, max_age: int = 7200) -> Path:
    backups = root / "backups"
    if not backups.is_dir() or backups.is_symlink():
        raise ValueError("native_backup_directory_missing")
    options = [
        f for f in backups.glob("*.tar")
        if f.is_file() and not f.is_symlink()
        and f.name.startswith("Custom_backup_")
    ]
    if not options:
        raise ValueError("fresh_native_backup_missing")
    path = max(options, key=lambda f: f.stat().st_mtime)
    if time.time() - path.stat().st_mtime > max_age:
        raise ValueError("native_backup_stale")
    return path


def fresh_backup_by_id(root: Path, backup_id: str, *, max_age: int = 7200) -> Path:
    """Resolve the exact local backup reported completed by Home Assistant."""
    if not re.fullmatch(r"[a-f0-9]{8}", backup_id):
        raise ValueError("invalid_native_backup_id")
    backups = root / "backups"
    if not backups.is_dir() or backups.is_symlink():
        raise ValueError("native_backup_directory_missing")
    matches = []
    now = time.time()
    for path in backups.glob("*.tar"):
        if path.is_symlink() or not path.is_file():
            continue
        if not 0 <= now - path.stat().st_mtime <= max_age:
            continue
        try:
            with tarfile.open(path, "r:") as archive:
                selected = archive.extractfile("./backup.json")
                metadata = json.loads(selected.read(16385)) if selected is not None else None
        except (tarfile.TarError, KeyError, ValueError, OSError):
            continue
        if isinstance(metadata, dict) and metadata.get("slug") == backup_id:
            matches.append(path)
    if len(matches) != 1:
        raise ValueError("fresh_requested_native_backup_not_unique")
    return matches[0]


# HA 2026.11.1 shallow-copies YAML HomeKit entity_config. Its runtime then
# enriches nested media player dictionaries; a later YAML import removes those
# derived keys. Never stage a guarded restart with that known-unstable baseline.
HOMEKIT_RUNTIME_MEDIA_FIELDS = frozenset({"manufacturer", "model", "platform", "sw_version"})


def check_homekit_yaml_boot_baseline(blob: bytes) -> None:
    try:
        entries = json.loads(blob)["data"]["entries"]
        if not isinstance(entries, list):
            raise TypeError
        for row in entries:
            if row["domain"] != "homekit" or row.get("source") != "import":
                continue
            entity_config = row.get("options", {}).get("entity_config", {})
            if not isinstance(entity_config, dict):
                raise TypeError
            for key, settings in entity_config.items():
                if not isinstance(settings, dict):
                    raise TypeError
                if key.startswith("media_player.") and HOMEKIT_RUNTIME_MEDIA_FIELDS.intersection(settings):
                    raise ValueError("homekit_yaml_runtime_metadata_in_baseline")
    except (TypeError, KeyError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError("homekit_yaml_boot_baseline_unreadable") from exc


def verify_baseline(source: Path, root: Path, scratch: Path) -> tuple[str, Path]:
    source_version(source)
    component = root / "custom_components" / DOMAIN
    if component.is_symlink() or not component.is_dir():
        raise ValueError("existing_venta_component_unavailable")
    if manifest_version(component / "manifest.json") != EXPECTED_OLD:
        raise ValueError("existing_version_mismatch")
    validate_live_code(component, EXPECTED_OLD_INIT_SHA256)
    require_fingerprint(component, EXPECTED_OLD_TREE_SHA256, "existing_component_tree_mismatch")
    if not healthy():
        raise ValueError("running_homeassistant_not_healthy")
    if NEW in PATCH_TRANSFER_VERSIONS:
        check_homekit_yaml_boot_baseline(safe_regular(root / ".storage/core.config_entries"))
    bridge = select_bridge(root)
    backup = (
        fresh_backup_by_id(root, EXPECTED_BACKUP_ID)
        if EXPECTED_BACKUP_ID is not None else newest_backup(root)
    )
    result = audit(backup, root, bridge, scratch_root=scratch)
    if result["status"] != "PASS" or result["restored_in_private_scratch"] != 6:
        raise ValueError("backup_restore_audit_failed")
    return bridge, backup


def safe_directory_tree(path: Path) -> None:
    if not path.is_dir() or path.is_symlink():
        raise ValueError("unsafe_component_directory")
    for f in path.rglob("*"):
        if f.is_symlink() or (not f.is_file() and not f.is_dir()):
            raise ValueError("unsafe_component_content")


def component_fingerprint(path: Path) -> str:
    """SHA-256 over relative paths and bytes, excluding Python bytecode."""
    safe_directory_tree(path)
    entries = []
    total = 0
    for p in sorted(path.rglob("*")):
        rel = p.relative_to(path)
        if p.is_dir() or "__pycache__" in rel.parts or p.suffix in {".pyc", ".pyo"}:
            continue
        size = p.stat().st_size
        total += size
        if size > 8 * 1024 * 1024 or total > 32 * 1024 * 1024 or len(entries) >= 512:
            raise ValueError("component_fingerprint_budget_exceeded")
        with p.open("rb") as stream:
            entries.append([rel.as_posix(), hashlib.file_digest(stream, "sha256").hexdigest()])
    if not entries:
        raise ValueError("empty_component_fingerprint")
    return sha(json.dumps(entries, separators=(",", ":"), ensure_ascii=True).encode("ascii"))


def require_fingerprint(path: Path, expected: str | None, reason: str) -> None:
    # Old receipts are still usable for rollback; every new stage records hashes.
    if expected is not None and component_fingerprint(path) != expected:
        raise ValueError(reason)


def paths(root: Path, ledger: Path, version: str) -> dict[str, Path]:
    if version != NEW or root.is_symlink() or not root.is_dir():
        raise ValueError("invalid_release_target")
    parent = root / "custom_components"
    if not parent.is_dir() or parent.is_symlink():
        raise ValueError("invalid_components_directory")
    base = ledger / version
    # Retain the old layout solely so old receipts can still be reconciled.
    transfer = root / ".venta-release-transfer" if version in PATCH_TRANSFER_VERSIONS else parent
    if transfer.is_symlink() or (transfer.exists() and not transfer.is_dir()):
        raise ValueError("unsafe_release_transfer_directory")
    return {
        "live": parent / DOMAIN,
        "staged": transfer / (".venta-staged-" + version),
        "displaced": transfer / (".venta-previous-" + version),
        "base": base,
        "previous": base / "previous",
        "guard": base / "guard",
        "meta": base / "receipt.json",
    }


def private_write(p: Path, contents: bytes) -> None:
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with p.open("xb") as stream:
        stream.write(contents)
        stream.flush()
        os.fsync(stream.fileno())
    p.chmod(0o600)


def receipt(p: Path) -> dict:
    if p.is_symlink() or not p.is_file():
        raise ValueError("release_receipt_missing")
    meta = json.loads(safe_regular(p, 16384))
    if meta.get("version") != NEW or meta.get("old_version") != EXPECTED_OLD:
        raise ValueError("invalid_release_receipt")
    return meta


def save_receipt(path: Path, meta: dict) -> None:
    if path.is_symlink():
        raise ValueError("release_receipt_symlink")
    tmp = path.with_name(path.name + ".next")
    if tmp.exists():
        raise ValueError("unresolved_receipt_update")
    private_write(tmp, (json.dumps(meta, sort_keys=True) + "\n").encode())
    os.replace(tmp, path)


def reject_duplicate_manifests(parent: Path, *, allowed: Path | None = None) -> None:
    for folder in parent.iterdir():
        if folder.name == DOMAIN or folder == allowed:
            continue
        manifest = folder / "manifest.json"
        if not folder.is_dir() or not manifest.is_file():
            continue
        try:
            candidate = json.loads(safe_regular(manifest, 32768))
        except (ValueError, OSError):
            continue
        if isinstance(candidate, dict) and candidate.get("domain") == DOMAIN:
            raise ValueError("duplicate_venta_manifest_in_homeassistant_scan")


def prepare_patch_transfer(root: Path, p: dict[str, Path]) -> None:
    parent = p["live"].parent
    transfer = p["staged"].parent
    if transfer.parent != root or transfer.name != ".venta-release-transfer":
        raise ValueError("incorrect_release_transfer_location")
    transfer.mkdir(mode=0o700, exist_ok=True)
    if transfer.is_symlink() or transfer.stat().st_mode & 0o077:
        raise ValueError("insecure_release_transfer_permissions")
    if transfer.stat().st_dev != parent.stat().st_dev:
        raise ValueError("release_transfer_requires_atomic_same_device")
    legacy = parent / ".venta-previous-1.2.0"
    reject_duplicate_manifests(parent, allowed=legacy)
    if legacy.exists() or legacy.is_symlink():
        safe_directory_tree(legacy)
        saved = transfer / "legacy-1.2.0.backup"
        if manifest_version(legacy / "manifest.json") != "1.0.4":
            raise ValueError("unknown_legacy_venta_backup")
        if saved.exists() or saved.is_symlink():
            raise ValueError("legacy_venta_backup_already_preserved")
        os.replace(legacy, saved)
    reject_duplicate_manifests(parent)


def stage(source: Path, root: Path, ledger: Path, scratch: Path) -> dict:
    p = paths(root, ledger, NEW)
    if any(p[key].exists() for key in ("base", "staged", "displaced")):
        raise ValueError("existing_release_attempt_requires_reconciliation")
    bridge, backup = verify_baseline(source, root, scratch)
    safe_directory_tree(p["live"])
    entries_rel = ".storage/core.config_entries"
    captured_entries = safe_regular(root / entries_rel)
    previous_tree = component_fingerprint(p["live"])
    if NEW in PATCH_TRANSFER_VERSIONS:
        check_homekit_yaml_boot_baseline(captured_entries)
        prepare_patch_transfer(root, p)
    ledger.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ledger.is_symlink() or ledger.stat().st_mode & 0o077:
        raise ValueError("insecure_release_ledger_permissions")
    p["base"].mkdir(mode=0o700)
    p["guard"].mkdir(mode=0o700)
    try:
        shutil.copytree(p["live"], p["previous"], symlinks=False)
        require_fingerprint(p["previous"], previous_tree, "previous_component_copy_mismatch")
        p["staged"].mkdir(mode=0o755)
        for src, rel in component_files(source):
            # Source paths are public repo-relative, always component files.
            dest = root / rel
            new = p["staged"] / dest.relative_to(p["live"])
            new.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            new.write_bytes(src.read_bytes())
            new.chmod(0o644)
        if manifest_version(p["staged"] / "manifest.json") != NEW:
            raise ValueError("staged_component_version_mismatch")
        originals = {}
        for rel in required_paths(bridge):
            target = root / rel
            blob = captured_entries if rel == entries_rel else safe_regular(target)
            originals[rel] = sha(blob)
            private_write(p["guard"] / rel, blob)
        meta = {
            "version": NEW, "old_version": EXPECTED_OLD,
            "status": "STAGED", "originals": originals,
            "existing_manifest": sha(safe_regular(p["live"] / "manifest.json")),
            "bridge_id": bridge, "native_backup_basename": backup.name,
            "previous_tree": previous_tree,
            "candidate_tree": component_fingerprint(p["staged"]),
        }
        private_write(p["meta"], (json.dumps(meta, sort_keys=True) + "\n").encode())
        return {"stage": "READY", "version": NEW}
    except BaseException:
        # Do not delete state on error: forensic recovery remains possible.
        raise


def install(root: Path, ledger: Path) -> dict:
    p = paths(root, ledger, NEW)
    meta = receipt(p["meta"])
    if (meta["status"] != "STAGED" or p["displaced"].exists()
        or manifest_version(p["live"] / "manifest.json") != EXPECTED_OLD
        or sha(safe_regular(p["live"] / "manifest.json")) != meta["existing_manifest"]
        or manifest_version(p["staged"] / "manifest.json") != NEW):
        raise ValueError("install_stage_changed_or_incomplete")
    validate_live_code(p["live"], EXPECTED_OLD_INIT_SHA256)
    if NEW in PATCH_TRANSFER_VERSIONS:
        reject_duplicate_manifests(p["live"].parent)
        # Check the whole protected baseline before taking either live rename.
        # A drift already present here is not caused by the candidate, and a
        # pre-install rollback must not overwrite that live change.
        for rel in required_paths(meta["bridge_id"]):
            expected = safe_regular(p["guard"] / rel)
            if sha(expected) != meta["originals"].get(rel):
                raise ValueError("private_release_guard_corrupt")
            try:
                live = safe_regular(root / rel)
            except (OSError, ValueError):
                category = protected_identity_problem(expected, None, rel)
                prefix = "" if category.startswith("protected_") else "protected_"
                raise ValueError(f"{prefix}{category}_changed_since_stage") from None
            if rel == ".storage/core.config_entries":
                check_homekit_yaml_boot_baseline(live)
            if not protected_identity_matches(
                expected, live, rel,
                topology_stable=homekit_topology_stable(p["guard"], root, rel),
            ):
                category = protected_identity_problem(expected, live, rel)
                prefix = "" if category.startswith("protected_") else "protected_"
                raise ValueError(f"{prefix}{category}_changed_since_stage")
    require_fingerprint(p["live"], meta.get("previous_tree"), "live_component_changed_since_stage")
    require_fingerprint(p["staged"], meta.get("candidate_tree"), "staged_component_changed_since_stage")
    os.replace(p["live"], p["displaced"])
    os.replace(p["staged"], p["live"])
    meta["status"] = "INSTALLED_NEEDS_RESTART"
    save_receipt(p["meta"], meta)
    return {"stage": "INSTALLED_NEEDS_RESTART", "version": NEW}


PROTECTED_ENTRY_DOMAINS = frozenset({
    "homekit", "localtuya", "yandex_smart_home", DOMAIN,
})


def homekit_topology_stable(expected_root: Path, live_root: Path, rel: str) -> bool:
    """True when the bridge keeps its exact AID/IID identity for this file.

    HomeKit's `accessories_hash` is an order-sensitive fingerprint that it
    recomputes on boot and advertises through `config_version`. A plain
    restart of unchanged code reproduces a new hash on this installation, so
    the hash alone cannot separate a candidate regression from boot churn.
    The AID and IID maps are the stable identity: adding, removing or
    re-identifying an accessory changes them, and then drift stays fatal.
    """
    if not (rel.startswith(".storage/homekit.") and rel.endswith(".state")):
        return False
    base = rel[: -len(".state")]
    for suffix in (".aids", ".iids"):
        try:
            expected = expected_root / (base + suffix)
            live = live_root / (base + suffix)
            if sha(safe_regular(expected)) != sha(safe_regular(live)):
                return False
        except (OSError, ValueError):
            return False
    return True


def homekit_hash_churn(before: bytes, after: bytes, rel: str) -> bool:
    """Report an order-only hash change without exposing hash values."""
    if not (rel.startswith(".storage/homekit.") and rel.endswith(".state")):
        return False
    try:
        old, new = json.loads(before), json.loads(after)
    except (TypeError, ValueError):
        return False
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    ignored = {"config_version", "accessories_hash"}
    return (old.get("accessories_hash") != new.get("accessories_hash")
            and {k: v for k, v in old.items() if k not in ignored}
            == {k: v for k, v in new.items() if k not in ignored})


def protected_identity_matches(
    before: bytes, after: bytes, rel: str, *, topology_stable: bool = False,
) -> bool:
    """Preserve pairing and device bindings, not unrelated HA runtime writes.

    HomeKit may increment its configuration revision after boot while keeping
    its keys, paired clients, AIDs and IIDs identical. With unchanged AID/IID
    maps it may also recompute an order-sensitive accessories hash; that is
    layout churn, not a pairing change. HA also writes other integrations'
    config-entry metadata asynchronously. None of these may induce an
    unnecessary appliance/service rollback.
    """
    if before == after:
        return True
    if rel.endswith(".state") and rel.startswith(".storage/homekit."):
        try:
            old, new = json.loads(before), json.loads(after)
            if not isinstance(old, dict) or not isinstance(new, dict):
                return False
            a, b = old.get("config_version"), new.get("config_version")
            if (type(a) is not int or type(b) is not int or b < a):
                return False
            ignored = {"config_version"}
            if topology_stable:
                ignored.add("accessories_hash")
            old = {k: v for k, v in old.items() if k not in ignored}
            new = {k: v for k, v in new.items() if k not in ignored}
            return old == new
        except (TypeError, ValueError):
            return False
    if rel == ".storage/core.config_entries":
        try:
            old, new = json.loads(before), json.loads(after)
            if not isinstance(old, dict) or not isinstance(new, dict):
                return False
            if set(old) != set(new) or any(
                old[k] != new[k] for k in old if k != "data"
            ):
                return False
            oa, na = old["data"], new["data"]
            if (not isinstance(oa, dict) or not isinstance(na, dict)
                or set(oa) != set(na) or any(
                    oa[k] != na[k] for k in oa if k != "entries"
                )):
                return False

            def protected(entries: object) -> dict[str, dict]:
                if not isinstance(entries, list):
                    raise ValueError("invalid_entries")
                records: dict[str, dict] = {}
                ids: set[str] = set()
                for row in entries:
                    if not isinstance(row, dict):
                        raise ValueError("invalid_entry")
                    ident = row.get("entry_id")
                    if not isinstance(ident, str) or not ident or ident in ids:
                        raise ValueError("duplicate_or_missing_entry_id")
                    ids.add(ident)
                    if row.get("domain") in PROTECTED_ENTRY_DOMAINS:
                        records[ident] = row
                return records

            return protected(oa["entries"]) == protected(na["entries"])
        except (TypeError, ValueError, KeyError):
            return False
    return False


def protected_identity_problem(before: bytes, after: bytes | None, rel: str) -> str:
    """Classify a failed guard without returning the path, digest or protected data."""
    if rel == ".storage/core.config_entries":
        category = "protected_config_entries"
    elif rel == "configuration.yaml":
        category = "configuration_yaml"
    elif rel.startswith(".storage/homekit."):
        if rel.endswith(".aids"):
            category = "homekit_aids"
        elif rel.endswith(".iids"):
            category = "homekit_iids"
        elif rel.endswith(".state"):
            category = "homekit_state"
        else:
            category = "protected_homekit_file"
    else:
        category = "protected_component_file"
    if after is None:
        return category + "_unreadable"
    if category != "homekit_state":
        return category
    try:
        old, new = json.loads(before), json.loads(after)
        if not isinstance(old, dict) or not isinstance(new, dict):
            return "homekit_state_invalid"
        keys = set(old) | set(new)
        changed = {key for key in keys if key not in old or key not in new or old[key] != new[key]}
        if changed - {"config_version", "accessories_hash"}:
            return "homekit_pairing_or_settings"
        a, b = old.get("config_version"), new.get("config_version")
        if type(a) is not int or type(b) is not int or b < a:
            return "homekit_config_revision"
        if "accessories_hash" in changed:
            return "homekit_accessories_hash"
    except (TypeError, ValueError):
        return "homekit_state_invalid"
    return "homekit_state_unclassified"


# HomeKit's late startup work can wait up to 240 seconds after HA has
# started. Docker's first healthy result does not imply stable HAP state.
VERIFY_STABILITY_SECONDS = 270
VERIFY_POLL_SECONDS = 3


def record_first_identity_drift(parent: Path, category: str) -> None:
    """Persist only the first redacted failure, before rollback can change it."""
    path = parent / "first_identity_drift"
    try:
        # Keep diagnostic failures separate from the primary guard and receipt.
        fd, name = tempfile.mkstemp(prefix=".identity-drift-", dir=parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write((category + "\n").encode("ascii"))
                stream.flush()
                os.fsync(stream.fileno())
            os.link(name, path)  # Atomic, never replace an earlier observation.
        finally:
            os.unlink(name)
    except OSError:
        pass  # The guard still fails with its original reason.


def verify(root: Path, ledger: Path, *, check_health: bool = True) -> dict:
    p = paths(root, ledger, NEW)
    meta = receipt(p["meta"])
    if meta["status"] not in ("INSTALLED_NEEDS_RESTART", "VERIFIED"):
        raise ValueError("candidate_not_installed")

    order_churn: set[str] = set()

    def check_identity() -> None:
        if NEW in ("1.3.12", "1.3.13", "1.3.14", "1.3.15", "1.3.16"):
            try:
                bridge = select_bridge(root)
            except (ValueError, KeyError, TypeError, AttributeError, OSError):
                raise ValueError("IDENTITY_DRIFT_existing_homekit_bridge") from None
            if bridge != meta.get("bridge_id"):
                raise ValueError("IDENTITY_DRIFT_existing_homekit_bridge")
        if manifest_version(p["live"] / "manifest.json") != NEW:
            raise ValueError("candidate_not_installed")
        require_fingerprint(p["live"], meta.get("candidate_tree"), "installed_component_fingerprint_mismatch")
        for rel, original_sha in meta["originals"].items():
            if rel == f"custom_components/{DOMAIN}/manifest.json":
                continue  # The only intentionally replaced integration file.
            original = safe_regular(p["guard"] / rel)
            if sha(original) != original_sha:
                raise ValueError("private_release_guard_corrupt")
            try:
                current = safe_regular(root / rel)
            except (OSError, ValueError):
                category = protected_identity_problem(original, None, rel)
                record_first_identity_drift(p["base"], category)
                raise ValueError(f"IDENTITY_DRIFT_{category}") from None
            if not protected_identity_matches(
                original, current, rel,
                topology_stable=homekit_topology_stable(p["guard"], root, rel),
            ):
                category = protected_identity_problem(original, current, rel)
                record_first_identity_drift(p["base"], category)
                raise ValueError(f"IDENTITY_DRIFT_{category}")
            if homekit_hash_churn(original, current, rel):
                order_churn.add(rel)

    check_identity()  # Fail closed even if HA is not healthy yet.
    if check_health and not healthy():
        raise RuntimeError("HEALTH_PENDING")
    if check_health:
        deadline = time.monotonic() + VERIFY_STABILITY_SECONDS
        while True:
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(VERIFY_POLL_SECONDS, remaining))
            if not healthy():
                raise RuntimeError("HEALTH_PENDING")
            check_identity()
            if time.monotonic() >= deadline:
                break

    meta["status"] = "VERIFIED"
    if order_churn:
        # Non-secret evidence: the bridge kept its AID/IID identity while
        # HomeKit recomputed the order-sensitive accessories hash.
        meta["layout_churn_observed"] = True
    save_receipt(p["meta"], meta)
    return {"status": "PRODUCTION_VERIFY_PASS", "version": NEW, "identity_stable": True}

def rollback(root: Path, ledger: Path, *, restore_storage: bool = True) -> dict:
    p = paths(root, ledger, NEW)
    meta = receipt(p["meta"])
    if not p["previous"].is_dir() or manifest_version(p["previous"] / "manifest.json") != EXPECTED_OLD:
        raise ValueError("previous_component_missing")
    require_fingerprint(p["previous"], meta.get("previous_tree"), "private_rollback_component_corrupt")
    if p["displaced"].is_dir():
        require_fingerprint(p["displaced"], meta.get("previous_tree"), "displaced_rollback_component_corrupt")
    candidate_active = (
        p["live"].is_dir()
        and manifest_version(p["live"] / "manifest.json") == NEW
    )
    quarantined = None
    if candidate_active:
        # The protected ledger can reside on a separate mount. Keep the failed
        # component on the HA config mount and outside HA's component discovery.
        transfer = root / ".venta-release-transfer"
        transfer.mkdir(mode=0o700, exist_ok=True)
        if transfer.is_symlink() or transfer.stat().st_mode & 0o077:
            raise ValueError("insecure_release_transfer_permissions")
        if transfer.stat().st_dev != p["live"].parent.stat().st_dev:
            raise ValueError("release_transfer_requires_atomic_same_device")
        quarantined = transfer / (".venta-failed-" + NEW)
        if quarantined.exists() or quarantined.is_symlink():
            raise ValueError("canary_quarantine_already_exists")
    affected = candidate_active or p["displaced"].is_dir()
    if affected and restore_storage:
        # Validate all snapshots BEFORE stopping the working HA process.
        # A corrupt private guard must not cause a service outage.
        for rel, checksum in meta["originals"].items():
            if sha(safe_regular(p["guard"] / rel)) != checksum:
                raise ValueError("private_rollback_snapshot_corrupt")
        # Only stop Home Assistant if the actual install touched the live
        # component. A failed pre-install must NOT stop HA or rewrite storage.
        inspected = subprocess.run(
            ["/usr/bin/docker", "inspect", "--format", "{{.State.Running}}", "homeassistant"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=12, check=False,
        )
        if inspected.returncode != 0 or inspected.stdout.strip() not in ("true", "false"):
            raise RuntimeError("could_not_verify_homeassistant_state")
        if inspected.stdout.strip() == "true":
            stopped = subprocess.run(
                ["/usr/bin/docker", "stop", "--time", "30", "homeassistant"],
                capture_output=True, timeout=60, check=False,
            )
            if stopped.returncode != 0:
                raise RuntimeError("could_not_stop_homeassistant_for_rollback")
    if quarantined is not None:
        os.replace(p["live"], quarantined)
    if p["displaced"].is_dir():
        os.replace(p["displaced"], p["live"])
    elif not p["live"].exists():
        # Separate immutable copy serves as fallback after crash.
        shutil.copytree(p["previous"], p["live"], symlinks=False)
    if manifest_version(p["live"] / "manifest.json") != EXPECTED_OLD:
        raise ValueError("previous_component_restore_failed")
    if affected and restore_storage:
        repaired_categories = set()
        for rel, checksum in meta["originals"].items():
            blob = safe_regular(p["guard"] / rel)
            if sha(blob) != checksum:
                raise ValueError("private_rollback_snapshot_corrupt")
            dest = root / rel
            preserve_if_unchanged = rel == ".storage/core.config_entries" or (
                rel.startswith(".storage/homekit.") and rel.endswith(".state")
            )
            if preserve_if_unchanged:
                # Keep the original strict read checks for protected storage.
                if dest.is_symlink():
                    raise ValueError("unsafe_live_storage_symlink")
                current = safe_regular(dest) if dest.is_file() else None
            else:
                # Classify may fail to read a file the rollback always replaces.
                # The supplemental diagnostic cannot block the original restore.
                try:
                    current = safe_regular(dest) if dest.is_file() and not dest.is_symlink() else None
                except (OSError, ValueError):
                    current = None
            unchanged = current is not None and protected_identity_matches(
                blob, current, rel,
                topology_stable=homekit_topology_stable(p["guard"], root, rel),
            )
            if not unchanged and rel != f"custom_components/{DOMAIN}/manifest.json":
                repaired_categories.add(protected_identity_problem(blob, current, rel))
            if unchanged and preserve_if_unchanged:
                continue
            temp = dest.with_name(dest.name + ".venta-restore")
            if temp.exists() or temp.is_symlink():
                raise ValueError("unresolved_rollback_temporary_file")
            private_write(temp, blob)
            os.replace(temp, dest)
        meta["rollback_drift_categories"] = sorted(repaired_categories)
    meta["status"] = "ROLLED_BACK"
    save_receipt(p["meta"], meta)
    return {"status": "ROLLBACK_FILES_RESTORED", "version": EXPECTED_OLD}


def ensure_started() -> dict:
    inspected = subprocess.run(
        ["/usr/bin/docker", "inspect", "--format", "{{.State.Running}}", "homeassistant"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        timeout=12, check=False,
    )
    if inspected.returncode != 0:
        raise RuntimeError("ha_container_missing")
    if inspected.stdout.strip() == "false":
        launched = subprocess.run(
            ["/usr/bin/docker", "start", "homeassistant"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=60, check=False,
        )
        if launched.returncode != 0:
            raise RuntimeError("rollback_homeassistant_start_failed")
    return {"status": "HOMEASSISTANT_STARTED_OR_ALREADY_RUNNING"}


def verify_rollback(root: Path, ledger: Path, *, check_health: bool = True) -> dict:
    p = paths(root, ledger, NEW)
    meta = receipt(p["meta"])
    if meta["status"] != "ROLLED_BACK" or manifest_version(p["live"] / "manifest.json") != EXPECTED_OLD:
        raise ValueError("rollback_component_not_restored")
    require_fingerprint(p["live"], meta.get("previous_tree"), "rollback_component_fingerprint_mismatch")
    for rel, checksum in meta["originals"].items():
        original = safe_regular(p["guard"] / rel)
        if sha(original) != checksum:
            raise ValueError("private_rollback_snapshot_corrupt")
        if not protected_identity_matches(
            original, safe_regular(root / rel), rel,
            topology_stable=homekit_topology_stable(p["guard"], root, rel),
        ):
            raise ValueError("rollback_snapshot_not_restored")
    if check_health and not healthy():
        raise RuntimeError("ROLLBACK_HEALTH_PENDING")
    return {
        "status": "ROLLBACK_VERIFIED",
        "version": EXPECTED_OLD,
        "identity_witness": rollback_identity_witness(p["base"], meta),
    }


_IDENTITY_WITNESS_CATEGORIES = frozenset(
    ("configuration_yaml", "protected_config_entries", "homekit_aids", "homekit_iids",
     "homekit_state", "protected_homekit_file", "protected_component_file")
)
_IDENTITY_WITNESS_CATEGORIES = (
    _IDENTITY_WITNESS_CATEGORIES
    | frozenset(category + "_unreadable" for category in _IDENTITY_WITNESS_CATEGORIES)
    | frozenset(("homekit_state_invalid", "homekit_pairing_or_settings",
                 "homekit_config_revision", "homekit_accessories_hash",
                 "homekit_state_unclassified"))
)


def rollback_identity_witness(base: Path, meta: dict) -> dict:
    """Export classifications only; missing evidence never changes rollback status."""
    try:
        first = safe_regular(base / "first_identity_drift", max_size=128).decode("ascii").strip()
    except (OSError, ValueError):
        first = None
    return sanitized_identity_witness({
        "first_rejection": first, "before_restore": meta.get("rollback_drift_categories"),
    })


def sanitized_identity_witness(data: object) -> dict:
    first = data.get("first_rejection") if isinstance(data, dict) else None
    found = data.get("before_restore") if isinstance(data, dict) else None
    return {
        "first_rejection": (
            first if isinstance(first, str) and first in _IDENTITY_WITNESS_CATEGORIES else None
        ),
        "before_restore": (
            sorted(set(found))
            if isinstance(found, list) and len(found) <= len(_IDENTITY_WITNESS_CATEGORIES)
            and all(isinstance(item, str) and item in _IDENTITY_WITNESS_CATEGORIES for item in found)
            else None
        ),
    }


def deployment_failure_report(failure: Exception, rollback_result: object) -> dict:
    """Build a public runner result only from the verified rollback of this profile."""
    reason = str(failure)
    if reason.startswith("IDENTITY_DRIFT_") and reason[len("IDENTITY_DRIFT_"):] in _IDENTITY_WITNESS_CATEGORIES:
        failed_stage = reason
    elif reason in {"HEALTH_PENDING", "candidate_not_installed", "installed_component_fingerprint_mismatch",
                    "private_release_guard_corrupt", "missing_production_verify"}:
        failed_stage = reason
    elif isinstance(failure, OSError) and type(failure.errno) is int and 1 <= failure.errno <= 4095:
        failed_stage = f"OSError_errno_{failure.errno}"
    else:
        failed_stage = "RELEASE_GATE_FAILED"
    verified = (
        isinstance(rollback_result, dict)
        and rollback_result.get("status") == "ROLLBACK_VERIFIED"
        and rollback_result.get("version") == EXPECTED_OLD
    )
    result = {
        "status": "ROLLED_BACK" if verified else "ROLLBACK_FAILED",
        "rollback_verified": verified,
        "failed_stage": failed_stage,
    }
    if verified:
        result["identity_witness"] = sanitized_identity_witness(rollback_result.get("identity_witness"))
    return result


def main() -> int:
    global EXPECTED_OLD, NEW, EXPECTED_OLD_INIT_SHA256, EXPECTED_BACKUP_ID, EXPECTED_OLD_TREE_SHA256
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", required=True, choices=(
        "preflight", "stage", "install", "verify", "rollback", "ensure-start", "verify-rollback"
    ))
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--version", required=True)
    parser.add_argument("--profile", choices=RELEASE_PROFILES, default="legacy")
    parser.add_argument("--backup-id")
    args = parser.parse_args()
    EXPECTED_OLD, NEW, EXPECTED_OLD_INIT_SHA256 = RELEASE_PROFILES[args.profile]
    EXPECTED_BACKUP_ID = args.backup_id
    EXPECTED_OLD_TREE_SHA256 = EXPECTED_OLD_TREES.get(args.profile)
    if args.profile != "legacy" and args.phase in ("preflight", "stage") and not args.backup_id:
        raise SystemExit("fresh_native_backup_id_required")
    if args.version != NEW:
        raise SystemExit("wrong_release_version")
    if os.geteuid() != 0:
        raise SystemExit("release_transaction_requires_root")
    root, ledger, scratch = DEFAULT_CONFIG, DEFAULT_LEDGER, DEFAULT_SCRATCH
    try:
        if args.phase == "preflight":
            bridge, backup = verify_baseline(args.source, root, scratch)
            result = {"status": "PREFLIGHT_PASS", "version": NEW, "backup_verified": True}
        elif args.phase == "stage":
            result = stage(args.source, root, ledger, scratch)
        elif args.phase == "install":
            result = install(root, ledger)
        elif args.phase == "verify":
            result = verify(root, ledger)
        elif args.phase == "rollback":
            result = rollback(root, ledger)
        elif args.phase == "ensure-start":
            result = ensure_started()
        else:
            result = verify_rollback(root, ledger)
    except (ValueError, RuntimeError, OSError) as exc:
        # Only fixed class identifiers are printed; no secrets, entity IDs or paths.
        tag = str(exc)
        safe = tag if re.fullmatch(r"[A-Z_a-z0-9]+", tag) else "RELEASE_GATE_FAILED"
        print(json.dumps({"status": "FAILED", "reason": safe}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
