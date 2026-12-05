"""Synthetic tests for the one-way, admin-only native setup site."""
import asyncio
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

src = Path(__file__).parents[1] / "custom_components/venta_homekit_native/native_onboarding.py"
spec = spec_from_file_location("venta_safe_onboarding_test", src)
m = module_from_spec(spec)
spec.loader.exec_module(m)


class NativeOnboardingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.target = "humidifier.fixture"
        self.runtime = {"patched": True, "legacy_yaml": {"humidifier_entity": self.target}}
        self.call = SimpleNamespace(context=SimpleNamespace(user_id="fixture-admin"),
                                    data={"humidifier_entity": self.target})
        self.manager = SimpleNamespace(
            async_init=AsyncMock(return_value={"type": "menu", "step_id": "existing_yaml",
                                 "flow_id": "fixture-flow", "menu_options": ["native_from_legacy", "migrate_yaml"]}),
            async_configure=AsyncMock(return_value={"type": "create_entry"}),
        )
        self.hass = SimpleNamespace(data={m.DOMAIN: self.runtime},
            auth=SimpleNamespace(async_get_user=AsyncMock(
                return_value=SimpleNamespace(is_admin=True, is_active=True))),
            config_entries=SimpleNamespace(async_entries=Mock(return_value=[]), flow=self.manager))
        self.lock = asyncio.Lock()

    async def test_only_uses_standard_native_config_flow(self):
        await m.enable_native(self.hass, self.call, self.lock)
        self.manager.async_init.assert_awaited_once_with(m.DOMAIN, context={"source": "user"})
        self.manager.async_configure.assert_awaited_once_with(
            "fixture-flow", {"next_step_id": "native_from_legacy"})
        self.assertEqual(self.runtime["legacy_yaml"], {"humidifier_entity": self.target})

    async def test_no_admin_or_alternate_device_never_opens_flow(self):
        for who in [None, SimpleNamespace(is_admin=False, is_active=True),
                    SimpleNamespace(is_admin=True, is_active=False)]:
            self.hass.auth.async_get_user.return_value = who
            with self.assertRaisesRegex(m.OnboardingRejected, "administrator"):
                await m.enable_native(self.hass, self.call, self.lock)
        self.hass.auth.async_get_user.return_value = SimpleNamespace(is_admin=True, is_active=True)
        self.call.data["humidifier_entity"] = "humidifier.unrelated"
        with self.assertRaisesRegex(m.OnboardingRejected, "not the active"):
            await m.enable_native(self.hass, self.call, self.lock)
        self.manager.async_init.assert_not_awaited()

    async def test_requires_existing_authenticated_user_id(self):
        self.call.context.user_id = None
        with self.assertRaisesRegex(m.OnboardingRejected, "administrator"):
            await m.enable_native(self.hass, self.call, self.lock)
        self.hass.auth.async_get_user.assert_not_awaited()

    async def test_duplicate_is_idempotent_and_existing_conflict_is_preserved(self):
        self.hass.config_entries.async_entries.return_value = [SimpleNamespace(
            data={"native_only": True, "humidifier_entity": self.target})]
        await m.enable_native(self.hass, self.call, self.lock)
        self.hass.config_entries.async_entries.return_value[0].data["native_only"] = False
        with self.assertRaisesRegex(m.OnboardingRejected, "different Venta entry"):
            await m.enable_native(self.hass, self.call, self.lock)
        self.manager.async_init.assert_not_awaited()

    async def test_never_selects_old_yaml_migration(self):
        self.manager.async_init.return_value["menu_options"] = ["migrate_yaml"]
        with self.assertRaisesRegex(m.OnboardingRejected, "not offered"):
            await m.enable_native(self.hass, self.call, self.lock)
        self.manager.async_configure.assert_not_awaited()
