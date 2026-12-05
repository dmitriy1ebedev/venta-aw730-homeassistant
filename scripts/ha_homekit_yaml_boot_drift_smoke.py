"""Reproduce the observed HomeKit ConfigEntry drift without Venta or networking."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import MappingProxyType, SimpleNamespace

from homeassistant.const import __version__
from homeassistant.components.homekit import FILTER_SCHEMA, HomeKit
from homeassistant.components.homekit.util import async_update_entries_from_yaml
from homeassistant.config_entries import ConfigEntries, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from ha_release_transaction import (
    check_homekit_yaml_boot_baseline, protected_identity_matches, protected_identity_problem,
)


async def run():
    assert __version__ == "2026.11.1"
    with tempfile.TemporaryDirectory() as work:
        hass = HomeAssistant(work)
        hass.config_entries = ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        dr.async_setup(hass)
        await dr.async_load(hass, load_empty=True)

        def entry(domain, source, data, options):
            row = ConfigEntry(
                data=data, discovery_keys=MappingProxyType({}), domain=domain,
                minor_version=1, options=options, source=source,
                subentries_data=None, title="Synthetic", unique_id=None, version=1,
            )
            hass.config_entries._entries[row.entry_id] = row
            return row

        media = "media_player.synthetic_tv"
        yaml = {"homekit": [{"name": "Synthetic", "port": 21063,
                             "entity_config": {media: {"name": "Synthetic TV"}}}]}
        imported = entry("homekit", "import", {"name": "Synthetic", "port": 21063},
                         {"entity_config": deepcopy(yaml["homekit"][0]["entity_config"])})
        platform = entry("webostv", "user", {}, {})
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=platform.entry_id, identifiers={("webostv", "synthetic")},
            manufacturer="Synthetic", model="TV", sw_version="1.0")
        assert not hass.config_entries.async_entries("venta_homekit_native")
        def snapshot():
            return json.dumps({"data": {"entries": [{
                "entry_id": imported.entry_id, "domain": imported.domain,
                "source": imported.source, "data": dict(imported.data),
                "options": dict(imported.options), "modified_at": imported.modified_at.isoformat(),
            }]}}).encode()

        rel = ".storage/core.config_entries"
        clean = snapshot()
        check_homekit_yaml_boot_baseline(clean)
        h = HomeKit(hass, "Synthetic", 21063, "127.0.0.1", FILTER_SCHEMA({}),
                    False, imported.options["entity_config"].copy(), "bridge", [],
                    imported.entry_id, imported.title)
        await h._async_set_device_info_attributes(
            SimpleNamespace(device_id=device.id, platform="webostv"), dr.async_get(hass), media)
        assert set(imported.options["entity_config"][media]) == {
            "name", "manufacturer", "model", "platform", "sw_version"}
        enriched = snapshot()
        try:
            check_homekit_yaml_boot_baseline(enriched)
        except ValueError as exc:
            assert str(exc) == "homekit_yaml_runtime_metadata_in_baseline"
        else:
            raise AssertionError("unstable baseline incorrectly allowed")
        async_update_entries_from_yaml(hass, deepcopy(yaml), False)
        reimport = snapshot()
        check_homekit_yaml_boot_baseline(reimport)
        assert imported.options["entity_config"][media] == {"name": "Synthetic TV"}
        assert not protected_identity_matches(enriched, reimport, rel)
        assert protected_identity_problem(enriched, reimport, rel) == "protected_config_entries"
        async_update_entries_from_yaml(hass, deepcopy(yaml), False)
        assert protected_identity_matches(reimport, snapshot(), rel)
        assert clean != enriched
        # The configured alias survives; synthetic integration created no pairing or files.
        assert not list(Path(work).glob(".storage/homekit.*"))
        print("HOMEKIT_YAML_DRIFT_REPRODUCED_WITHOUT_VENTA; CLEAN_REIMPORT_STABLE")


if __name__ == "__main__":
    asyncio.run(run())
