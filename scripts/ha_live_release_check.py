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


def main(version: str, rolled_back: str) -> int:
    report = {}
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    report["installed_version"] = manifest.get("version")
    receipt = json.loads((LEDGER / version / "receipt.json").read_text())
    report["receipt"] = {
        key: receipt.get(key)
        for key in ("status", "version", "old_version", "layout_churn_observed")
    }
    rollback = json.loads((LEDGER / rolled_back / "receipt.json").read_text())
    report["rollback_receipt"] = {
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
        "receipt": report["receipt"]["status"] == "VERIFIED"
        and report["receipt"]["version"] == version,
        "entries": len(report["config_entries"]) == 1,
        "entities": report["humidifier_present"] and report["entity_count"] >= 19,
        "rollback": report["rollback_receipt"]["status"] == "ROLLED_BACK",
        "http": report["http_status"] == 200,
    }
    report["checks"] = checks
    print(json.dumps(report, sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: ha_live_release_check.py VERSION ROLLED_BACK_VERSION")
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
