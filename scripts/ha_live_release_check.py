"""Read-only proof that a released component is installed and loaded on live HA.

Checks the installed manifest, the release receipt, the Home Assistant
registries and the local HTTP endpoint. Prints one JSON line; never writes,
never calls a service.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path("/opt/homeassistant/config")
COMPONENT = ROOT / "custom_components" / "venta_homekit_native"
LEDGER = Path("/var/lib/venta-aw730-releases")
DOMAIN = "venta_homekit_native"
ENTITY = "humidifier.venta_aw730"
FILES = (".storage/core.config_entries", ".storage/core.entity_registry")


def _read_receipt(version: str) -> dict | None:
    """Receipts live in a root-only ledger; absence is not a live-HA failure."""
    try:
        return json.loads((LEDGER / version / "receipt.json").read_text())
    except (OSError, ValueError):
        return None


def main(version: str, rolled_back: str | None = None) -> int:
    report = {}
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    report["installed_version"] = manifest.get("version")
    receipt = _read_receipt(version)
    report["receipt"] = None if receipt is None else {
        key: receipt.get(key)
        for key in ("status", "version", "old_version", "layout_churn_observed")
    }
    rollback = _read_receipt(rolled_back) if rolled_back else None
    report["rollback_receipt"] = None if rollback is None else {
        key: rollback.get(key) for key in ("status", "version", "old_version")
    }
    entries = json.loads((ROOT / FILES[0]).read_text())["data"]["entries"]
    report["config_entries"] = sorted(
        entry["entry_id"] for entry in entries if entry.get("domain") == DOMAIN
    )
    registry = json.loads((ROOT / FILES[1]).read_text())["data"]["entities"]
    owned = sorted(
        item["entity_id"] for item in registry if item.get("platform") == DOMAIN
    )
    report["entity_count"] = len(owned)
    report["humidifier_present"] = ENTITY in owned
    try:
        with urllib.request.urlopen("http://127.0.0.1:8123/", timeout=10) as response:
            report["http_status"] = response.status
    except OSError as exc:
        report["http_status"] = type(exc).__name__
    checks = {
        "version": report["installed_version"] == version,
        "entries": len(report["config_entries"]) == 1,
        "entities": report["humidifier_present"] and report["entity_count"] >= 19,
        "http": report["http_status"] == 200,
    }
    if report["receipt"] is not None:
        checks["receipt"] = (
            report["receipt"]["status"] == "VERIFIED"
            and report["receipt"]["version"] == version
        )
    if report["rollback_receipt"] is not None:
        checks["rollback"] = report["rollback_receipt"]["status"] == "ROLLED_BACK"
    report["checks"] = checks
    print(json.dumps(report, sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: ha_live_release_check.py VERSION [ROLLED_BACK_VERSION]")
    raise SystemExit(main(*sys.argv[1:]))
