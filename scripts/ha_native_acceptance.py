"""Fail-closed offline comparison of sanitized Venta runtime receipts.

Supply independent protected component fingerprints and the same complete MCP
inventory scope before and after the operation. This does not fetch or
authenticate evidence, verify snapshot freshness, or replace HomeKit guards.
Only the verdict, reason or number of native entities goes to stdout.
"""
from __future__ import annotations

import hmac
import json
import re
import sys

DOMAIN = "venta_homekit_native"
MAX_INPUT = 1024 * 1024
FINGERPRINT = re.compile(r"[0-9a-f]{64}")
ENTITY_ID = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


class ReceiptError(ValueError):
    """Fixed privacy-safe reason code."""


def checked_rows(data, key, *, max_rows):
    if not isinstance(data, dict) or data.get("truncated") is not False:
        raise ReceiptError("inventory_incomplete")
    rows = data.get(key)
    total = data.get("total")
    if (not isinstance(rows, list) or type(total) is not int
            or total != len(rows) or not 1 <= total <= max_rows
            or not all(isinstance(row, dict) for row in rows)):
        raise ReceiptError("inventory_incomplete")
    return rows


def runtime_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise ReceiptError("inventory_incomplete")
    entries = snapshot.get("entries")
    config_entries = checked_rows(entries, "entries", max_rows=200)
    if entries.get("read_only") is not True:
        raise ReceiptError("entry_inventory_unverified")
    if len(config_entries) != 1 or config_entries[0].get("domain") != DOMAIN:
        raise ReceiptError("native_entry_ambiguous")
    entry = config_entries[0]
    entry_id = entry.get("entry_id")
    if not isinstance(entry_id, str) or not SAFE_ID.fullmatch(entry_id):
        raise ReceiptError("native_entry_ambiguous")
    if entry.get("state") != "loaded" or entry.get("needs_attention") is not False:
        raise ReceiptError("native_entry_not_loaded")
    rows = checked_rows(snapshot.get("inventory"), "rows", max_rows=500)
    entities = {}
    seen = set()
    for row in rows:
        entity_id = row.get("entity_id")
        if not isinstance(entity_id, str) or len(entity_id) > 160 or not ENTITY_ID.fullmatch(entity_id):
            raise ReceiptError("native_registry_ambiguous")
        if entity_id in seen:
            raise ReceiptError("native_registry_ambiguous")
        seen.add(entity_id)
        if row.get("integration") != DOMAIN:
            continue
        device = row.get("device_id")
        disabled = row.get("disabled")
        if not isinstance(device, str) or not SAFE_ID.fullmatch(device) or type(disabled) is not bool:
            raise ReceiptError("native_registry_ambiguous")
        entities[entity_id] = (device, disabled)
    if (len({device for device, _ in entities.values()}) != 1
            or sum(entity.startswith("humidifier.") and not disabled
                   for entity, (_, disabled) in entities.items()) != 1):
        raise ReceiptError("native_registry_ambiguous")
    return entry_id, entities


def check(before, after, expected_fingerprint, observed_fingerprint):
    try:
        if (not isinstance(expected_fingerprint, str) or not FINGERPRINT.fullmatch(expected_fingerprint)
                or not isinstance(observed_fingerprint, str) or not FINGERPRINT.fullmatch(observed_fingerprint)
                or not hmac.compare_digest(expected_fingerprint, observed_fingerprint)):
            raise ReceiptError("component_fingerprint_unverified")
        previous_entry, previous_entities = runtime_snapshot(before)
        current_entry, current_entities = runtime_snapshot(after)
        if previous_entry != current_entry:
            raise ReceiptError("native_entry_changed")
        if previous_entities != current_entities:
            raise ReceiptError("native_registry_changed")
        return {"status": "PASS", "native_entities": len(current_entities)}
    except ReceiptError as exc:
        return {"status": "HOLD", "reason": str(exc)}


def main():
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError
        result = check(data.get("before"), data.get("after"), data.get("expected_fingerprint"),
                       data.get("observed_fingerprint"))
    except (OSError, ValueError, RecursionError):
        result = {"status": "HOLD", "reason": "invalid_receipt"}
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
