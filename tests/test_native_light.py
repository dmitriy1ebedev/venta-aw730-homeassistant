"""Prove native LED service routing and binding guards without HA hardware."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch


class NativeLightTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        def mod(name, **attrs):
            m = types.ModuleType(name)
            m.__dict__.update(attrs)
            return m
        def ns(**kwargs):
            return types.SimpleNamespace(**kwargs)
        self.root = ns(unique_id="local_fixture_1", platform="localtuya", disabled_by=None)
        self.rows = {"switch": [ns(entity_id="switch.led", unique_id="local_fixture_114")],
                     "select": [ns(entity_id="select.brightness", unique_id="local_fixture_106"),
                                ns(entity_id="select.fan", unique_id="local_fixture_105")]}
        modules = {
            "homeassistant.components.light": mod("light", ATTR_BRIGHTNESS="brightness",
                LightEntity=object, ColorMode=ns(BRIGHTNESS="brightness")),
            "homeassistant.exceptions": mod("errors", HomeAssistantError=RuntimeError),
            "homeassistant.helpers.event": mod("events", async_track_state_change_event=lambda *a: None),
            "fixture.native_runtime": mod("native_runtime", DOMAIN="venta", device_info=lambda e: None),
            "fixture.proxy": mod("proxy", sources=lambda h,e,d: self.rows[d],
                source_root=lambda h,e: self.root),
        }
        base = Path(__file__).resolve().parents[1] / "custom_components" / "venta_homekit_native"
        for name in ("model_profiles", "light"):
            spec = importlib.util.spec_from_file_location("fixture." + name, base / (name + ".py"))
            module = importlib.util.module_from_spec(spec)
            with patch.dict(sys.modules, modules):
                spec.loader.exec_module(module)
            modules["fixture." + name] = module
        self.platform = module
        self.entry = ns(entry_id="entry", data={"humidifier_entity":"humidifier.venta"})
        self.legacy = {"humidifier_entity":"humidifier.venta", "led_entity":"switch.led",
                       "brightness_entity":"select.brightness", "fan_entity":"select.fan"}
        self.states = {"humidifier.venta":ns(state="off"),
                       "switch.led":ns(state="off"),
                       "select.brightness":ns(state="8", attributes={"options": list(module.LEVELS)})}
        self.call = AsyncMock()
        self.hass = ns(data={"venta":{"legacy_yaml":self.legacy}}, states=self.states,
                       services=ns(async_call=self.call))

    async def entity(self):
        found = []
        await self.platform.async_setup_entry(self.hass, self.entry, found.extend)
        self.assertEqual(len(found), 1)
        found[0].hass = self.hass
        return found[0]

    async def test_level_controls_only_bound_led_and_select(self):
        light = await self.entity()
        self.assertTrue(light.available)
        self.assertEqual(light.brightness, 255)
        async def report_state(domain, service, data, **kwargs):
            entity = data["entity_id"]
            self.states[entity].state = (
                data["option"] if domain == "select" else
                "on" if service == "turn_on" else "off"
            )
        self.call.side_effect = report_state
        await light.async_turn_on(brightness=128)
        self.assertEqual([x.args for x in self.call.await_args_list],
            [("switch","turn_on",{"entity_id":"switch.led"}),
             ("select","select_option",{"entity_id":"select.brightness","option":"4"})])
        self.assertTrue(light.is_on)
        self.assertEqual(light.brightness, 128)
        await light.async_turn_off()
        self.assertFalse(light.is_on)
        self.assertEqual(self.call.await_args.args, ("switch","turn_off",{"entity_id":"switch.led"}))

    async def test_unconfirmed_led_power_stops_before_writing_brightness(self):
        light = await self.entity()
        with patch.object(self.platform, "_READBACK_TIMEOUT", 0.015, create=True):
            with self.assertRaisesRegex(RuntimeError, "did not confirm LED power"):
                await light.async_turn_on(brightness=128)
        self.call.assert_awaited_once_with(
            "switch", "turn_on", {"entity_id": "switch.led"}, blocking=True,
        )

    async def test_unconfirmed_led_brightness_reports_failure_without_retry(self):
        light = await self.entity()
        self.states["switch.led"].state = "on"
        with patch.object(self.platform, "_READBACK_TIMEOUT", 0.015, create=True):
            with self.assertRaisesRegex(RuntimeError, "did not confirm LED brightness"):
                await light.async_turn_on(brightness=128)
        self.call.assert_awaited_once_with(
            "select", "select_option", {"entity_id": "select.brightness", "option": "4"},
            blocking=True,
        )

    async def test_missing_binding_or_unknown_options_fail_closed(self):
        light = await self.entity()
        self.states["select.brightness"].attributes["options"] = ["unsupported"]
        self.assertFalse(light.available)
        with self.assertRaises(RuntimeError):
            await light.async_turn_on(brightness=128)
        self.rows["switch"] = []
        found = []
        await self.platform.async_setup_entry(self.hass, self.entry, found.extend)
        self.assertFalse(found)
        self.call.assert_not_awaited()

    async def test_rebound_registry_never_receives_old_command(self):
        light = await self.entity()
        self.legacy["humidifier_entity"] = "humidifier.other"
        with self.assertRaises(RuntimeError):
            await light.async_turn_off()
        self.call.assert_not_awaited()

    async def test_cold_start_uses_exact_aw730_datapoints_without_legacy_runtime(self):
        del self.hass.data["venta"]
        light = await self.entity()
        self.assertEqual((light.power, light.level), ("switch.led", "select.brightness"))
        self.rows["select"][0].unique_id = "local_other_106"
        with self.assertRaises(RuntimeError):
            await light.async_turn_on()
        self.call.assert_not_awaited()

    async def test_root_disconnect_blocks_led_even_with_cached_ready_helpers(self):
        light = await self.entity()
        self.states["humidifier.venta"] = types.SimpleNamespace(state="unavailable")
        self.assertFalse(light.available)
        with self.assertRaisesRegex(RuntimeError, "transport unavailable"):
            await light.async_turn_off()
        self.call.assert_not_awaited()
        self.states["humidifier.venta"].state = "off"
        self.assertTrue(light.available)
        await light.async_turn_off()
        self.call.assert_awaited_once()

    async def test_ambiguous_dp_or_conflicting_legacy_never_registers_light(self):
        self.rows["switch"].append(types.SimpleNamespace(
            entity_id="switch.ambiguous", unique_id="local_fixture_114"))
        self.assertIsNone(self.platform.find_bindings(self.hass, self.entry))
        self.rows["switch"].pop()
        self.legacy["brightness_entity"] = "select.fan"
        self.assertIsNone(self.platform.find_bindings(self.hass, self.entry))
