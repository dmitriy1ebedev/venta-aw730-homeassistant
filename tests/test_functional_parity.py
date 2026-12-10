"""P06.3 parity contract: matrix completeness and registry invariants."""
from __future__ import annotations

import copy
import re
import runpy
import unittest
from pathlib import Path

from scripts import check_functional_parity as parity

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/FUNCTIONAL_PARITY.md"
PROFILE = runpy.run_path(
    str(ROOT / "custom_components/venta_homekit_native/model_profiles.py")
)["AW730"]


def matrix_dps():
    dps = set()
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| ") or "---" in line:
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 2 or cells[0] == "Function / Функция":
            continue
        dps.update(re.findall(r"\b\d+\b", cells[1]))
    return dps


def inventory():
    native = [
        ("humidifier.venta_aw730", None, False),
        ("light.venta_aw730_led", None, False),
        ("button.venta_reset_cleaning", "diagnostic", True),
        ("button.venta_reset_filter", "diagnostic", True),
        ("button.venta_reset_service", "diagnostic", True),
        ("number.venta_humidity_set", None, False),
        ("number.venta_rh_offset", None, False),
        ("select.venta_fan_speed", None, False),
        ("select.venta_led_brightness", None, False),
        ("select.venta_led_color", None, False),
        ("sensor.venta_cleaning", None, False),
        ("sensor.venta_filter", None, False),
        ("sensor.venta_humidity", None, False),
        ("sensor.venta_pm25", None, False),
        ("sensor.venta_service", None, False),
        ("sensor.venta_temperature", None, False),
        ("sensor.venta_water_level", None, False),
        ("switch.venta_hybrid_mode", None, False),
        ("switch.venta_led_on", None, False),
    ]
    source = [
        ("humidifier.venta_source", None, False),
        ("button.source_reset_cleaning", "diagnostic", False),
        ("button.source_reset_filter", "diagnostic", False),
        ("button.source_reset_service", "diagnostic", False),
        ("number.source_humidity_set", "config", False),
        ("number.source_rh_offset", "config", False),
        ("select.source_fan_speed", None, False),
        ("select.source_led_brightness", None, False),
        ("select.source_led_color", None, False),
        ("sensor.source_cleaning", "diagnostic", False),
        ("sensor.source_filter", "diagnostic", False),
        ("sensor.source_humidity", None, False),
        ("sensor.source_pm25", None, False),
        ("sensor.source_service", "diagnostic", False),
        ("sensor.source_temperature", None, False),
        ("sensor.source_water_level", "diagnostic", False),
        ("switch.source_hybrid_mode", "config", False),
        ("switch.source_led_on", None, False),
    ]
    rows = []
    for entity_id, category, disabled in native:
        row = {"entity_id": entity_id, "integration": parity.NATIVE_DOMAIN,
               "device_id": "native-device"}
        if category:
            row["entity_category"] = category
        if disabled:
            row["disabled"] = True
        rows.append(row)
    for entity_id, category, disabled in source:
        row = {"entity_id": entity_id, "integration": parity.SOURCE_DOMAIN,
               "device_id": "source-device"}
        if category:
            row["entity_category"] = category
        if disabled:
            row["disabled"] = True
        rows.append(row)
    return {
        "total": len(rows),
        "truncated": False,
        "rows": rows,
        "exports": [
            {"domain": "homekit", "entities": ["humidifier.venta_source"]},
            {"domain": "yandex_smart_home",
             "entities": ["humidifier.venta_source", "switch.venta_led_aqi"]},
        ],
    }


class FunctionalParityContractTests(unittest.TestCase):
    def test_matrix_covers_every_template_dp(self):
        profile = PROFILE
        expected = {mapping.dp for mapping in profile.entities} | {profile.mode_dp}
        self.assertEqual(len({mapping.dp for mapping in profile.entities}), 18)
        self.assertEqual(matrix_dps(), expected)

    def test_matrix_states_unverified_limits_instead_of_claims(self):
        text = DOC.read_text(encoding="utf-8")
        for phrase in (
            "No reset was sent",
            "No live mode writes",
            "not accepted",
            "not independently",
            "Legacy template functions",
        ):
            self.assertIn(phrase, text)

    def test_native_registry_split_is_the_documented_one(self):
        self.assertEqual(len(PROFILE.entities), 18)
        self.assertEqual(sum(parity.SOURCE_PLATFORMS.values()), 18)
        # The native light is an extra entity backed by the LED mapping.
        self.assertEqual(sum(parity.NATIVE_PLATFORMS.values()), 19)

    def test_reset_buttons_are_manual_diagnostic_entities(self):
        profile = PROFILE
        resets = [mapping for mapping in profile.entities
                  if mapping.access == "unverified"]
        self.assertEqual({mapping.role for mapping in resets},
                         {"filter_reset", "cleaning_reset", "service_reset"})
        button = (ROOT / "custom_components/venta_homekit_native/button.py").read_text()
        self.assertIn("_attr_entity_registry_enabled_default = False", button)
        self.assertIn("async def async_press", button)

    def test_live_registry_contract_passes(self):
        self.assertEqual(parity.check_registry(inventory()), {
            "status": "PASS", "native_entities": 19, "native_platforms": 7,
            "source_entities": 18, "disabled_resets": 3, "native_exports": 0,
        })

    def test_fail_closed_cases(self):
        cases = []
        value = copy.deepcopy(inventory())
        value["truncated"] = True
        cases.append((value, "inventory_incomplete"))
        value = copy.deepcopy(inventory())
        value["rows"] = [row for row in value["rows"]
                         if row["entity_id"] != "switch.venta_led_on"]
        value["total"] = len(value["rows"])
        cases.append((value, "native_entity_count"))
        value = copy.deepcopy(inventory())
        value["rows"][0]["disabled"] = True
        cases.append((value, "native_disabled_entity_changed"))
        value = copy.deepcopy(inventory())
        for row in value["rows"]:
            if row["entity_id"] == "button.venta_reset_filter":
                row.pop("disabled")
        cases.append((value, "native_reset_not_disabled"))
        value = copy.deepcopy(inventory())
        value["exports"][0]["entities"].append("humidifier.venta_aw730")
        cases.append((value, "native_entity_exported"))
        value = copy.deepcopy(inventory())
        value["exports"].pop()
        cases.append((value, "legacy_export_changed"))
        for value, reason in cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(
                    parity.ParityError, f"^{reason}$"):
                parity.check_registry(value)


if __name__ == "__main__":
    unittest.main()
