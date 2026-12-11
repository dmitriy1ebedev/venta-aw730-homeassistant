"""P02.2: HA 2026.11.1 / PyHAP AID and IID continuity smoke.

Synthetic data only. Uses actual HA HomeKit classes and persistent allocation
algorithms in a disposable container with --network none. Never starts an HAP
server, loads real .storage, pairs clients, or connects to the air washer.
"""
from __future__ import annotations

import argparse
import asyncio
from copy import deepcopy
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def _hap_ids(accessory):
    """Compute real HA persistent allocation keys; PyHAP has no char.iid."""
    identities = []
    all_iids = []
    storage = accessory.iid_manager._iid_storage
    for service in accessory.services:
        service_iid = storage.get_or_allocate_iid(
            accessory.aid, service.type_id, service.unique_id, None, None,
        )
        characteristics = []
        for char in service.characteristics:
            char_iid = storage.get_or_allocate_iid(
                accessory.aid, service.type_id, service.unique_id,
                char.type_id, char.unique_id,
            )
            characteristics.append((
                str(char.type_id), str(char.unique_id), char_iid,
            ))
            all_iids.append(char_iid)
        identities.append((
            str(service.type_id), str(service.unique_id),
            service_iid, tuple(sorted(characteristics)),
        ))
        all_iids.append(service_iid)
    assert len(all_iids) == len(set(all_iids)), "duplicate accessory IID"
    return tuple(sorted(identities))


def _compare_venta_hap(stock_localtuya: dict, stock_native: dict,
                       legacy_enhanced: dict) -> dict:
    """Compare value-free HAP metadata; this cannot inspect the iOS card."""
    def humidifier(node):
        matches = [svc for svc in node["services"] if svc["type"] == "BD"]
        assert len(matches) == 1, "expected exactly one humidifier service"
        return matches[0]

    def targets(svc):
        matches = [c["valid-values"] for c in svc["characteristics"]
                   if c["type"] == "B4"]
        assert len(matches) == 1, "expected exactly one target mode characteristic"
        return sorted(matches[0])

    for node in (stock_localtuya, stock_native):
        svc = humidifier(node)
        assert targets(svc) == [1], "stock humidifier changed its exported modes"
        assert not svc.get("linked"), "stock humidifier unexpectedly links controls"
        assert not any(s["type"] in ("43", "49") for s in node["services"])

    stock = humidifier(stock_native)
    enhanced = humidifier(legacy_enhanced)
    assert legacy_enhanced["aid"] == stock_native["aid"], "accessory AID changed"
    assert enhanced["iid"] == stock["iid"], "humidifier IID changed"
    assert {(c["type"], c["iid"]) for c in stock["characteristics"]} <= {
        (c["type"], c["iid"]) for c in enhanced["characteristics"]
    }, "existing characteristic IID changed"
    # Record historical behavior, not a recommendation to ship HAP mode 0.
    assert targets(enhanced) == [0, 1], "legacy advertised target modes changed"
    assert enhanced.get("primary") is True
    services = legacy_enhanced["services"]
    iids = [svc["iid"] for svc in services] + [
        char["iid"] for svc in services for char in svc["characteristics"]
    ]
    assert len(set(iids)) == len(iids), "duplicate service or characteristic IID"
    linked = enhanced.get("linked", [])
    assert len(linked) == len(set(linked)) and set(linked) <= {
        svc["iid"] for svc in services if svc is not enhanced
    }, "broken linked service reference"

    def check_link(kind, expected, label):
        candidates = [s for s in services if s["type"] == kind and s["iid"] in linked]
        assert len(candidates) == 1, "expected one linked " + label
        writable = {c["type"] for c in candidates[0]["characteristics"]
                    if "pw" in c.get("perms", ())}
        assert expected <= writable, "linked " + label + " is not writable"

    check_link("49", {"25"}, "Auto switch")
    check_link("43", {"25", "8"}, "LED")
    return {
        "stock_target_modes": [1],
        "legacy_enhanced_target_modes": [0, 1],
        "legacy_enhanced_has_linked_auto_and_led": True,
        "ios_card_verified": False,
    }


def _identity_fingerprint(first: dict) -> str:
    """Digest of synthetic AID/IID and service structure, no pairing values."""
    payload = {
        key: first[key]
        for key in ("venta_aid", "other_aid", "venta_shape", "other_shape")
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _read_synthetic_state(path: Path) -> dict:
    """Only read a bounded, non-symlinked synthetic identity fixture."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 262144:
        raise ValueError("invalid_synthetic_identity_state")
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(data, dict)
        or data.get("schema") != "venta-synthetic-identity/v1"
        or not isinstance(data.get("fingerprint"), str)
        or len(data["fingerprint"]) != 64
        or not isinstance(data.get("allocations"), dict)
        or set(data["allocations"]) != {"aids", "iids"}
        or not isinstance(data["allocations"]["aids"], dict)
        or not isinstance(data["allocations"]["iids"], dict)
    ):
        raise ValueError("invalid_synthetic_identity_state")
    return data


def validate(
    config_dir: Path, expected_ha_version: str, *,
    state_file: Path | None = None, state_mode: str | None = None,
) -> dict:
    if (state_file is None) != (state_mode is None):
        raise ValueError("identity_state_requires_mode_and_path")
    if state_mode not in (None, "capture", "verify"):
        raise ValueError("invalid_identity_state_mode")
    if state_file is not None and (
        ".storage" in state_file.parts
        or state_file.resolve().is_relative_to(config_dir.resolve())
    ):
        # No code path can write into a real HA configuration or pairing store.
        raise ValueError("identity_state_must_be_outside_ha_config")
    saved_state = (
        _read_synthetic_state(state_file)
        if state_mode == "verify" and state_file is not None else None
    )
    sys.path.insert(0, str(config_dir))
    from homeassistant.const import __version__ as ha_version
    from homeassistant.core import State
    from homeassistant.components.homekit.accessories import (
        TYPES, HomeDriver, get_accessory,
    )
    from homeassistant.components.homekit.aidmanager import AccessoryAidStorage
    from homeassistant.components.homekit.iidmanager import AccessoryIIDStorage
    from homeassistant.components.homekit.type_humidifiers import (
        HumidifierDehumidifier as Native,
    )
    import custom_components.venta_homekit_native as venta
    from custom_components.venta_homekit_native import diagnostics as layout

    assert ha_version == expected_ha_version
    assert TYPES.get("HumidifierDehumidifier") is Native
    assert venta._homekit_apis_compatible()

    venta_entity = "humidifier.venta_ci_fake"
    other_entity = "humidifier.another_ci_fake"
    venta.ENTITY = venta_entity
    venta.FAN = "select.venta_ci_fan"
    venta.LED = "switch.venta_ci_led"
    venta.BRIGHTNESS = "select.venta_ci_brightness"
    venta.TEMPERATURE = "sensor.venta_ci_temperature"
    venta.HUMIDITY = "sensor.venta_ci_humidity"
    venta.EXTRA_ENTITIES = (
        venta.FAN, venta.LED, venta.BRIGHTNESS, venta.TEMPERATURE,
    )
    states = {
        venta_entity: State(venta_entity, "off", {
            "friendly_name": "Venta CI",
            "mode": "Manual", "available_modes": ["Auto", "Manual", "Sleep"],
            "humidity": 56, "current_humidity": 50,
            "min_humidity": 30, "max_humidity": 70,
        }),
        other_entity: State(other_entity, "off", {
            "friendly_name": "Other CI",
            "mode": "Manual", "available_modes": ["Auto", "Manual", "Sleep"],
            "device_class": "humidifier", "humidity": 45, "current_humidity": 40,
        }),
        venta.FAN: State(venta.FAN, "3"),
        venta.LED: State(venta.LED, "off"),
        venta.BRIGHTNESS: State(venta.BRIGHTNESS, "5"),
        venta.TEMPERATURE: State(venta.TEMPERATURE, "23.0"),
    }
    fake_hass = SimpleNamespace(states=states)
    fake_registry = SimpleNamespace(async_get=lambda entity_id: None)
    fake_store = SimpleNamespace(async_delay_save=lambda *args: None)

    async def build(allocations=None):
        from homeassistant.components.homekit import aidmanager
        with patch.object(aidmanager.er, "async_get", return_value=fake_registry):
            aids = AccessoryAidStorage(fake_hass, "synthetic-bridge")
        iids = AccessoryIIDStorage(fake_hass, "synthetic-bridge")
        aids.store = fake_store
        iids.store = fake_store
        if allocations is not None:
            aids.allocations = deepcopy(allocations["aids"])
            aids.allocated_aids = set(aids.allocations.values())
            iids.allocations = deepcopy(allocations["iids"])
            iids.allocated_iids = {
                k: sorted(v.values()) for k, v in iids.allocations.items()
            }
        with (
            patch("pyhap.accessory_driver.AsyncZeroconf"),
            patch("pyhap.accessory_driver.AccessoryEncoder"),
            patch("pyhap.accessory_driver.HAPServer"),
            patch("pyhap.accessory_driver.AccessoryDriver.publish"),
            patch("pyhap.accessory_driver.AccessoryDriver.persist"),
        ):
            driver = HomeDriver(
                fake_hass,
                pincode=b"123-45-678",
                entry_id="synthetic-bridge",
                entry_title="Fake bridge",
                bridge_name="Fake bridge",
                iid_storage=iids,
                address="127.0.0.1",
                loop=asyncio.get_running_loop(),
            )
            venda_aid = aids.get_or_allocate_aid_for_entity_id(venta_entity)
            other_aid = aids.get_or_allocate_aid_for_entity_id(other_entity)
            assert venda_aid != other_aid
            venta_accessory = get_accessory(
                fake_hass, driver, states[venta_entity], venda_aid, {},
            )
            other_accessory = get_accessory(
                fake_hass, driver, states[other_entity], other_aid, {},
            )
        # Use the actual HA startup bridge assembly (not a PyHAP-only mock).
        # Independently created bridges receive the same persisted AID/IID
        # storage, changing only the synthetic entity registration order.
        from homeassistant.components.homekit import HomeKit

        async def assemble(entity_ids):
            bridge_runtime = object.__new__(HomeKit)
            bridge_runtime.hass = fake_hass
            bridge_runtime.driver = driver
            bridge_runtime.status = venta.STATUS_RUNNING
            bridge_runtime.aid_storage = aids
            bridge_runtime._name = "Fake bridge"
            bridge_runtime._devices = []
            bridge_runtime._config = {}
            bridge_runtime._exclude_accessory_mode = True
            bridge = await bridge_runtime._async_create_bridge_accessory(
                [states[entity_id] for entity_id in entity_ids]
            )
            driver.accessory = bridge
            bridge_runtime.bridge = bridge
            bridge_runtime._reset_lock = asyncio.Lock()
            descriptor = bridge.to_HAP(include_value=False)
            canonical = sorted(descriptor, key=lambda node: node["aid"])
            fake_hass.config_entries = SimpleNamespace(
                async_get_entry=lambda ident: (
                    SimpleNamespace(domain="homekit", runtime_data=SimpleNamespace(homekit=bridge_runtime))
                    if ident in ("diagnostic-fixture", venta.BRIDGE_ENTRY) else None
                )
            )
            layout.remember_homekit_layout(fake_hass, "diagnostic-fixture", ready_state=venta.STATUS_RUNNING)
            category = layout.homekit_layout_change(fake_hass, "diagnostic-fixture", ready_state=venta.STATUS_RUNNING)
            return driver.accessories_hash, canonical, list(bridge.accessories), category

        fake_hass.data = {venta.DOMAIN: {}}
        first_hash, first_canonical, first_order, first_shape = await assemble((venta_entity, other_entity))
        repeat_hash, repeat_canonical, repeat_order, repeat_shape = await assemble((venta_entity, other_entity))
        reverse_hash, reverse_canonical, reverse_order, reverse_shape = await assemble((other_entity, venta_entity))
        missing_hash, missing_canonical, missing_order, missing_shape = await assemble((other_entity,))
        assert first_order == repeat_order == [venda_aid, other_aid]
        assert reverse_order == [other_aid, venda_aid] and missing_order == [other_aid]
        assert first_canonical == repeat_canonical == reverse_canonical
        assert first_hash == repeat_hash
        assert first_hash != reverse_hash, "reordered startup did not affect HA hash"
        assert first_canonical != missing_canonical and first_hash != missing_hash
        assert first_shape == repeat_shape == "unchanged"
        assert reverse_shape == "aid_order_only"
        assert missing_shape == "layout_changed"
        # Reproduce the actual HomeKit bridge reload used by 1.3.0:
        # remove Venta from its current position and append it at the end.
        await assemble((venta_entity, other_entity))
        runtime = fake_hass.config_entries.async_get_entry("diagnostic-fixture").runtime_data.homekit
        same_native = runtime.bridge.accessories[other_aid]
        before_reload = layout._capture_hap(runtime.bridge)
        with (
            patch.object(venta.VentaEnhancedHumidifier, "async_stop"),
            patch.object(venta.VentaEnhancedHumidifier, "run"),
            patch.object(driver, "async_persist"),
            patch.object(driver, "async_update_advertisement"),
        ):
            with patch.object(venta, "_reload_venta", side_effect=lambda hass: pending.append(
                asyncio.create_task(runtime.async_reload_accessories((venta_entity,)))
            )):
                pending = []
                await venta._reload_when_bridge_ready(fake_hass)
                assert len(pending) == 1
                await pending[0]
        assert list(runtime.bridge.accessories) == [other_aid, venda_aid]
        assert runtime.bridge.accessories[other_aid] is same_native
        assert layout._classify_hap(before_reload, layout._capture_hap(runtime.bridge)) == "aid_order_only"
        assert driver.accessories_hash == reverse_hash and driver.accessories_hash != first_hash
        assert layout.homekit_layout_change(fake_hass, "wrong-scope", ready_state=venta.STATUS_RUNNING) == "unverified"

        assert type(venta_accessory) is venta.VentaEnhancedHumidifier
        assert type(other_accessory) is Native, "other humidifier was modified"
        assert venta_accessory.aid == venda_aid
        assert other_accessory.aid == other_aid
        # Always rebuild exactly Venta, even if it is already enhanced.
        # Wait until the specific accessory exists; timeout never dispatches.
        bridge_items = {venda_aid: venta_accessory, other_aid: other_accessory}
        live_bridge = SimpleNamespace(
            status=venta.STATUS_RUNNING,
            driver=driver,
            bridge=SimpleNamespace(accessories=bridge_items),
        )
        fake_hass.config_entries = SimpleNamespace(
            async_get_entry=lambda _id: SimpleNamespace(
                runtime_data=SimpleNamespace(homekit=live_bridge)
            )
        )
        with patch.object(venta, "_reload_venta") as reload_venta:
            await venta._reload_when_bridge_ready(fake_hass)
            reload_venta.assert_called_once_with(fake_hass)
            reload_venta.reset_mock()
            del bridge_items[venda_aid]

            async def late_registration(_delay):
                bridge_items[venda_aid] = venta_accessory

            with patch.object(venta.asyncio, "sleep", side_effect=late_registration) as wait:
                await venta._reload_when_bridge_ready(fake_hass)
                wait.assert_awaited_once()
                reload_venta.assert_called_once_with(fake_hass)
            reload_venta.reset_mock()

            # The stock accessory can be registered after the bridge reports
            # RUNNING. Wait for Venta itself; never reload the neighboring one.
            del bridge_items[venda_aid]

            async def late_native_registration(_delay):
                assert other_aid in bridge_items
                bridge_items[venda_aid] = SimpleNamespace(entity_id=venta_entity)

            with patch.object(venta.asyncio, "sleep", side_effect=late_native_registration) as wait:
                await venta._reload_when_bridge_ready(fake_hass)
                wait.assert_awaited_once()
                reload_venta.assert_called_once_with(fake_hass)
                assert bridge_items[other_aid] is other_accessory
            reload_venta.reset_mock()

            del bridge_items[venda_aid]
            with patch.object(venta.asyncio, "sleep") as wait:
                await venta._reload_when_bridge_ready(fake_hass)
                assert wait.await_count == 120
                reload_venta.assert_not_called()
        linked = {
            service.unique_id
            for service in venta_accessory.services if service.unique_id
        }
        required = {
            "venta-fan-v1", "venta-auto-mode-v1",
            "venta-led-v1", "venta-temperature-v1",
        }
        assert required <= linked, (required, linked)
        assert len(linked) == len(set(linked)), "duplicate linked service ids"
        stock_native = Native(fake_hass, driver, "Venta CI", venta_entity, venda_aid, {})
        comparison = _compare_venta_hap(
            other_accessory.to_HAP(include_value=False),
            stock_native.to_HAP(include_value=False),
            venta_accessory.to_HAP(include_value=False),
        )
        return {
            "homekit_comparison": comparison,
            "venta_aid": venda_aid,
            "other_aid": other_aid,
            "venta_shape": _hap_ids(venta_accessory),
            "other_shape": _hap_ids(other_accessory),
            "allocations": {
                "aids": deepcopy(aids.allocations),
                "iids": deepcopy(iids.allocations),
            },
            "linked_count": len(required),
        }

    saved = TYPES["HumidifierDehumidifier"]
    TYPES["HumidifierDehumidifier"] = venta._venta_accessory_factory
    try:
        async def run():
            first = await build(
                saved_state["allocations"] if saved_state is not None else None
            )
            if saved_state is not None:
                assert _identity_fingerprint(first) == saved_state["fingerprint"], (
                    "cross-process HomeKit AID/IID identity drift"
                )
            # Simulated accessory reload, with the same persisted AID/IID data.
            second = await build(first["allocations"])
            # Simulated Home Assistant restart/update, retaining store data.
            third = await build(second["allocations"])
            for prior, current in ((first, second), (second, third)):
                for name in ("venta_aid", "other_aid", "venta_shape", "other_shape"):
                    assert prior[name] == current[name], (name, "identity drift")
            return first
        first = asyncio.run(run())
    finally:
        TYPES["HumidifierDehumidifier"] = saved

    assert TYPES.get("HumidifierDehumidifier") is Native

    if state_mode == "capture" and state_file is not None:
        # CI runner volume only. Never write to Home Assistant's .storage
        # or read a real pairing file; this is synthetic HAP allocation data.
        state = {
            "schema": "venta-synthetic-identity/v1",
            "allocations": first["allocations"],
            "fingerprint": _identity_fingerprint(first),
        }
        raw = json.dumps(state, sort_keys=True, separators=(",", ":"))
        if len(raw) > 262144:
            raise ValueError("synthetic_identity_state_oversized")
        if state_file.is_symlink() or state_file.exists():
            raise FileExistsError("synthetic_identity_state_must_be_new")
        with state_file.open("x", encoding="utf-8") as output:
            output.write(raw + "\n")

    return {
        "status": "PASS",
        "cross_process_mode": state_mode or "none",
        "cross_process_identity_stable": state_mode == "verify",
        "ha_version": ha_version,
        "native_other_humidifier": True,
        "reload_and_restart_aid_iid_stable": True,
        "actual_ha_bridge_startup_order_changes_hash_only": True,
        "actual_ha_bridge_missing_accessory_changes_topology": True,
        "category_only_hap_diagnostic_verified": True,
        "legacy_scoped_reload_preserves_boot_hash_order": True,
        "linked_service_count": first["linked_count"],
        "homekit_comparison": first["homekit_comparison"],
        "pairings_touched": False,
        "physical_device_touched": False,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--ha-version", default="2026.11.1")
    parser.add_argument("--state-file", type=Path)
    parser.add_argument("--state-mode", choices=("capture", "verify"))
    args = parser.parse_args()
    print(json.dumps(validate(
        args.config, args.ha_version,
        state_file=args.state_file, state_mode=args.state_mode,
    ), sort_keys=True))


if __name__ == "__main__":
    main()
