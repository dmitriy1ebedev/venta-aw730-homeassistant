"""Reproduce HomeKit hash drift from accessory order without any real HA state."""
from __future__ import annotations

import argparse
import json
from types import SimpleNamespace


def probe(expected_version: str) -> dict:
    from homeassistant.const import __version__ as version
    from pyhap.accessory import Accessory, Bridge
    from pyhap.accessory_driver import AccessoryDriver
    from pyhap.loader import Loader

    if version != expected_version:
        raise ValueError(f"expected Home Assistant {expected_version}, got {version}")

    def sample(order: tuple[int, ...]) -> tuple[str, list[dict]]:
        bridge = Bridge(SimpleNamespace(loader=Loader()), "Synthetic bridge")
        for aid in order:
            bridge.add_accessory(
                Accessory(bridge.driver, f"Synthetic accessory {aid}", aid=aid)
            )

        def get_accessories(include_value: bool = True) -> dict:
            return {"accessories": bridge.to_HAP(include_value=include_value)}

        view = SimpleNamespace(get_accessories=get_accessories)
        digest = AccessoryDriver.accessories_hash.fget(view)
        return digest, bridge.to_HAP(include_value=False)

    base_hash, base = sample((2, 3))
    reordered_hash, reordered = sample((3, 2))
    missing_hash, missing = sample((3,))
    control_hash, control = sample((2, 3))
    by_aid = lambda a: a["aid"]
    assert base == control and base_hash == control_hash
    assert [a["aid"] for a in base] == [1, 2, 3]
    assert [a["aid"] for a in reordered] == [1, 3, 2]
    assert sorted(base, key=by_aid) == sorted(reordered, key=by_aid)
    assert base_hash != reordered_hash
    assert [a["aid"] for a in missing] == [1, 3]
    assert base_hash != missing_hash
    return {
        "status": "PASS",
        "ha_version": version,
        "unchanged_control_same_hash": True,
        "order_only_changes_hash": True,
        "missing_accessory_changes_hash": True,
        "production_cause_confirmed": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ha-version", default="2026.11.1")
    print(json.dumps(probe(parser.parse_args().ha_version), sort_keys=True))
