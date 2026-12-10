"""Fail-closed check of a sanitized live Home Assistant inventory for P06.3.

Consumes the read-only `ha_inventory` shape (rows + exports). It never reads HA
files, calls services or changes a device. A PASS proves only the supplied
registry snapshot: one native Venta device with the documented platform split,
the unchanged LocalTuya source, disabled reset buttons and no native export.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

NATIVE_DOMAIN = "venta_homekit_native"
SOURCE_DOMAIN = "localtuya"
NATIVE_PLATFORMS = {
    "button": 3, "humidifier": 1, "light": 1, "number": 2,
    "select": 3, "sensor": 7, "switch": 2,
}
SOURCE_PLATFORMS = {
    "button": 3, "humidifier": 1, "number": 2,
    "select": 3, "sensor": 7, "switch": 2,
}
EXPORT_DOMAINS = {"homekit", "yandex_smart_home"}
MAX_BYTES = 2 * 1024 * 1024


class ParityError(ValueError):
    """Fixed privacy-safe reason code."""


def _rows(inventory):
    if not isinstance(inventory, dict) or inventory.get("truncated") is not False:
        raise ParityError("inventory_incomplete")
    rows = inventory.get("rows")
    total = inventory.get("total")
    if (not isinstance(rows, list) or type(total) is not int
            or total != len(rows) or not 1 <= total <= 500
            or not all(isinstance(row, dict) for row in rows)):
        raise ParityError("inventory_incomplete")
    return rows


def _platform_counts(rows, expected, reason):
    counts = {}
    for row in rows:
        platform = row.get("entity_id", "").split(".", 1)[0]
        counts[platform] = counts.get(platform, 0) + 1
    if counts != expected:
        raise ParityError(reason)
    return counts


def _single_device(rows, reason):
    devices = {row.get("device_id") for row in rows}
    if len(devices) != 1 or not next(iter(devices)):
        raise ParityError(reason)
    return next(iter(devices))


def check_registry(inventory):
    """Validate only this snapshot; never infer an unlisted device or export."""
    rows = _rows(inventory)
    native = [row for row in rows if row.get("integration") == NATIVE_DOMAIN]
    source = [row for row in rows if row.get("integration") == SOURCE_DOMAIN]
    if len(native) != sum(NATIVE_PLATFORMS.values()):
        raise ParityError("native_entity_count")
    if len(source) != sum(SOURCE_PLATFORMS.values()):
        raise ParityError("source_entity_count")
    native_device = _single_device(native, "native_device_ambiguous")
    source_device = _single_device(source, "source_device_ambiguous")
    if native_device == source_device:
        raise ParityError("native_device_not_distinct")
    _platform_counts(native, NATIVE_PLATFORMS, "native_platform_split")
    _platform_counts(source, SOURCE_PLATFORMS, "source_platform_split")

    resets = [row for row in native
              if str(row.get("entity_id", "")).startswith("button.")]
    if len(resets) != 3:
        raise ParityError("native_reset_set_changed")
    if any(row.get("disabled") is not True for row in resets):
        raise ParityError("native_reset_not_disabled")
    if sum(1 for row in native if row.get("disabled") is True) != 3:
        raise ParityError("native_disabled_entity_changed")

    exports = inventory.get("exports")
    if not isinstance(exports, list):
        raise ParityError("export_inventory_incomplete")
    native_ids = {row.get("entity_id") for row in native}
    source_humidifier = next(
        (row.get("entity_id") for row in source
         if str(row.get("entity_id", "")).startswith("humidifier.")),
        None,
    )
    if not source_humidifier:
        raise ParityError("source_humidifier_missing")
    exported_domains = set()
    for entry in exports:
        if not isinstance(entry, dict) or not isinstance(entry.get("entities"), list):
            raise ParityError("export_inventory_incomplete")
        entities = set(entry["entities"])
        if entities & native_ids:
            raise ParityError("native_entity_exported")
        if source_humidifier in entities:
            domain = entry.get("domain")
            if domain in EXPORT_DOMAINS:
                exported_domains.add(domain)
    if exported_domains != EXPORT_DOMAINS:
        raise ParityError("legacy_export_changed")

    return {
        "status": "PASS",
        "native_entities": len(native),
        "native_platforms": len(NATIVE_PLATFORMS),
        "source_entities": len(source),
        "disabled_resets": len(resets),
        "native_exports": 0,
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", required=True, help="sanitized ha_inventory JSON")
    args = parser.parse_args(argv)
    path = Path(args.inventory)
    try:
        if path.stat().st_size > MAX_BYTES:
            raise ParityError("inventory_too_large")
        value = json.loads(path.read_text(encoding="utf-8"))
        result = check_registry(value)
    except (OSError, ValueError, ParityError) as error:
        result = {"status": "BLOCKED", "reason": str(error) or "inventory_invalid"}
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
