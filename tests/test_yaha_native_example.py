"""One-card Yaha example: no extra light export or legacy actions."""
from pathlib import Path
import unittest

import yaml


class YahaNativeExampleTests(unittest.TestCase):
    def test_in_card_light_uses_native_entity_on_same_provider_device(self):
        path = Path(__file__).resolve().parents[1] / "examples/yaha-native.yaml.example"
        self.assertTrue(path.is_file(), "native Yaha one-card example is missing")
        root = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertEqual(root, {
            "yandex_smart_home": {
                "entity_config": {
                    "humidifier.venta_native_aw730": {
                        "type": "devices.types.humidifier",
                        "modes": {"program": {
                            "auto": ["Auto"],
                            "normal": ["Manual"],
                            "quiet": ["Sleep"],
                        }},
                        "backlight_entity_id": "light.venta_native_aw730_led",
                    },
                },
            },
        })


if __name__ == "__main__":
    unittest.main()
