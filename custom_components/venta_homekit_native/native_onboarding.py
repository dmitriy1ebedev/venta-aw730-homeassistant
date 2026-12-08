"""Explicit, admin-only native onboarding through the standard HA config flow."""
import asyncio

DOMAIN = "venta_homekit_native"
SERVICE = "enable_native_entities"


class OnboardingRejected(RuntimeError):
    """The operation did not satisfy its safety guards."""


async def enable_native(hass, call, lock):
    user_id = call.context.user_id
    if not user_id:
        raise OnboardingRejected("An authenticated Home Assistant administrator is required")
    user = await hass.auth.async_get_user(user_id)
    if user is None or not user.is_active or not user.is_admin:
        raise OnboardingRejected("An authenticated Home Assistant administrator is required")
    async with lock:
        expected = call.data.get("humidifier_entity")
        runtime = hass.data.get(DOMAIN, {})
        legacy = runtime.get("legacy_yaml")
        if (not runtime.get("patched") or not isinstance(legacy, dict)
                or not isinstance(expected, str) or not expected.startswith("humidifier.")
                or expected != legacy.get("humidifier_entity")):
            raise OnboardingRejected("The requested humidifier is not the active Venta YAML binding")
        entries = hass.config_entries.async_entries(DOMAIN)
        if entries:
            if len(entries) == 1 and entries[0].data.get("native_only") is True and entries[0].data.get("humidifier_entity") == expected:
                return
            raise OnboardingRejected("A different Venta entry already exists")
        manager = hass.config_entries.flow
        opening = await manager.async_init(DOMAIN, context={"source": "user"})
        if (opening.get("type") != "menu" or opening.get("step_id") != "existing_yaml"
                or "native_from_legacy" not in opening.get("menu_options", ())):
            raise OnboardingRejected("The native coexistence step was not offered")
        result = await manager.async_configure(opening["flow_id"], {"next_step_id": "native_from_legacy"})
        if result.get("type") != "create_entry":
            raise OnboardingRejected("Home Assistant did not create the native Venta entry")


def register_native_onboarding(hass, schema):
    """Register one scoped service; never run it during HA startup."""
    lock = asyncio.Lock()

    async def handle(call):
        from homeassistant.exceptions import HomeAssistantError

        try:
            await enable_native(hass, call, lock)
        except OnboardingRejected as exc:
            raise HomeAssistantError(str(exc)) from exc

    hass.services.async_register(DOMAIN, SERVICE, handle,
                                schema=schema)
