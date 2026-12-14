"""V140-10: hidden QR wizard steps with a fake client; nothing is saved or contacted."""
import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "venta_homekit_native"
DOMAIN = "venta_homekit_native"
PACKAGE = "venta_qr_flow_test_package"
PAYLOAD = "tuyaSmart--qrLogin?token=QR-FLOW-PAYLOAD-1"


class FakeConfigFlow:
    def __init_subclass__(cls, domain=None, **kwargs):
        super().__init_subclass__(**kwargs)

    def __init__(self):
        self.existing_entries = []
        self.unique_id = None

    def _async_current_entries(self):
        return self.existing_entries

    def async_show_form(self, *, step_id, data_schema, errors, description_placeholders=None):
        return {"type": "form", "step_id": step_id, "schema": data_schema, "errors": errors,
                "placeholders": description_placeholders}

    def async_show_menu(self, *, step_id, menu_options):
        return {"type": "menu", "step_id": step_id, "menu_options": menu_options}

    def async_abort(self, *, reason):
        return {"type": "abort", "reason": reason}

    def async_create_entry(self, *, title, data):
        return {"type": "create_entry", "title": title, "data": data}


class Client:
    def __init__(self, qa, polls=(), start_error=None):
        self.qa, self.polls, self.start_error, self.calls = qa, list(polls), start_error, []

    def start(self):
        if self.start_error:
            raise self.start_error
        return self.qa.QrChallenge("c-1", self.qa.Secret(PAYLOAD), 120.0)

    def poll(self, challenge_id):
        self.calls.append("poll")
        return self.polls.pop(0) if self.polls else self.qa.PollResult("pending")

    def cancel(self, challenge_id):
        self.calls.append("cancel")


class QrFlowTests(unittest.TestCase):
    def setUp(self):
        pkg = types.ModuleType(PACKAGE)
        pkg.__path__ = [str(INTEGRATION)]
        pkg.DOMAIN = DOMAIN
        ha = types.ModuleType("homeassistant")
        ha.__path__ = []
        ha_config = types.ModuleType("homeassistant.config_entries")
        ha_config.ConfigFlow = FakeConfigFlow
        ha_config.OptionsFlow = FakeConfigFlow
        ha.config_entries = ha_config
        ha_core = types.ModuleType("homeassistant.core")
        ha_core.callback = lambda fn: fn
        ha.core = ha_core
        helpers = types.ModuleType("homeassistant.helpers")
        helpers.__path__ = []
        registry = types.ModuleType("homeassistant.helpers.entity_registry")
        registry.async_get = lambda hass: hass.registry
        registry.async_entries_for_device = lambda reg, device: []
        helpers.entity_registry = registry
        ha.helpers = helpers
        vol = types.ModuleType("voluptuous")
        vol.Schema = lambda schema: schema
        vol.Required = lambda key, default=None: key
        vol.Optional = lambda key, default=None: key
        vol.In = lambda values: values
        modules = {
            PACKAGE: pkg, "homeassistant": ha, "homeassistant.config_entries": ha_config,
            "homeassistant.core": ha_core, "homeassistant.helpers": helpers,
            "homeassistant.helpers.entity_registry": registry, "voluptuous": vol,
        }
        mocked = patch.dict(sys.modules, modules)
        mocked.start()
        self.addCleanup(mocked.stop)
        spec = importlib.util.spec_from_file_location(PACKAGE + ".config_flow",
                                                      INTEGRATION / "config_flow.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.module = module
        self.qa = sys.modules[PACKAGE + ".qr_auth"]

        async def run_in_executor(fn, *args):
            return fn(*args)

        self.hass = SimpleNamespace(
            data={}, registry=SimpleNamespace(entities={}, async_get=lambda key: None),
            config_entries=SimpleNamespace(async_entries=lambda domain: []),
            async_add_executor_job=run_in_executor,
        )
        self.flow = module.VentaConfigFlow()
        self.flow.hass = self.hass

    def run_flow(self, coro):
        return asyncio.run(coro)

    def step(self, name, user_input=None):
        return self.run_flow(getattr(self.flow, name)(user_input))

    def register(self, client):
        self.hass.data[DOMAIN] = {"qr_client_factory": lambda: client}
        return client

    def devices(self):
        qa = self.qa
        return (qa.DiscoveredDevice("bf-1", "Venta AW730", "pid", "AW730", qa.Secret("DEVICE-KEY-1")),
                qa.DiscoveredDevice("bf-2", "Venta Kitchen"))

    def confirmed(self):
        return self.qa.PollResult("confirmed", self.devices())

    def test_step_is_unavailable_without_a_registered_client(self):
        self.assertEqual(self.step("async_step_qr"), {"type": "abort", "reason": "qr_unavailable"})
        self.assertEqual(self.step("async_step_qr_pick"),
                         {"type": "abort", "reason": "qr_unavailable"})

    def test_step_is_unavailable_when_already_installed(self):
        self.register(Client(self.qa))
        self.flow.existing_entries = [object()]
        self.assertEqual(self.step("async_step_qr")["reason"], "qr_unavailable")

    def test_normal_wizard_is_not_changed(self):
        self.register(Client(self.qa))
        result = self.step("async_step_user")
        self.assertNotEqual(result.get("step_id"), "qr")
        self.assertNotIn("qr", result.get("menu_options", []))

    def test_shows_qr_then_reports_pending(self):
        client = self.register(Client(self.qa))
        first = self.step("async_step_qr")
        self.assertEqual((first["type"], first["step_id"]), ("form", "qr"))
        self.assertEqual(first["placeholders"], {"qr_payload": PAYLOAD})
        pending = self.step("async_step_qr", {})
        self.assertEqual(pending["step_id"], "qr")
        self.assertEqual(pending["errors"], {"base": "qr_not_confirmed"})
        self.assertEqual(client.calls, ["poll"])

    def test_confirmed_leads_to_pick_and_never_creates_an_entry(self):
        self.register(Client(self.qa, [self.confirmed()]))
        self.step("async_step_qr")
        pick = self.step("async_step_qr", {})
        self.assertEqual((pick["type"], pick["step_id"]), ("form", "qr_pick"))
        self.assertEqual(pick["schema"]["device"], {"bf-1": "Venta AW730", "bf-2": "Venta Kitchen"})
        self.assertIsNone(self.flow._qr_payload)
        self.assertNotIn(PAYLOAD, repr(pick))
        self.assertNotIn("DEVICE-KEY-1", repr(pick))
        done = self.step("async_step_qr_pick", {"device": "bf-1"})
        self.assertEqual(done, {"type": "abort", "reason": "qr_handoff_pending"})

    def test_pick_rejects_unknown_device(self):
        self.register(Client(self.qa, [self.confirmed()]))
        self.step("async_step_qr")
        self.step("async_step_qr", {})
        bad = self.step("async_step_qr_pick", {"device": "other"})
        self.assertEqual((bad["type"], bad["step_id"]), ("form", "qr_pick"))
        self.assertEqual(bad["errors"], {"device": "invalid_qr_device"})

    def test_cancel_aborts_and_cancels_remote(self):
        client = self.register(Client(self.qa))
        self.step("async_step_qr")
        result = self.step("async_step_qr", {"cancel": True})
        self.assertEqual(result, {"type": "abort", "reason": "qr_cancelled"})
        self.assertIn("cancel", client.calls)
        self.assertIsNone(self.flow._qr_payload)

    def test_expired_and_denied_abort_and_drop_payload(self):
        for status, reason in (("expired", "qr_expired"), ("denied", "qr_denied")):
            with self.subTest(status=status):
                self.setUp()
                self.register(Client(self.qa, [self.qa.PollResult(status)]))
                self.step("async_step_qr")
                result = self.step("async_step_qr", {})
                self.assertEqual(result, {"type": "abort", "reason": reason})
                self.assertIsNone(self.flow._qr_payload)

    def test_confirmed_without_devices_aborts(self):
        self.register(Client(self.qa, [self.qa.PollResult("confirmed", ())]))
        self.step("async_step_qr")
        self.assertEqual(self.step("async_step_qr", {})["reason"], "qr_no_devices")

    def test_start_errors_map_to_reasons_without_provider_text(self):
        qa = self.qa
        for error, reason in ((qa.QrError("region_unsupported"), "qr_region_unsupported"),
                              (RuntimeError(PAYLOAD), "qr_failed")):
            with self.subTest(reason=reason):
                self.setUp()
                self.register(Client(qa, start_error=error))
                result = self.step("async_step_qr")
                self.assertEqual(result, {"type": "abort", "reason": reason})
                self.assertNotIn(PAYLOAD, repr(result))

    def test_closed_session_never_renders_an_empty_form(self):
        self.register(Client(self.qa, [self.confirmed()]))
        self.step("async_step_qr")
        self.step("async_step_qr", {})
        self.assertEqual(self.step("async_step_qr")["reason"], "qr_unavailable")


if __name__ == "__main__":
    unittest.main()
