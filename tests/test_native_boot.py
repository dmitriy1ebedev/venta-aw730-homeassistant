"""Cold startup recovery for exact native-only Venta entries."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch


class NativeBootTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        def mod(name, **attrs):
            m = types.ModuleType(name)
            m.__dict__.update(attrs)
            return m
        helpers = mod("homeassistant.helpers",
            entity_registry=mod("entity_registry"))
        states = types.SimpleNamespace(NOT_LOADED=object(), LOADED=object(),
                                     SETUP_RETRY=object())
        self.states = states
        modules = {
            "homeassistant.config_entries": mod("config_entries", ConfigEntryState=states),
            "homeassistant.const": mod("const", EVENT_HOMEASSISTANT_STARTED="started"),
            "homeassistant.core": mod("core", callback=lambda f: f),
            "homeassistant.exceptions": mod("exceptions", ConfigEntryNotReady=RuntimeError),
            "homeassistant.helpers": helpers,
            "homeassistant.helpers.device_registry": mod("device_registry", DeviceInfo=dict),
        }
        target = (Path(__file__).resolve().parents[1] / "custom_components"
                   / "venta_homekit_native" / "native_runtime.py")
        # Load as a submodule of a synthetic package so the runtime's relative
        # imports (e.g. .source_pin) resolve exactly as they do inside Home Assistant.
        package = types.ModuleType("native_boot_fixture")
        package.__path__ = [str(target.parent)]
        modules["native_boot_fixture"] = package
        spec = importlib.util.spec_from_file_location("native_boot_fixture.native_runtime", target)
        self.runtime = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(self.runtime)

    async def test_only_not_loaded_enabled_native_entries_are_started(self):
        def entry(name, *, native=True, state=None, disabled=None):
            return types.SimpleNamespace(entry_id=name, data={"native_only":native},
                state=state or self.states.NOT_LOADED, disabled_by=disabled)
        start = AsyncMock(return_value=True)
        entries = [entry("native"), entry("legacy",native=False),
                   entry("disabled",disabled="user"), entry("running",state=self.states.LOADED),
                   entry("retry",state=self.states.SETUP_RETRY)]
        hass = types.SimpleNamespace(config_entries=types.SimpleNamespace(
            async_entries=lambda domain: entries if domain == "venta_homekit_native" else [],
            async_setup=start))
        await self.runtime.async_start_unloaded_native_entries(hass)
        start.assert_awaited_once_with("native")

    async def test_boot_listener_is_installed_once_and_does_not_run_early(self):
        setup = AsyncMock(return_value=True)
        listener = Mock(return_value=Mock())
        hass = types.SimpleNamespace(data={}, is_running=False,
            bus=types.SimpleNamespace(async_listen_once=listener),
            config_entries=types.SimpleNamespace(async_entries=lambda _: [], async_setup=setup))
        self.runtime.schedule_native_boot(hass)
        self.runtime.schedule_native_boot(hass)
        listener.assert_called_once()
        self.assertEqual(listener.call_args.args[0], "started")
        setup.assert_not_awaited()

    async def test_native_service_reports_only_one_loaded_source(self):
        class Registry:
            def __init__(self):
                self.handlers = {}

            def has_service(self, domain, service):
                return (domain, service) in self.handlers

            def async_register(self, domain, service, handler, *, supports_response):
                self.handlers[domain, service] = handler, supports_response

        registry = Registry()
        entry = types.SimpleNamespace(
            domain=self.runtime.DOMAIN, disabled_by=None, state=self.states.LOADED,
            data={"native_only": True, "humidifier_entity": "humidifier.private"},
        )
        entries = [entry]
        hass = types.SimpleNamespace(services=registry, config_entries=types.SimpleNamespace(
            async_entries=lambda domain: (entries if domain == self.runtime.DOMAIN else [
                types.SimpleNamespace(state="loaded")
            ]),
        ))
        response_type = object()
        collector = AsyncMock(return_value={
            "profile": "native_only", "source_binding": "registered",
            "source_state": "unavailable", "opaque_id": "never-export-this",
        })
        with patch.object(self.runtime, "async_get_config_entry_diagnostics", collector):
            self.runtime.register_native_diagnostics(hass, response_type)
            handler, supports = registry.handlers[self.runtime.DOMAIN, "log_diagnostics"]
            self.runtime.register_native_diagnostics(hass, response_type)
            self.assertIs(registry.handlers[self.runtime.DOMAIN, "log_diagnostics"][0], handler)
            self.assertIs(supports, response_type)
            response = await handler(None)
            self.assertEqual(response["schema"], 1)
            self.assertEqual(response["configuration"], "complete")
            self.assertEqual(response["humidifier"], "unavailable")
            self.assertEqual(response["localtuya"], "loaded")
            self.assertEqual(response["recommendation"], "check_localtuya_connection_logs")
            self.assertNotIn("never-export-this", repr(response))
            self.assertNotIn("humidifier.private", repr(response))
            collector.assert_awaited_once_with(hass, entry)
            entries.append(entry)
            ambiguous = await handler(None)
            self.assertEqual(ambiguous["schema"], 1)
            self.assertEqual(ambiguous["configuration"], "incomplete")
            self.assertEqual(ambiguous["humidifier"], "unknown")
            self.assertEqual(ambiguous["recommendation"], "review_venta_configuration")
            entries.clear()
            self.assertEqual((await handler(None))["configuration"], "incomplete")
            collector.assert_awaited_once()
