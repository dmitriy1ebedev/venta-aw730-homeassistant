"""Verify Venta transport recovery with real HA registries and only synthetic states."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from types import MappingProxyType, SimpleNamespace
from unittest.mock import Mock


async def exercise(config: Path, version: str) -> dict:
    from homeassistant.config_entries import ConfigEntries, ConfigEntry
    from homeassistant.const import __version__
    from homeassistant.core import HomeAssistant
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    assert __version__ == version, "Unexpected HA version"
    sys.path.insert(0, str(config))
    from custom_components.venta_homekit_native import humidifier, switch

    with tempfile.TemporaryDirectory() as work:
        hass = HomeAssistant(work)
        # Use real device/entity registries, but do not load a transport integration.
        hass.config_entries = ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        transport = ConfigEntry(
            data={}, discovery_keys=MappingProxyType({}), domain="localtuya",
            entry_id="fixture-localtuya", minor_version=1, options={},
            pref_disable_new_entities=False, pref_disable_polling=False,
            source="user", subentries_data=None, title="Synthetic transport",
            unique_id="synthetic", version=1)
        # Seed the fixture without async_add(), which would try loading LocalTuya.
        hass.config_entries._entries[transport.entry_id] = transport
        dr.async_setup(hass)
        await dr.async_load(hass, load_empty=True)
        await er.async_load(hass, load_empty=True)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=transport.entry_id, identifiers={("localtuya", "synthetic")})
        registry = er.async_get(hass)
        root = registry.async_get_or_create("humidifier", "localtuya", "local_synthetic_101",
                                           config_entry=transport, device_id=device.id)
        relay = registry.async_get_or_create("switch", "localtuya", "local_synthetic_114",
                                            config_entry=transport, device_id=device.id)
        entry = SimpleNamespace(entry_id="fixture-venta", data={"humidifier_entity": root.entity_id})
        native, humidifiers = [], []
        await switch.async_setup_entry(hass, entry, native.extend)
        await humidifier.async_setup_entry(hass, entry, humidifiers.extend)
        assert len(native) == len(humidifiers) == 1
        proxy, primary = native[0], humidifiers[0]
        for entity in (proxy, primary):
            entity.hass = hass
            # Verify events reach the entity; no actual platform/device is started.
            entity.async_write_ha_state = Mock()
            await entity.async_added_to_hass()

        hass.states.async_set(root.entity_id, "on")
        hass.states.async_set(relay.entity_id, "off")
        await hass.async_block_till_done()
        assert primary.available and proxy.available and proxy.is_on is False
        for entity in (proxy, primary):
            assert entity.async_write_ha_state.called
            entity.async_write_ha_state.reset_mock()

        calls = []

        async def route(call):
            calls.append(call.data["entity_id"])
            hass.states.async_set(relay.entity_id, "on")

        hass.services.async_register("switch", "turn_on", route)
        hass.states.async_set(relay.entity_id, "unavailable")
        await hass.async_block_till_done()
        assert not proxy.available
        assert proxy.async_write_ha_state.called

        async def must_block(entity):
            try:
                await entity.async_turn_on()
            except HomeAssistantError as error:
                assert str(error) == "Venta transport unavailable"
            else:
                raise AssertionError("Unavailable Venta transport accepted a command")

        await must_block(proxy)
        hass.states.async_set(relay.entity_id, "off")
        await hass.async_block_till_done()
        proxy.async_write_ha_state.reset_mock()
        hass.states.async_set(root.entity_id, "unavailable")
        await hass.async_block_till_done()
        assert proxy.async_write_ha_state.called
        assert not primary.available and not proxy.available
        assert hass.states.get(relay.entity_id).state == "off"
        await must_block(proxy)
        hass.states.async_set(root.entity_id, "off")
        await hass.async_block_till_done()
        assert primary.available and proxy.available
        proxy.async_write_ha_state.reset_mock()
        registry.async_update_entity(root.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
        await hass.async_block_till_done()
        assert proxy.async_write_ha_state.called
        assert not primary.available and not proxy.available
        await must_block(primary)
        await must_block(proxy)
        assert calls == []

        registry.async_update_entity(root.entity_id, disabled_by=None)
        await hass.async_block_till_done()
        hass.states.async_set(root.entity_id, "on")
        hass.states.async_set(relay.entity_id, "off")
        assert primary.available and proxy.available
        await proxy.async_turn_on()
        await hass.async_block_till_done()
        assert proxy.is_on and calls == [relay.entity_id]

        first = registry.async_get_or_create("switch", "venta_homekit_native", proxy.unique_id)
        replay = []
        await switch.async_setup_entry(hass, entry, replay.extend)
        assert len(replay) == 1 and replay[0].unique_id == proxy.unique_id
        again = registry.async_get_or_create("switch", "venta_homekit_native", replay[0].unique_id)
        assert first.entity_id == again.entity_id
        assert sum(row.platform == "venta_homekit_native" for row in registry.entities.values()) == 1

    return {"status": "PASS", "ha": version, "real_registry_events": True,
            "synthetic_command_readback": True, "device_commands": 0,
            "replayed_platform_setup_same_registry_entry": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--ha-version", required=True)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(exercise(args.config, args.ha_version)), sort_keys=True))
