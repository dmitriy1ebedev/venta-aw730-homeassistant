"""Binding guards for synthetic LocalTuya entity registries."""
import asyncio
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
        pkg = types.ModuleType("_venta_proxy_fixture")
        pkg.__path__ = [str(Path(__file__).resolve().parents[1]
                            / "custom_components" / "venta_homekit_native")]
        modules = {
            pkg.__name__: pkg,
            "homeassistant.helpers.entity_registry": mod(
                "homeassistant.helpers.entity_registry", async_get=lambda hass: hass,
                EVENT_ENTITY_REGISTRY_UPDATED="entity_registry_updated"),
            "homeassistant.helpers.event": mod(
                "homeassistant.helpers.event", async_track_state_change_event=lambda *a: None),
            "homeassistant.exceptions": mod(
                "homeassistant.exceptions", HomeAssistantError=RuntimeError),
            "homeassistant.components.humidifier": mod(
                "homeassistant.components.humidifier", HumidifierEntity=type("Humidifier", (), {}),
                HumidifierEntityFeature=types.SimpleNamespace(MODES=1)),
            "homeassistant.components.number": mod(
                "homeassistant.components.number", NumberEntity=type("Number", (), {})),
            "homeassistant.components.select": mod(
                "homeassistant.components.select", SelectEntity=type("Select", (), {})),
            "_venta_proxy_fixture.native_runtime": mod(
                "_venta_proxy_fixture.native_runtime", device_info=lambda entry: None),
        }
        path = (Path(__file__).resolve().parents[1] / "custom_components"
                / "venta_homekit_native" / "proxy.py")
        spec = importlib.util.spec_from_file_location("_venta_proxy_fixture.proxy", path)
        self.proxy = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(self.proxy)
            sys.modules[spec.name] = self.proxy
            spec = importlib.util.spec_from_file_location(
                "_venta_proxy_fixture.humidifier", path.with_name("humidifier.py"))
            self.humidifier = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.humidifier)
            spec = importlib.util.spec_from_file_location(
                "_venta_proxy_fixture.number", path.with_name("number.py"))
            self.number = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.number)
            spec = importlib.util.spec_from_file_location(
                "_venta_proxy_fixture.select", path.with_name("select.py"))
            self.select = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.select)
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

    async def test_cached_child_cannot_accept_commands_when_root_disconnects(self):
        proxy, _, call, child = self.live_proxy()
        root = types.SimpleNamespace(state="on")
        proxy.hass.states.get = lambda entity: root if entity == "humidifier.venta" else child
        self.assertTrue(proxy.available)
        for unavailable in ("unavailable", "unknown", None):
            with self.subTest(unavailable=unavailable):
                proxy.hass.states.get = lambda entity: (
                    (types.SimpleNamespace(state=unavailable) if unavailable else None)
                    if entity == "humidifier.venta" else child)
                self.assertFalse(proxy.available)
                with self.assertRaisesRegex(RuntimeError, "transport unavailable"):
                    await proxy.call("turn_on")
        call.assert_not_awaited()
        root.state = "off"  # Connected but deliberately off.
        proxy.hass.states.get = lambda entity: root if entity == "humidifier.venta" else child
        self.assertTrue(proxy.available)
        await proxy.call("turn_on")
        call.assert_awaited_once()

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


    def humidity_fixture(self, power):
        root = self.row("humidifier.venta")
        entry = types.SimpleNamespace(data=self.entry.data, entry_id="test")
        device = self.humidifier.VentaHumidifier(entry, root)
        call = AsyncMock()
        record = types.SimpleNamespace(state=power, attributes={"humidity": 55})
        registry = {root.entity_id: root}
        device.hass = types.SimpleNamespace(async_get=registry.get,
            states=types.SimpleNamespace(get=lambda _: record),
            services=types.SimpleNamespace(async_call=call))
        return device, call, record, registry

    async def test_humidity_requires_readback_and_never_switches_power(self):
        device, call, record, _ = self.humidity_fixture("off")
        with patch.object(self.proxy, "_READBACK_TIMEOUT", 0.02):
            with self.assertRaisesRegex(RuntimeError, "did not confirm"):
                await device.async_set_humidity(56)
        call.assert_awaited_once_with("humidifier", "set_humidity",
            {"entity_id": device.source, "humidity": 56}, blocking=True)
        self.assertEqual((record.state, record.attributes["humidity"]), ("off", 55))

    async def test_humidity_waits_for_delayed_confirmation(self):
        device, call, record, _ = self.humidity_fixture("on")
        async def change_state(*args, **kwargs):
            asyncio.get_running_loop().call_later(
                0.01, record.attributes.update, {"humidity": 56})
        call.side_effect = change_state
        await device.async_set_humidity(56)
        self.assertEqual(record.attributes["humidity"], 56)
        call.assert_awaited_once()

    async def test_humidity_rejects_replaced_source_after_dispatch(self):
        device, call, record, registry = self.humidity_fixture("on")
        async def replace_source(*args, **kwargs):
            registry[device.source].unique_id = "replacement"
            record.attributes["humidity"] = 56
        call.side_effect = replace_source
        with self.assertRaisesRegex(RuntimeError, "transport unavailable"):
            await device.async_set_humidity(56)
        call.assert_awaited_once()


    def number_fixture(self):
        root, source = self.row("humidifier.venta"), self.row("number.venta_setpoint")
        entry = types.SimpleNamespace(data=self.entry.data, entry_id="test")
        device = self.number.VentaEntity(entry, source, root)
        call = AsyncMock()
        record = types.SimpleNamespace(state="55", attributes={"min": 30, "max": 70})
        registry = {row.entity_id: row for row in (root, source)}
        device.hass = types.SimpleNamespace(async_get=registry.get,
            states=types.SimpleNamespace(get=lambda entity: (record if entity == source.entity_id else
                                                types.SimpleNamespace(state="on") if entity == root.entity_id else None)),
            services=types.SimpleNamespace(async_call=call))
        return device, call, record, registry

    async def test_number_reports_missing_readback_without_other_writes(self):
        device, call, record, _ = self.number_fixture()
        with patch.object(self.proxy, "_READBACK_TIMEOUT", 0.02):
            with self.assertRaisesRegex(RuntimeError, "did not confirm"):
                await device.async_set_native_value(56)
        call.assert_awaited_once_with("number", "set_value",
            {"entity_id": device.source, "value": 56}, blocking=True)
        self.assertEqual(record.state, "55")

    async def test_number_reads_delayed_numeric_state_from_the_bound_source(self):
        device, call, record, _ = self.number_fixture()
        async def change_state(*args, **kwargs):
            asyncio.get_running_loop().call_later(0.01, setattr, record, "state", "56.0")
        call.side_effect = change_state
        await device.async_set_native_value(56)
        self.assertEqual(device.native_value, 56)
        call.assert_awaited_once()

    async def test_number_rejects_replaced_source_after_dispatch(self):
        device, call, record, registry = self.number_fixture()
        async def replace_source(*args, **kwargs):
            registry[device.source].unique_id = "replacement"
            record.state = "56"
        call.side_effect = replace_source
        with self.assertRaisesRegex(RuntimeError, "transport unavailable"):
            await device.async_set_native_value(56)
        call.assert_awaited_once()

    def select_fixture(self, role, current, options):
        root, source = self.row("humidifier.venta"), self.row("select." + role)
        entry = types.SimpleNamespace(data=self.entry.data, entry_id="test")
        device = self.select.VentaEntity(entry, source, root)
        call = AsyncMock()
        record = types.SimpleNamespace(state=current, attributes={"options": options})
        registry = {row.entity_id: row for row in (root, source)}
        device.hass = types.SimpleNamespace(async_get=registry.get,
            states=types.SimpleNamespace(get=lambda entity: (record if entity == source.entity_id else
                                                types.SimpleNamespace(state="on") if entity == root.entity_id else None)),
            services=types.SimpleNamespace(async_call=call))
        return device, call, record, registry

    async def test_led_select_reports_missing_readback_without_other_writes(self):
        for role, old, target in [("led_brightness", "8", "7"), ("led_color", "AQI", "blue")]:
            with self.subTest(role=role):
                device, call, record, _ = self.select_fixture(role, old, [old, target])
                with patch.object(self.proxy, "_READBACK_TIMEOUT", 0.02):
                    with self.assertRaisesRegex(RuntimeError, "did not confirm"):
                        await device.async_select_option(target)
                call.assert_awaited_once_with("select", "select_option",
                    {"entity_id": device.source, "option": target}, blocking=True)
                self.assertEqual(record.state, old)

    async def test_select_waits_for_delayed_confirmation(self):
        device, call, record, _ = self.select_fixture("speed", "1", ["1", "2"])
        async def change_state(*args, **kwargs):
            asyncio.get_running_loop().call_later(0.01, setattr, record, "state", "2")
        call.side_effect = change_state
        await device.async_select_option("2")
        self.assertEqual(device.current_option, "2")
        call.assert_awaited_once()

    async def test_select_rejects_replaced_source_after_dispatch(self):
        device, call, record, registry = self.select_fixture("led_color", "AQI", ["AQI", "blue"])
        async def replace_source(*args, **kwargs):
            registry[device.source].unique_id = "replacement"
            record.state = "blue"
        call.side_effect = replace_source
        with self.assertRaisesRegex(RuntimeError, "transport unavailable"):
            await device.async_select_option("blue")
        call.assert_awaited_once()

    async def test_mode_reports_unconfirmed_without_power_cycle(self):
        device, call, record, _ = self.humidity_fixture("on")
        record.attributes.update(mode="unknown", available_modes=["Auto", "Manual", "Sleep"])
        with patch.object(self.proxy, "_READBACK_TIMEOUT", 0.02):
            with self.assertRaisesRegex(RuntimeError, "did not confirm the requested mode"):
                await device.async_set_mode("Auto")
        call.assert_awaited_once_with("humidifier", "set_mode",
            {"entity_id": device.source, "mode": "Auto"}, blocking=True)
        self.assertEqual((record.state, record.attributes["mode"]), ("on", "unknown"))

    async def test_mode_waits_for_delayed_confirmation(self):
        device, call, record, _ = self.humidity_fixture("on")
        record.attributes.update(mode="Manual", available_modes=["Auto", "Manual", "Sleep"])
        async def change_state(*args, **kwargs):
            asyncio.get_running_loop().call_later(
                0.01, record.attributes.update, {"mode": "Sleep"})
        call.side_effect = change_state
        await device.async_set_mode("Sleep")
        self.assertEqual(device.mode, "Sleep")
        call.assert_awaited_once()

    async def test_mode_ignores_reply_after_source_is_replaced(self):
        device, call, record, registry = self.humidity_fixture("on")
        record.attributes.update(mode="Manual", available_modes=["Auto", "Manual", "Sleep"])
        async def replace_source(*args, **kwargs):
            registry[device.source].unique_id = "replacement"
            record.attributes["mode"] = "Auto"
        call.side_effect = replace_source
        with self.assertRaisesRegex(RuntimeError, "transport unavailable"):
            await device.async_set_mode("Auto")
        call.assert_awaited_once()
