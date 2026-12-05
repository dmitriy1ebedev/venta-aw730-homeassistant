"""Binding guards for synthetic LocalTuya entity registries."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch


class SourceBindingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        def mod(name, **attrs):
            m = types.ModuleType(name)
            m.__dict__.update(attrs)
            return m
        modules = {
            "homeassistant.helpers.entity_registry": mod(
                "homeassistant.helpers.entity_registry", async_get=lambda hass: hass,
                EVENT_ENTITY_REGISTRY_UPDATED="entity_registry_updated"),
            "homeassistant.helpers.event": mod(
                "homeassistant.helpers.event", async_track_state_change_event=lambda *a: None),
            "homeassistant.exceptions": mod(
                "homeassistant.exceptions", HomeAssistantError=RuntimeError),
            "_venta_proxy_fixture.native_runtime": mod(
                "_venta_proxy_fixture.native_runtime", device_info=lambda entry: None),
        }
        path = (Path(__file__).resolve().parents[1] / "custom_components"
                / "venta_homekit_native" / "proxy.py")
        spec = importlib.util.spec_from_file_location("_venta_proxy_fixture.proxy", path)
        self.proxy = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(self.proxy)
        self.entry = types.SimpleNamespace(data={"humidifier_entity": "humidifier.venta"})

    @staticmethod
    def row(entity_id, device="venta", config="local-config", platform="localtuya", disabled=None):
        return types.SimpleNamespace(entity_id=entity_id, device_id=device,
                                     config_entry_id=config, platform=platform, disabled_by=disabled,
                                     unique_id=entity_id + "-uid", original_name=None, name=None)

    def inputs(self, root, *rows):
        return types.SimpleNamespace(async_get=lambda _: root,
                                     entities={row.entity_id: row for row in rows})

    def test_only_enabled_entities_bound_to_own_device_and_entry(self):
        root = self.row("humidifier.venta")
        valid = self.row("switch.hybrid")
        rows = (valid, self.row("switch.other", device="other"),
                self.row("switch.other_entry", config="other"), self.row("switch.no", disabled="user"),
                self.row("switch.template", platform="template"), self.row("number.good"))
        self.assertEqual(self.proxy.sources(self.inputs(root, *rows), self.entry, "switch"), [valid])

    def test_unbound_or_foreign_roots_cannot_capture_transport_entities(self):
        for root, transport in [
            (None, self.row("switch.good")),
            (self.row("humidifier.venta", device=None), self.row("switch.unbound", device=None)),
            (self.row("humidifier.venta", config=None), self.row("switch.unbound", config=None)),
            (self.row("humidifier.venta", platform="template"), self.row("switch.foreign")),
        ]:
            with self.subTest(root=root):
                self.assertEqual(self.proxy.sources(self.inputs(root, transport), self.entry, "switch"), [])


    def live_proxy(self):
        root, source = self.row("humidifier.venta"), self.row("switch.hybrid")
        records = {row.entity_id: row for row in (root, source)}
        proxy = self.proxy.Proxy(types.SimpleNamespace(data=self.entry.data, entry_id="test"), source, root)
        call = AsyncMock()
        record = types.SimpleNamespace(state="on")
        proxy.hass = types.SimpleNamespace(async_get=records.get,
            states=types.SimpleNamespace(get=lambda _: record),
            services=types.SimpleNamespace(async_call=call))
        return proxy, records, call, record

    async def test_unavailable_stale_and_recovered_device_is_same_proxy(self):
        proxy, records, call, state = self.live_proxy()
        self.assertTrue(proxy.available)
        state.state = "unavailable"
        self.assertFalse(proxy.available)
        with self.assertRaises(RuntimeError):
            await proxy.call("turn_on")
        state.state = "on"
        source = records.pop(proxy.source)
        self.assertFalse(proxy.available)  # Cached HA state still says on.
        records[proxy.source] = source
        self.assertTrue(proxy.available)
        await proxy.call("turn_on", entity_id="switch.foreign")
        call.assert_awaited_once_with("switch", "turn_on", {"entity_id": proxy.source}, blocking=True)

    async def test_rebound_reused_and_disabled_entities_fail_closed(self):
        proxy, records, call, _ = self.live_proxy()
        source = records[proxy.source]
        for field, invalid in (("config_entry_id", "foreign"), ("device_id", "foreign"),
                               ("unique_id", "replacement"), ("disabled_by", "user")):
            with self.subTest(field=field):
                normal = getattr(source, field)
                setattr(source, field, invalid)
                self.assertIsNone(proxy.source_state)
                with self.assertRaises(RuntimeError):
                    await proxy.call("turn_on")
                setattr(source, field, normal)
        records["humidifier.venta"].disabled_by = "user"
        self.assertFalse(proxy.available)
        call.assert_not_awaited()

    async def test_replaced_root_with_same_device_and_entry_is_rejected(self):
        proxy, records, call, _ = self.live_proxy()
        records["humidifier.venta"].unique_id = "different-root"
        self.assertFalse(proxy.available)
        with self.assertRaises(RuntimeError):
            await proxy.call("turn_on")
        call.assert_not_awaited()

    async def test_relevant_registry_update_refreshes_visible_state(self):
        proxy, _, _, _ = self.live_proxy()
        proxy.async_write_ha_state = Mock()
        await proxy._registry_changed(types.SimpleNamespace(data={"entity_id":"switch.foreign"}))
        proxy.async_write_ha_state.assert_not_called()
        await proxy._registry_changed(types.SimpleNamespace(data={"entity_id":"switch.new",
                                                                  "old_entity_id":proxy.source}))
        proxy.async_write_ha_state.assert_called_once()
