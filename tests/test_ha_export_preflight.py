"""Offline Venta export checks do not authorize a live cutover."""
import json
import unittest

from scripts.ha_export_preflight import check_exports

OLD = "humidifier.old_venta"
NEW = "humidifier.native_venta"


def row(domain, entry_id, *entities, **extra):
    return {"domain": domain, "entry_id": entry_id, "entities": list(entities), **extra}


def baseline():
    return [
        row("homekit", "hk", OLD, "light.private_name"),
        row("yandex_smart_home", "alice", OLD, "switch.other"),
    ]


def check(rows):
    return check_exports(rows, legacy=OLD, native=NEW, homekit="hk", alice="alice")


class ExportPreflightTests(unittest.TestCase):
    def test_existing_exports_preserve_names_without_approving_cutover(self):
        rows = baseline()
        before = json.dumps(rows)
        report = check(rows)
        self.assertEqual(report["baseline"], {"homekit": "legacy", "alice": "legacy"})
        self.assertEqual(report["status"], "requires_identity_verification")
        self.assertEqual(json.dumps(rows), before)
        for value in (OLD, NEW, "light.private_name"):
            self.assertNotIn(value, json.dumps(report))

    def test_duplicate_exports_are_blocked(self):
        rows = baseline()
        rows[1]["entities"].append(NEW)
        self.assertEqual(check(rows)["status"], "blocked")
        self.assertIn("duplicate_venta_export", check(rows)["reasons"])
        rows = baseline() + [row("homekit", "second_hk", NEW)]
        self.assertIn("unexpected_venta_export", check(rows)["reasons"])

    def test_unobservable_yaml_bridge_cannot_look_empty(self):
        rows = baseline() + [row("homekit", "yaml", error="private parser error")]
        report = check(rows)
        self.assertIn("unverified_export_entry", report["reasons"])
        self.assertNotIn("private parser error", json.dumps(report))

    def test_missing_and_unclassified_inputs_fail_closed(self):
        self.assertIn("missing_target", check(baseline()[:1])["reasons"])
        self.assertIn("invalid_export_inventory", check([{"domain": "homekit"}])["reasons"])
        self.assertIn("invalid_export_inventory", check(None)["reasons"])
        self.assertIn("invalid_export_inventory", check(baseline() + baseline())["reasons"])

    def test_native_export_is_not_an_identity_proof(self):
        rows = [row("homekit", "hk", NEW), row("yandex_smart_home", "alice", NEW)]
        report = check(rows)
        self.assertEqual(report["baseline"], {"homekit": "native", "alice": "native"})
        self.assertEqual(report["status"], "requires_identity_verification")

    def test_baseline_missing_venta_fails_closed(self):
        rows = [row("homekit", "hk", "switch.some_other"), baseline()[1]]
        self.assertIn("missing_venta_export", check(rows)["reasons"])
