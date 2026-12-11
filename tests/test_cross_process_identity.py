"""Cross-process HAP identity fixture guards; never starts Home Assistant."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import ha_homekit_identity_smoke as identity
from test_diagnostics import diag as layout


def synthetic_first() -> dict:
    return {
        "venta_aid": 2,
        "other_aid": 3,
        "venta_shape": (("svc-fan", "venta-fan-v1", 10, (("char", "fan", 11),)),),
        "other_shape": (("svc-native", None, 12, ()),),
        "allocations": {
            "aids": {"humidifier.venta_ci_fake": 2, "humidifier.another_ci_fake": 3},
            "iids": {"2": {"fan": 10}},
        },
    }


class CrossProcessIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_fingerprint_stable_across_json_roundtrip(self):
        initial = synthetic_first()
        saved = json.loads(json.dumps(initial))
        self.assertEqual(
            identity._identity_fingerprint(initial),
            identity._identity_fingerprint(saved),
        )

    def test_fingerprint_catches_aid_or_iid_drift(self):
        original = synthetic_first()
        expected = identity._identity_fingerprint(original)
        for field, change in (
            ("venta_aid", 8),
            ("other_aid", 8),
            ("venta_shape", (("svc-fan", "venta-fan-v1", 101, ()),)),
        ):
            modified = dict(original, **{field: change})
            with self.subTest(field=field):
                self.assertNotEqual(
                    identity._identity_fingerprint(modified), expected
                )

    def test_valid_synthetic_allocation_snapshot(self):
        first = synthetic_first()
        name = self.root / "identity.json"
        content = {
            "schema": "venta-synthetic-identity/v1",
            "fingerprint": identity._identity_fingerprint(first),
            "allocations": first["allocations"],
        }
        name.write_text(json.dumps(content), encoding="utf-8")
        self.assertEqual(identity._read_synthetic_state(name), content)

    def test_rejects_missing_and_malformed_identity_files(self):
        with self.assertRaises(ValueError):
            identity._read_synthetic_state(self.root / "missing.json")
        for text in ("{}", "[]", "not-json", '{"schema":"invalid"}'):
            file = self.root / "malformed.json"
            file.write_text(text, encoding="utf-8")
            with self.subTest(data=text), self.assertRaises(
                (ValueError, json.JSONDecodeError, TypeError)
            ):
                identity._read_synthetic_state(file)

    def test_rejects_symlink_to_another_file(self):
        source = self.root / "real.json"
        source.write_text("{}", encoding="utf-8")
        alias = self.root / "identity.json"
        alias.symlink_to(source)
        with self.assertRaises(ValueError):
            identity._read_synthetic_state(alias)

    def test_rejects_oversized_synthetic_snapshot(self):
        file = self.root / "huge.json"
        file.write_bytes(b"x" * 262145)
        with self.assertRaises(ValueError):
            identity._read_synthetic_state(file)


class HAPClassificationTests(unittest.TestCase):
    @staticmethod
    def capture(*nodes):
        from types import SimpleNamespace
        def to_HAP(*, include_value):
            assert include_value is False
            return list(nodes)
        return layout._capture_hap(SimpleNamespace(to_HAP=to_HAP))

    @staticmethod
    def node(aid, *, max_value=10):
        return {
            "aid": aid,
            "services": [{"iid": 1, "type": "synthetic",
                          "characteristics": [{"iid": 2, "maxValue": max_value}]}],
        }

    def test_runtime_baseline_is_scoped_and_not_replaced(self):
        from types import SimpleNamespace
        nodes = [self.node(i) for i in (1, 2, 3)]
        def value_free(*, include_value):
            assert include_value is False
            return nodes

        bridge = SimpleNamespace(to_HAP=value_free)
        def debug_path_must_not_be_used(*_args, **_kwargs):
            raise AssertionError("Driver HTTP serialization logs the descriptor")
        driver = SimpleNamespace(accessory=bridge, get_accessories=debug_path_must_not_be_used)
        homekit = SimpleNamespace(status=1, driver=driver, bridge=bridge)
        entry = SimpleNamespace(domain="homekit", runtime_data=SimpleNamespace(homekit=homekit))
        hass = SimpleNamespace(data={"venta_homekit_native": {}}, config_entries=SimpleNamespace(
            async_get_entry=lambda ident: entry if ident == "fixture-only" else None,
        ))
        self.assertEqual(layout.homekit_layout_change(hass, "fixture-only", ready_state=1), "unverified")
        layout.remember_homekit_layout(hass, "fixture-only", ready_state=1)
        self.assertEqual(layout.homekit_layout_change(hass, "fixture-only", ready_state=1), "unchanged")
        nodes[1], nodes[2] = nodes[2], nodes[1]
        layout.remember_homekit_layout(hass, "fixture-only", ready_state=1)
        self.assertEqual(layout.homekit_layout_change(hass, "fixture-only", ready_state=1), "aid_order_only")
        self.assertEqual(layout.homekit_layout_change(hass, "wrong-scope", ready_state=1), "unverified")
        nodes.pop()
        self.assertEqual(layout.homekit_layout_change(hass, "fixture-only", ready_state=1), "layout_changed")
        driver.accessory = object()
        self.assertEqual(layout.homekit_layout_change(hass, "fixture-only", ready_state=1), "unverified")

    def test_unavailable_first_sample_does_not_poison_baseline(self):
        from types import SimpleNamespace
        nodes = [self.node(i) for i in (1, 2, 3)]
        bridge = SimpleNamespace(to_HAP=lambda *, include_value: nodes)
        driver = SimpleNamespace(accessory=None)
        homekit = SimpleNamespace(status=1, driver=driver, bridge=bridge)
        entry = SimpleNamespace(domain="homekit", runtime_data=SimpleNamespace(homekit=homekit))
        hass = SimpleNamespace(data={"venta_homekit_native": {}}, config_entries=SimpleNamespace(
            async_get_entry=lambda ident: entry if ident == "fixture-only" else None,
        ))
        layout.remember_homekit_layout(hass, "fixture-only", ready_state=1)
        self.assertEqual(layout.homekit_layout_change(hass, "fixture-only", ready_state=1), "unverified")
        driver.accessory = bridge
        layout.remember_homekit_layout(hass, "fixture-only", ready_state=1)
        nodes[1], nodes[2] = nodes[2], nodes[1]
        layout.remember_homekit_layout(hass, "fixture-only", ready_state=1)
        self.assertEqual(layout.homekit_layout_change(hass, "fixture-only", ready_state=1), "aid_order_only")

    def test_outer_order_without_layout_change(self):
        bridge, venta, other = (self.node(i) for i in (1, 2, 3))
        base = self.capture(bridge, venta, other)
        self.assertEqual(layout._classify_hap(base, self.capture(bridge, venta, other)), "unchanged")
        self.assertEqual(layout._classify_hap(base, self.capture(bridge, other, venta)), "aid_order_only")

    def test_metadata_change_is_never_certified_as_order_only(self):
        bridge, venta, other = (self.node(i) for i in (1, 2, 3))
        base = self.capture(bridge, venta, other)
        self.assertEqual(
            layout._classify_hap(base, self.capture(bridge, other, self.node(2, max_value=20))),
            "layout_changed",
        )
        self.assertEqual(layout._classify_hap(base, self.capture(bridge, other)), "layout_changed")

    def test_detail_distinguishes_membership_allocations_and_metadata(self):
        bridge, venta, other = (self.node(i) for i in (1, 2, 3))
        before = self.capture(bridge, venta, other)
        metadata = self.node(2, max_value=42)
        changed_iid = self.node(2)
        changed_iid["services"][0]["characteristics"][0]["iid"] = 12
        samples = (
            (None, "unverified"),
            (self.capture(bridge, venta, other), "unchanged"),
            (self.capture(bridge, other, venta), "aid_order_only"),
            (self.capture(bridge, other), "accessory_set_changed"),
            (self.capture(bridge, changed_iid, other), "service_or_characteristic_ids_changed"),
            (self.capture(bridge, metadata, other), "descriptor_changed"),
        )
        for sample, expected in samples:
            with self.subTest(expected=expected):
                self.assertEqual(layout._classify_hap_detail(before, sample), expected)

    def test_rejects_duplicate_ids_and_characteristic_values(self):
        bridge, venta = self.node(1), self.node(2)
        good = self.capture(bridge, venta)
        self.assertIsNone(self.capture(bridge, venta, venta))
        venta["services"][0]["characteristics"][0]["iid"] = 1
        self.assertIsNone(self.capture(bridge, venta))
        venta["services"][0]["characteristics"][0].update(iid=2, value="not_allowed")
        self.assertEqual(layout._classify_hap(good, self.capture(bridge, venta)), "unverified")


if __name__ == "__main__":
    unittest.main()

class HomeKitVentaComparisonTests(unittest.TestCase):
    @staticmethod
    def shape(aid=2, *, enhanced=False):
        services = [{
            "iid": 10, "type": "BD",
            "characteristics": [{"iid": 11, "type": "B4",
                                 "valid-values": [0, 1] if enhanced else [1]}],
        }]
        if enhanced:
            services[0].update(primary=True, linked=[20, 30])
            services += [
                {"iid": 20, "type": "49", "characteristics": [
                    {"iid": 21, "type": "25", "perms": ["pr", "pw"]}]},
                {"iid": 30, "type": "43", "characteristics": [
                    {"iid": 31, "type": "25", "perms": ["pr", "pw"]},
                    {"iid": 32, "type": "8", "perms": ["pr", "pw"]}]},
            ]
        return {"aid": aid, "services": services}

    def test_comparison_distinguishes_stock_and_legacy_extension(self):
        report = identity._compare_venta_hap(self.shape(4), self.shape(),
                                            self.shape(enhanced=True))
        self.assertEqual(report["stock_target_modes"], [1])
        self.assertTrue(report["legacy_enhanced_has_linked_auto_and_led"])
        self.assertFalse(report["ios_card_verified"])

    def test_comparison_rejects_unlinked_led(self):
        broken = self.shape(enhanced=True)
        broken["services"][0]["linked"] = [20]
        with self.assertRaisesRegex(AssertionError, "linked LED"):
            identity._compare_venta_hap(self.shape(4), self.shape(), broken)

    def test_comparison_rejects_identity_change_and_advertised_dehumidifier(self):
        for broken in (self.shape(5, enhanced=True), self.shape(enhanced=True)):
            if broken["aid"] == 2:
                broken["services"][0]["characteristics"][0]["valid-values"] = [0, 1, 2]
            with self.assertRaises(AssertionError):
                identity._compare_venta_hap(self.shape(4), self.shape(), broken)
