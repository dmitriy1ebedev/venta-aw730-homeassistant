"""Offline tests for the Venta UI wizard with synthetic HA registries only."""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "venta_homekit_native"
DOMAIN = "venta_homekit_native"


def entity(name, *, device="venta-device", config="localtuya-config",
           device_class=None, disabled=None):
    return SimpleNamespace(
        entity_id=name, device_id=device, config_entry_id=config,
        unique_id=f"synthetic-{name}", name=None, original_name=None,
        platform="localtuya", device_class=device_class,
        original_device_class=None, disabled_by=disabled, hidden_by=None,
    )


class FakeConfigFlow:
    """Enough of HA's flow contract for deterministic offline testing."""

    def __init_subclass__(cls, domain=None, **kwargs):
        super().__init_subclass__(**kwargs)

    def __init__(self):
        self.existing_entries = []
        self.unique_id = None

    def _async_current_entries(self):
        return self.existing_entries

    async def async_set_unique_id(self, unique_id):
        self.unique_id = unique_id

    def _abort_if_unique_id_configured(self):
        if self.existing_entries:
            raise AssertionError("duplicate entry must be rejected sooner")

    def _get_reconfigure_entry(self):
        return self.reconfigure_entry

    def _abort_if_unique_id_mismatch(self):
        if self.unique_id != self.reconfigure_entry.unique_id:
            raise AssertionError("reconfigure must never switch humidifiers")

    def async_show_form(self, *, step_id, data_schema, errors):
        return {
            "type": "form", "step_id": step_id,
            "schema": data_schema, "errors": errors,
        }

    def async_show_menu(self, *, step_id, menu_options):
        return {"type": "menu", "step_id": step_id, "menu_options": menu_options}

    def async_abort(self, *, reason):
        return {"type": "abort", "reason": reason}

    def async_create_entry(self, *, title, data):
        return {"type": "create_entry", "title": title, "data": data}


class VentaFlowTests(unittest.TestCase):
    def setUp(self):
        pkg = types.ModuleType("venta_flow_test_package")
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
        registry_module = types.ModuleType("homeassistant.helpers.entity_registry")
        registry_module.async_get = lambda hass: hass.registry
        registry_module.async_entries_for_device = (
            lambda registry, device: [
                e for e in registry.entities.values()
                if e.device_id == device
            ]
        )
        helpers.entity_registry = registry_module
        ha.helpers = helpers

        vol = types.ModuleType("voluptuous")
        vol.Schema = lambda schema: schema
        vol.Required = lambda key, default=None: key
        vol.Optional = lambda key, default=None: key
        vol.In = lambda values: values

        modules = {
            pkg.__name__: pkg,
            "homeassistant": ha,
            "homeassistant.config_entries": ha_config,
            "homeassistant.core": ha_core,
            "homeassistant.helpers": helpers,
            "homeassistant.helpers.entity_registry": registry_module,
            "voluptuous": vol,
        }
        mocked = patch.dict(sys.modules, modules)
        mocked.start()
        self.addCleanup(mocked.stop)
        spec = importlib.util.spec_from_file_location(
            pkg.__name__ + ".config_flow", INTEGRATION / "config_flow.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.module = module

        self.entities = {
            item.entity_id: item for item in [
                entity("humidifier.venta_fixture"),
                entity("select.fan_speed"),
                entity("select.led_brightness"),
                entity("switch.led_power"),
                entity("sensor.temp", device_class="temperature"),
                entity("sensor.humidity", device_class="humidity"),
            ]
        }
        self.bridges = [
            SimpleNamespace(
                entry_id="existing-bridge",
                title="Existing HomeKit Bridge",
                options={
                    "mode": "bridge",
                    "filter": {"include_entities": ["humidifier.venta_fixture"]},
                },
            )
        ]
        self.hass = SimpleNamespace(
            data={},
            registry=SimpleNamespace(
                entities=self.entities,
                async_get=lambda key: self.entities.get(key),
            ),
            config_entries=SimpleNamespace(
                async_entries=lambda domain: (
                    self.bridges if domain == "homekit" else []
                ),
            ),
        )
        self.entry_updates = []

        def update_entry(entry, *, data, options):
            self.entry_updates.append((entry, dict(data), dict(options)))
            entry.data = data
            entry.options = options

        self.hass.config_entries.async_update_entry = update_entry
        self.flow = self.module.VentaConfigFlow()
        self.flow.hass = self.hass
        self.mapping = {
            "fan_entity": "select.fan_speed",
            "led_entity": "switch.led_power",
            "brightness_entity": "select.led_brightness",
            "temperature_entity": "sensor.temp",
            "humidity_entity": "sensor.humidity",
        }

    def run_flow(self, coro):
        return asyncio.run(coro)

    def choose_device(self):
        return self.run_flow(self.flow.async_step_user({
            "humidifier_entity": "humidifier.venta_fixture",
            "bridge_entry_id": "existing-bridge",
        }))

    def test_start_offers_existing_device_and_bridge(self):
        r = self.run_flow(self.flow.async_step_user())
        self.assertEqual((r["type"], r["step_id"]), ("form", "user"))
        self.assertEqual(
            list(r["schema"]["humidifier_entity"]), ["humidifier.venta_fixture"]
        )
        self.assertNotIn("bridge_entry_id", r["schema"])
        legacy = self.run_flow(self.flow.async_step_legacy_bridge())
        self.assertEqual(legacy["schema"]["bridge_entry_id"]["existing-bridge"],
                         "Existing HomeKit Bridge")

    def test_native_setup_without_bridge(self):
        self.bridges.clear()
        self.assertEqual(self.run_flow(self.flow.async_step_user())["type"], "form")
        result = self.run_flow(self.flow.async_step_user({
            "humidifier_entity": "humidifier.venta_fixture",
        }))
        self.assertEqual(result["type"], "create_entry")
        self.assertTrue(result["data"]["native_only"])
        self.assertNotIn("bridge_entry_id", result["data"])

    def test_confirmed_native_binding_survives_reload_without_retargeting(self):
        name = "humidifier.venta_fixture"
        self.run_flow(self.flow.async_step_user())
        result = self.run_flow(self.flow.async_step_user({"humidifier_entity": name}))
        self.assertRegex(result["data"].get("native_source_pin", ""), r"^[0-9a-f]{64}$")
        self.assertNotIn(self.entities[name].unique_id, repr(result["data"]))

    def test_native_start_refuses_reused_entity_id_but_keeps_legacy_compatibility(self):
        class NotReady(RuntimeError):
            pass

        def fake(name, **attrs):
            m = types.ModuleType(name)
            m.__dict__.update(attrs)
            return m

        ha_config = sys.modules["homeassistant.config_entries"]
        self.addCleanup(delattr, ha_config, "ConfigEntryState")
        ha_config.ConfigEntryState = SimpleNamespace(NOT_LOADED="not_loaded")
        modules = {
            "homeassistant.const": fake("homeassistant.const", EVENT_HOMEASSISTANT_STARTED="started"),
            "homeassistant.exceptions": fake("homeassistant.exceptions", ConfigEntryNotReady=NotReady),
            "homeassistant.helpers.device_registry": fake(
                "homeassistant.helpers.device_registry", DeviceInfo=lambda **kw: kw),
        }
        name = "humidifier.venta_fixture"
        self.run_flow(self.flow.async_step_user())
        data = self.run_flow(self.flow.async_step_user({"humidifier_entity": name}))["data"]
        # The independent malformed-pin check must fail closed even when a
        # fixture has the same entity_id and a valid LocalTuya registry row.
        entry = SimpleNamespace(data={**data, "native_source_pin": ""})
        forwarded = []

        async def forward(value, platforms):
            forwarded.append(tuple(platforms))

        self.hass.config_entries.async_forward_entry_setups = forward
        with patch.dict(sys.modules, modules):
            spec = importlib.util.spec_from_file_location(
                self.module.__package__ + ".native_runtime", INTEGRATION / "native_runtime.py")
            runtime = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(runtime)
            with self.assertRaises(NotReady):
                self.run_flow(runtime.async_setup_native(self.hass, entry))
            self.assertEqual(forwarded, [])
            entry.data = data
            self.assertTrue(self.run_flow(runtime.async_setup_native(self.hass, entry)))
            self.assertEqual(forwarded, [runtime.NATIVE_PLATFORMS])
            self.entities[name] = entity(name, device="replacement-washer")
            with self.assertRaises(NotReady):
                self.run_flow(runtime.async_setup_native(self.hass, entry))
            self.assertEqual(len(forwarded), 1)
            entry.data = {"humidifier_entity": name, "native_only": True}
            self.assertTrue(self.run_flow(runtime.async_setup_native(self.hass, entry)))
            self.assertEqual(len(forwarded), 2)

    def test_native_choices_show_names_and_keep_separate_identifiers(self):
        a = self.entities["humidifier.venta_fixture"]
        a.name = "Living room"
        a.original_name = "Ignored source name"
        b = entity("humidifier.second", device="different-fixture")
        b.original_name = "Bedroom"
        self.entities[b.entity_id] = b
        c = entity("humidifier.unbound")
        c.unique_id = ""
        self.entities[c.entity_id] = c
        options = self.run_flow(self.flow.async_step_user())["schema"]["humidifier_entity"]
        self.assertEqual(options, {a.entity_id: "Living room", b.entity_id: "Bedroom"})
        b.name = "LIVING ROOM"
        options = self.run_flow(self.flow.async_step_user())["schema"]["humidifier_entity"]
        self.assertEqual(options[a.entity_id], "Living room (humidifier.venta_fixture)")
        self.assertEqual(options[b.entity_id], "LIVING ROOM (humidifier.second)")

    def test_native_creation_requires_review_after_binding_changes(self):
        name = "humidifier.venta_fixture"
        self.run_flow(self.flow.async_step_user())
        self.entities[name].device_id = "fresh-different-device"
        r = self.run_flow(self.flow.async_step_user({"humidifier_entity": name}))
        self.assertEqual(r["errors"], {"humidifier_entity": "source_changed_review"})
        self.assertIsNone(self.flow.unique_id)
        self.assertEqual(self.run_flow(self.flow.async_step_user(
            {"humidifier_entity": name}
        ))["type"], "create_entry")

    def test_native_creation_rechecks_binding_after_await(self):
        name = "humidifier.venta_fixture"
        self.run_flow(self.flow.async_step_user())

        async def change_while_resolving(_):
            self.entities[name].unique_id = "new-source"

        with patch.object(self.flow, "async_set_unique_id", side_effect=change_while_resolving):
            result = self.run_flow(self.flow.async_step_user({"humidifier_entity": name}))
        self.assertEqual(result["errors"], {"humidifier_entity": "source_changed_review"})

    def test_explicit_selection_creates_one_entry_without_device_commands(self):
        self.assertEqual(self.choose_device()["step_id"], "entities")
        result = self.run_flow(self.flow.async_step_entities(self.mapping))
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["bridge_entry_id"], "existing-bridge")
        self.assertEqual(result["data"]["fan_entity"], "select.fan_speed")
        self.assertEqual(self.flow.unique_id, "humidifier.venta_fixture")

    def test_first_setup_offers_template_preparation_and_rechecks_afterwards(self):
        fixture = self.entities.pop("humidifier.venta_fixture")
        calls = []

        async def run_in_executor(function, config_dir):
            calls.append(config_dir)
            return "installed"

        self.hass.config = SimpleNamespace(config_dir="/fake/config")
        self.hass.async_add_executor_job = run_in_executor
        self.assertEqual(self.run_flow(self.flow.async_step_user())["step_id"],
                         "prepare_template")
        self.assertFalse(calls)
        self.assertEqual(
            self.run_flow(self.flow.async_step_prepare_template({}))["step_id"],
            "template_ready",
        )
        self.assertEqual(len(calls), 1)
        pending = self.run_flow(self.flow.async_step_template_ready({}))
        self.assertEqual(pending["errors"], {"base": "localtuya_device_not_ready"})
        self.entities[fixture.entity_id] = fixture
        ready = self.run_flow(self.flow.async_step_template_ready({}))
        self.assertEqual(ready["step_id"], "user")
        self.assertIn("confirm_aw730", ready["schema"])
        result = self.run_flow(self.flow.async_step_user({"humidifier_entity": fixture.entity_id}))
        self.assertEqual(result["errors"], {"confirm_aw730": "aw730_confirmation_required"})
        result = self.run_flow(self.flow.async_step_user(
            {"humidifier_entity": fixture.entity_id, "confirm_aw730": True}))
        self.assertEqual(result["data"]["humidifier_entity"], fixture.entity_id)
        self.assertEqual(len(calls), 1)

    def test_first_setup_can_prepare_new_washer_when_another_humidifier_exists(self):
        async def run_in_executor(function, config_dir):
            return "installed"

        self.hass.config = SimpleNamespace(config_dir="/fake/config")
        self.hass.async_add_executor_job = run_in_executor
        form = self.run_flow(self.flow.async_step_user())
        self.assertIn("add_new_device", form["schema"])
        self.assertEqual(self.run_flow(self.flow.async_step_user(
            {"add_new_device": True}))["step_id"], "prepare_template")
        self.assertEqual(self.run_flow(self.flow.async_step_prepare_template({}))["step_id"],
                         "template_ready")
        result = self.run_flow(self.flow.async_step_template_ready({}))
        self.assertEqual(result["errors"], {"base": "localtuya_device_not_ready"})
        self.entities["humidifier.new_washer"] = entity(
            "humidifier.new_washer", device="new-washer",
        )
        result = self.run_flow(self.flow.async_step_template_ready({}))
        self.assertEqual(list(result["schema"]["humidifier_entity"]), ["humidifier.new_washer"])
        rejected = self.run_flow(self.flow.async_step_user(
            {"humidifier_entity": "humidifier.venta_fixture"}))
        self.assertEqual(rejected["errors"], {"humidifier_entity": "invalid_humidifier"})
        self.assertIn("confirm_aw730", result["schema"])
        for confirmation in ({}, {"confirm_aw730": False}, {"confirm_aw730": "true"}):
            unconfirmed = self.run_flow(self.flow.async_step_user(
                {"humidifier_entity": "humidifier.new_washer", **confirmation}))
            self.assertEqual(unconfirmed["errors"], {"confirm_aw730": "aw730_confirmation_required"})
        accepted = self.run_flow(self.flow.async_step_user(
            {"humidifier_entity": "humidifier.new_washer", "confirm_aw730": True}))
        self.assertEqual(accepted["data"]["humidifier_entity"], "humidifier.new_washer")

    def test_first_setup_uses_real_template_installer_without_touching_custom_files(self):
        self.entities.pop("humidifier.venta_fixture")

        async def run_in_executor(function, config_dir):
            return await asyncio.to_thread(function, config_dir)

        with tempfile.TemporaryDirectory() as temporary:
            config_dir = Path(temporary)
            self.hass.config = SimpleNamespace(config_dir=temporary)
            self.hass.async_add_executor_job = run_in_executor
            destination = (config_dir / "custom_components" / "localtuya"
                           / "templates" / "venta_aw730.yaml")
            unavailable = self.run_flow(self.flow.async_step_prepare_template({}))
            self.assertEqual(unavailable["errors"], {"base": "template_prepare_failed"})
            self.assertFalse(destination.exists())

            destination.parent.mkdir(parents=True)
            self.assertEqual(self.run_flow(self.flow.async_step_user())["step_id"],
                             "prepare_template")
            self.assertFalse(destination.exists())
            self.assertEqual(
                self.run_flow(self.flow.async_step_prepare_template({}))["step_id"],
                "template_ready",
            )
            self.assertEqual(destination.read_bytes(),
                             (INTEGRATION / "templates" / "venta_aw730.yaml").read_bytes())
            self.assertFalse((config_dir / ".storage").exists())

            custom = b"# User's template stays unchanged\\n"
            destination.write_bytes(custom)
            blocked = self.run_flow(self.flow.async_step_prepare_template({}))
            self.assertEqual(blocked["errors"], {"base": "template_prepare_failed"})
            self.assertEqual(destination.read_bytes(), custom)
            self.assertFalse(self.hass.data)
            self.assertFalse(self.flow.existing_entries)

    def test_template_failure_is_generic_and_creates_no_entry(self):
        self.entities.pop("humidifier.venta_fixture")

        async def fail(*args):
            raise OSError("private config path")

        self.hass.config = SimpleNamespace(config_dir="/fake/config")
        self.hass.async_add_executor_job = fail
        result = self.run_flow(self.flow.async_step_prepare_template({}))
        self.assertEqual(result["errors"], {"base": "template_prepare_failed"})
        self.assertNotIn("private config path", str(result))
        self.assertFalse(self.flow.existing_entries)

    def test_no_existing_homekit_bridge_aborts(self):
        self.bridges.clear()
        self.assertEqual(
            self.run_flow(self.flow.async_step_legacy_bridge())["reason"],
            "homekit_bridge_missing",
        )

    def test_bridge_in_accessory_mode_not_offered(self):
        self.bridges[0].options["mode"] = "accessory"
        self.assertEqual(
            self.run_flow(self.flow.async_step_legacy_bridge())["reason"],
            "homekit_bridge_missing",
        )

    def test_bridge_excluding_humidifier_refused(self):
        self.bridges[0].options["filter"]["include_entities"] = ["light.other"]
        r = self.choose_device()
        self.assertEqual(r["errors"]["bridge_entry_id"],
                         "bridge_excludes_humidifier")

    def test_disappearing_bridge_aborts_before_save(self):
        self.choose_device()
        self.bridges.clear()
        r = self.run_flow(self.flow.async_step_entities(self.mapping))
        self.assertEqual(r["reason"], "bridge_unavailable")

    def test_invalid_user_step_does_not_store_selection(self):
        r = self.run_flow(self.flow.async_step_user({
            "humidifier_entity": "humidifier.different",
            "bridge_entry_id": "missing",
        }))
        self.assertEqual(r["type"], "form")
        self.assertEqual(len(r["errors"]), 2)
        self.assertIsNone(self.flow._humidifier)

    def test_other_device_cannot_be_selected(self):
        self.choose_device()
        self.entities["switch.other_led"] = entity(
            "switch.other_led", device="another-device"
        )
        r = self.run_flow(self.flow.async_step_entities({
            **self.mapping, "led_entity": "switch.other_led",
        }))
        self.assertEqual(r["errors"]["led_entity"], "invalid_entity")

    def test_stale_registry_device_move_is_rechecked(self):
        self.choose_device()
        self.entities["switch.led_power"].device_id = "another-device"
        r = self.run_flow(self.flow.async_step_entities(self.mapping))
        # Role is no longer available at all: fail closed before submission.
        self.assertEqual(r["reason"], "required_entities_missing")

    def test_stale_registry_disappearance_is_rechecked(self):
        self.choose_device()
        self.entities.pop("switch.led_power")
        r = self.run_flow(self.flow.async_step_entities(self.mapping))
        self.assertEqual(r["reason"], "required_entities_missing")

    def test_duplicate_entity_role_rejected(self):
        self.choose_device()
        r = self.run_flow(self.flow.async_step_entities({
            **self.mapping, "brightness_entity": "select.fan_speed"
        }))
        self.assertEqual(r["errors"]["brightness_entity"], "invalid_entity")

    def test_unclassified_sensor_requires_confirmed_review(self):
        self.entities["sensor.temp"].device_class = None
        self.choose_device()
        missing = self.run_flow(self.flow.async_step_entities(self.mapping))
        self.assertEqual(missing["errors"]["temperature_entity"], "invalid_entity")
        confirmed = self.run_flow(self.flow.async_step_entities({
            **self.mapping, "confirm_temperature": True
        }))
        self.assertEqual(confirmed["type"], "create_entry")
        self.assertEqual(confirmed["data"]["confirmed_unclassified"], ["temperature"])

    def test_yaml_existing_patch_prevents_new_config(self):
        self.hass.data[DOMAIN] = {"patched": True}
        self.assertEqual(
            self.run_flow(self.flow.async_step_user())["reason"],
            "single_instance_allowed",
        )

    def test_existing_entry_prevents_duplicate(self):
        self.flow.existing_entries = [object()]
        self.assertEqual(
            self.run_flow(self.flow.async_step_user())["reason"],
            "single_instance_allowed",
        )

    def test_retry_after_bad_selection_is_allowed(self):
        self.choose_device()
        bad = self.run_flow(self.flow.async_step_entities({
            **self.mapping, "led_entity": "switch.missing",
        }))
        self.assertEqual(bad["type"], "form")
        good = self.run_flow(self.flow.async_step_entities(self.mapping))
        self.assertEqual(good["type"], "create_entry")


    def legacy_yaml_fixture(self):
        values = {
            "humidifier_entity": "humidifier.venta_fixture",
            "bridge_title": "Existing HomeKit Bridge",
            "bridge_entry_id": "existing-bridge",
            **self.mapping,
        }
        self.hass.data[DOMAIN] = {
            "patched": True,
            "legacy_yaml": values,
        }
        return values

    def migrate(self, **changes):
        return self.run_flow(self.flow.async_step_migrate_yaml({
            "confirm_backup": True,
            "confirm_remove_yaml_and_restart": True,
            **changes,
        }))

    def test_active_yaml_offers_native_setup_or_explicit_migration(self):
        self.legacy_yaml_fixture()
        r = self.run_flow(self.flow.async_step_user())
        self.assertEqual((r["type"], r["step_id"]), ("menu", "existing_yaml"))
        self.assertEqual(r["menu_options"], ["native_from_legacy", "migrate_yaml"])
        resume = getattr(self.flow, "async_step_" + r["step_id"])
        self.assertEqual(self.run_flow(resume()), r)

    def test_native_setup_coexists_with_yaml_homekit_and_uses_same_device(self):
        old = self.legacy_yaml_fixture()
        result = self.run_flow(self.flow.async_step_native_from_legacy())
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"], {
            "humidifier_entity": old["humidifier_entity"], "native_only": True,
        })
        self.assertEqual(self.hass.data[DOMAIN]["legacy_yaml"], old)
        self.assertTrue(self.hass.data[DOMAIN]["patched"])

    def test_native_setup_without_legacy_context_is_rejected(self):
        result = self.run_flow(self.flow.async_step_native_from_legacy())
        self.assertEqual(result["reason"], "yaml_migration_unavailable")

    def test_automatic_yaml_import_aborts_without_writing(self):
        self.legacy_yaml_fixture()
        r = self.run_flow(self.flow.async_step_import({}))
        self.assertEqual(r["reason"], "interactive_yaml_migration_required")

    def test_migration_requires_both_explicit_confirmations(self):
        self.legacy_yaml_fixture()
        bad = self.run_flow(self.flow.async_step_migrate_yaml({
            "confirm_backup": True,
            "confirm_remove_yaml_and_restart": False,
        }))
        self.assertEqual(bad["type"], "form")
        self.assertEqual(bad["errors"]["base"], "yaml_migration_confirmation_required")
        self.assertIsNone(self.flow.unique_id)

    def test_migration_preserves_seven_yaml_values_and_exact_bridge_id(self):
        old = self.legacy_yaml_fixture()
        result = self.migrate()
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["migration_from_yaml"], True)
        self.assertEqual(result["data"]["bridge_entry_id"], "existing-bridge")
        self.assertEqual(result["data"]["confirmed_unclassified"], [])
        for key, value in old.items():
            self.assertEqual(result["data"][key], value)
        self.assertEqual(self.hass.data[DOMAIN]["legacy_yaml"], old)
        self.assertEqual(self.flow.unique_id, old["humidifier_entity"])

    def test_existing_config_entry_blocks_repeated_migration(self):
        self.legacy_yaml_fixture()
        self.flow.existing_entries.append(object())
        self.assertEqual(self.migrate()["reason"], "single_instance_allowed")

    def test_yaml_device_ownership_change_blocks_migration(self):
        self.legacy_yaml_fixture()
        self.run_flow(self.flow.async_step_migrate_yaml())
        self.entities["switch.led_power"].device_id = "other-device"
        r = self.migrate()
        self.assertEqual(r["reason"], "required_entities_missing")
        self.assertIsNone(self.flow.unique_id)

    def test_yaml_migration_rejects_changed_bridge_id(self):
        values = self.legacy_yaml_fixture()
        self.run_flow(self.flow.async_step_migrate_yaml())
        values["bridge_entry_id"] = "different-bridge"
        r = self.migrate()
        self.assertEqual(r["reason"], "yaml_migration_unavailable")

    def test_yaml_migration_rejects_missing_bridge(self):
        self.legacy_yaml_fixture()
        self.bridges.clear()
        self.assertEqual(self.migrate()["reason"], "bridge_unavailable")

    def test_yaml_migration_unclassified_sensor_needs_explicit_review(self):
        self.legacy_yaml_fixture()
        self.entities["sensor.temp"].device_class = None
        first = self.run_flow(self.flow.async_step_migrate_yaml())
        self.assertIn("confirm_temperature", first["schema"])
        bad = self.migrate()
        self.assertEqual(bad["errors"]["base"], "yaml_migration_entities_changed")
        good = self.migrate(confirm_temperature=True)
        self.assertEqual(good["type"], "create_entry")
        self.assertEqual(good["data"]["confirmed_unclassified"], ["temperature"])

    def test_yaml_flow_rejects_missing_active_patch(self):
        self.hass.data[DOMAIN] = {"legacy_yaml": {"humidifier_entity": "x"}}
        self.assertEqual(
            self.migrate()["reason"], "yaml_migration_unavailable"
        )


    def make_configured_entry(self):
        data = {
            "humidifier_entity": "humidifier.venta_fixture",
            "bridge_entry_id": "existing-bridge",
            "bridge_title": "Existing HomeKit Bridge",
            "confirmed_unclassified": [],
            **self.mapping,
        }
        entry = SimpleNamespace(
            entry_id="venta-ui-config-entry", data=data, options={},
            unique_id="humidifier.venta_fixture",
        )
        self.flow.reconfigure_entry = entry
        self.hass.data[DOMAIN] = {
            "patched": True, "config_entry_id": entry.entry_id,
            "config_entry_data": dict(data),
        }
        options = self.module.VentaConfigFlow.async_get_options_flow(entry)
        options.hass = self.hass
        options.config_entry = entry
        return entry, options

    def stage_options(self, options, **changes):
        choices = {
            "bridge_entry_id": "existing-bridge",
            **self.mapping, **changes,
            "confirm_staging": True,
        }
        return self.run_flow(options.async_step_init(choices))

    def test_options_flow_lists_existing_bridge_and_roles(self):
        entry, options = self.make_configured_entry()
        opening = self.run_flow(options.async_step_init())
        self.assertEqual(opening["step_id"], "init")
        self.assertIn("bridge_entry_id", opening["schema"])
        self.assertTrue(all(key in opening["schema"] for key in self.mapping))
        self.assertEqual(entry.options, {})
        self.assertEqual(self.entry_updates, [])

    def test_options_confirmation_required_before_staging(self):
        entry, options = self.make_configured_entry()
        self.entities["switch.alternative_led"] = entity("switch.alternative_led")
        bad = self.run_flow(options.async_step_init({
            "bridge_entry_id": "existing-bridge",
            **self.mapping, "led_entity": "switch.alternative_led",
            "confirm_staging": False,
        }))
        self.assertEqual(
            bad["errors"]["base"], "staging_confirmation_required"
        )
        self.assertEqual(entry.options, {})
        self.assertEqual(self.entry_updates, [])

    def test_options_proposal_is_inert_and_preserves_pairing(self):
        entry, options = self.make_configured_entry()
        self.entities["switch.alternative_led"] = entity("switch.alternative_led")
        saved = dict(entry.data)
        result = self.stage_options(options, led_entity="switch.alternative_led")
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(
            result["data"]["review_proposal"]["led_entity"],
            "switch.alternative_led",
        )
        self.assertEqual(
            result["data"]["review_source"]["led_entity"], "switch.led_power"
        )
        self.assertEqual(entry.data, saved)
        self.assertEqual(self.hass.data[DOMAIN]["config_entry_data"], saved)
        self.assertEqual(self.entry_updates, [])

    def test_invalid_cross_device_proposal_does_not_stage(self):
        entry, options = self.make_configured_entry()
        self.entities["switch.other_device_led"] = entity(
            "switch.other_device_led", device="other-device"
        )
        result = self.stage_options(options, led_entity="switch.other_device_led")
        self.assertEqual(result["errors"]["led_entity"], "invalid_entity")
        self.assertEqual(entry.options, {})

    def test_options_bridge_excluded_disallows_staging(self):
        entry, options = self.make_configured_entry()
        self.bridges[0].options["filter"] = {
            "include_entities": ["light.other"]
        }
        result = self.stage_options(options)
        self.assertEqual(
            result["errors"]["bridge_entry_id"],
            "bridge_excludes_humidifier",
        )
        self.assertEqual(entry.options, {})

    def test_options_without_change_discards_previous_proposal_only(self):
        entry, options = self.make_configured_entry()
        entry.options = {
            "review_proposal": {"foo": "bar"},
            "review_source": {"foo": "bar"},
            "unrelated": 123,
        }
        result = self.stage_options(options)
        self.assertEqual(result["data"], {"unrelated": 123})

    def test_service_sensors_are_opt_in_and_staged_without_live_changes(self):
        entry, options = self.make_configured_entry()
        self.entities["sensor.water"] = entity("sensor.water")
        original = dict(entry.data)
        base = {
            "bridge_entry_id": "existing-bridge",
            **self.mapping,
            "water_level_entity": "sensor.water",
            "confirm_staging": True,
        }
        bad = self.run_flow(options.async_step_init(base))
        self.assertEqual(bad["errors"]["base"], "service_monitoring_confirmation_required")
        base["confirm_service_monitoring"] = True
        good = self.run_flow(options.async_step_init(base))
        self.assertEqual(good["type"], "create_entry")
        self.assertEqual(
            good["data"]["service_advisory_entities"],
            {"water_level": "sensor.water"},
        )
        self.assertEqual(entry.options, {})
        self.assertEqual(entry.data, original)
        self.assertEqual(self.entry_updates, [])

    def test_service_sensor_cross_device_is_rejected(self):
        entry, options = self.make_configured_entry()
        self.entities["sensor.unrelated"] = entity(
            "sensor.unrelated", device="different-device"
        )
        result = self.stage_options(
            options, water_level_entity="sensor.unrelated",
            confirm_service_monitoring=True,
        )
        self.assertEqual(result["errors"]["water_level_entity"], "invalid_entity")
        self.assertEqual(entry.options, {})

    def test_service_sensor_disable_preserves_unrelated_options(self):
        entry, options = self.make_configured_entry()
        self.entities["sensor.water"] = entity("sensor.water")
        entry.options = {
            "service_advisory_entities": {"water_level": "sensor.water"},
            "unrelated": 123,
        }
        result = self.stage_options(options, water_level_entity="")
        self.assertEqual(result["data"], {"unrelated": 123})

    def test_options_yaml_owner_prevents_review(self):
        entry, options = self.make_configured_entry()
        self.hass.data[DOMAIN] = {"patched": True}
        self.assertEqual(
            self.run_flow(options.async_step_init())["reason"],
            "yaml_or_other_owner",
        )
        self.assertEqual(self.entry_updates, [])

    def test_options_missing_role_aborts_without_device_calls(self):
        entry, options = self.make_configured_entry()
        self.entities.pop("switch.led_power")
        self.assertEqual(
            self.run_flow(options.async_step_init())["reason"],
            "required_entities_missing",
        )
        self.assertEqual(self.entry_updates, [])

    def test_reconfigure_requires_staged_review_and_two_confirmations(self):
        entry, options = self.make_configured_entry()
        self.assertEqual(
            self.run_flow(self.flow.async_step_reconfigure())["reason"],
            "no_valid_review_proposal",
        )
        self.entities["switch.alternative_led"] = entity("switch.alternative_led")
        stage = self.stage_options(options, led_entity="switch.alternative_led")
        entry.options = stage["data"]
        prompt = self.run_flow(self.flow.async_step_reconfigure())
        self.assertEqual(prompt["step_id"], "reconfigure")
        missing = self.run_flow(self.flow.async_step_reconfigure({
            "confirm_backup": True,
            "confirm_manual_restart": False,
        }))
        self.assertEqual(
            missing["errors"]["base"], "restart_confirmation_required",
        )
        self.assertEqual(self.entry_updates, [])

    def test_reconfigure_updates_entry_but_never_running_homekit_binding(self):
        entry, options = self.make_configured_entry()
        self.entities["switch.alternative_led"] = entity("switch.alternative_led")
        old = dict(entry.data)
        staged = self.stage_options(options, led_entity="switch.alternative_led")
        entry.options = staged["data"]
        result = self.run_flow(self.flow.async_step_reconfigure({
            "confirm_backup": True,
            "confirm_manual_restart": True,
        }))
        self.assertEqual(result["reason"], "restart_required_for_reconfigure")
        self.assertEqual(len(self.entry_updates), 1)
        self.assertEqual(entry.data["led_entity"], "switch.alternative_led")
        self.assertNotIn("review_proposal", entry.options)
        self.assertEqual(self.hass.data[DOMAIN]["config_entry_data"], old)
        self.assertEqual(self.hass.data[DOMAIN]["patched"], True)
        self.assertEqual(self.flow.unique_id, old["humidifier_entity"])

    def test_reconfigure_refuses_switching_homekit_bridge(self):
        entry, options = self.make_configured_entry()
        self.bridges.append(SimpleNamespace(
            entry_id="other-bridge", title="Also HomeKit",
            options={"mode": "bridge", "filter": {
                "include_entities": ["humidifier.venta_fixture"]}},
        ))
        staged = self.stage_options(options, bridge_entry_id="other-bridge")
        self.assertEqual(staged["type"], "create_entry")
        entry.options = staged["data"]
        self.assertEqual(
            self.run_flow(self.flow.async_step_reconfigure({
                "confirm_backup": True, "confirm_manual_restart": True,
            }))["reason"],
            "bridge_change_requires_canary",
        )
        self.assertEqual(self.entry_updates, [])

    def test_reconfigure_rejects_stale_source_before_update(self):
        entry, options = self.make_configured_entry()
        self.entities["switch.alternative_led"] = entity("switch.alternative_led")
        staged = self.stage_options(options, led_entity="switch.alternative_led")
        entry.options = staged["data"]
        entry.data = dict(entry.data, brightness_entity="select.other_brightness")
        self.assertEqual(
            self.run_flow(self.flow.async_step_reconfigure())["reason"],
            "no_valid_review_proposal",
        )
        self.assertEqual(self.entry_updates, [])

    def test_reconfigure_rejects_live_registry_rebinding(self):
        entry, options = self.make_configured_entry()
        self.entities["switch.alternative_led"] = entity("switch.alternative_led")
        staged = self.stage_options(options, led_entity="switch.alternative_led")
        entry.options = staged["data"]
        self.entities["switch.alternative_led"].device_id = "other-device"
        self.assertEqual(
            self.run_flow(self.flow.async_step_reconfigure())["reason"],
            "staged_entities_changed",
        )
        self.assertEqual(self.entry_updates, [])

    def test_reconfigure_rejects_yaml_parallel_owner(self):
        entry, options = self.make_configured_entry()
        self.hass.data[DOMAIN] = {"patched": True}
        self.assertEqual(
            self.run_flow(self.flow.async_step_reconfigure())["reason"],
            "yaml_or_other_owner",
        )
        self.assertEqual(self.entry_updates, [])


if __name__ == "__main__":
    unittest.main()
