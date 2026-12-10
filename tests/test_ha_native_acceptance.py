"""Runtime receipt checks with sanitized synthetic MCP snapshots."""
import copy
import unittest

from scripts import ha_native_acceptance as native


def fixture():
    entry = {
        "domain": native.DOMAIN, "entry_id": "fixture-entry",
        "state": "loaded", "needs_attention": False,
    }
    rows = [
        {"entity_id": "humidifier.venta", "integration": native.DOMAIN,
         "device_id": "fixture-device", "disabled": False},
        {"entity_id": "button.venta", "integration": native.DOMAIN,
         "device_id": "fixture-device", "disabled": True},
        {"entity_id": "update.venta", "integration": "marketplace",
         "device_id": "fixture-other", "disabled": False},
    ]
    return {
        "entries": {"read_only": True, "truncated": False, "total": 1, "entries": [entry]},
        "inventory": {"truncated": False, "total": len(rows), "rows": rows},
    }


class NativeAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.before = fixture()
        self.after = copy.deepcopy(self.before)
        self.sha = "a" * 64

    def check(self, actual=None):
        return native.check(self.before, self.after, self.sha, self.sha if actual is None else actual)

    def test_exact_native_ids_and_verified_component(self):
        self.after["inventory"]["rows"].reverse()
        self.assertEqual(self.check(), {"status": "PASS", "native_entities": 2})

    def test_hash_alone_is_not_runtime_acceptance(self):
        self.after["entries"]["entries"][0]["state"] = "setup_error"
        self.assertEqual(self.check(), {"status": "HOLD", "reason": "native_entry_not_loaded"})

    def test_truncated_and_missing_inventory_do_not_pass(self):
        self.after["inventory"]["truncated"] = True
        self.assertEqual(self.check()["reason"], "inventory_incomplete")
        self.after = copy.deepcopy(self.before)
        self.after["inventory"]["rows"].pop()
        self.assertEqual(self.check()["reason"], "inventory_incomplete")

    def test_registry_identity_change_is_not_pass(self):
        for index, field, value, reason in (
            (0, "entity_id", "humidifier.other", "native_registry_changed"),
            (1, "disabled", False, "native_registry_changed"),
            (0, "disabled", True, "native_registry_ambiguous"),
            (0, "device_id", "other-device", "native_registry_ambiguous"),
        ):
            with self.subTest(field=field, index=index):
                self.after = copy.deepcopy(self.before)
                self.after["inventory"]["rows"][index][field] = value
                self.assertEqual(self.check()["reason"], reason)

    def test_duplicate_native_entity_holds(self):
        rows = self.after["inventory"]["rows"]
        rows.append(copy.deepcopy(rows[0]))
        self.after["inventory"]["total"] = len(rows)
        self.assertEqual(self.check()["reason"], "native_registry_ambiguous")

    def test_wrong_version_tree_and_wrong_entry_hold_without_echo(self):
        self.assertEqual(self.check("b" * 64), {"status": "HOLD", "reason": "component_fingerprint_unverified"})
        self.after["entries"]["entries"][0]["entry_id"] = "unexpected"
        self.assertEqual(self.check(), {"status": "HOLD", "reason": "native_entry_changed"})


if __name__ == "__main__":
    unittest.main()
