"""Independent entity lifecycle for the existing LocalTuya transport."""
import logging

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from pathlib import Path

from .diagnostics import _localtuya_status, _manifest_version, async_get_config_entry_diagnostics
from .source_pin import matches

DOMAIN = "venta_homekit_native"
NATIVE_PLATFORMS = ("humidifier", "sensor", "switch", "select", "number", "button", "light")


_LOGGER = logging.getLogger(__name__)
_BOOT_HOOK = DOMAIN + "_native_boot_hook"


async def async_start_unloaded_native_entries(hass):
    """Retry just native-only Venta entries after HA has completed startup."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if (entry.data.get("native_only") is not True
                or entry.disabled_by is not None
                or entry.state is not ConfigEntryState.NOT_LOADED):
            continue
        try:
            if not await hass.config_entries.async_setup(entry.entry_id):
                _LOGGER.warning("Venta native entry did not load at startup")
        except Exception:
            _LOGGER.exception("Venta native entry startup retry failed")


def schedule_native_boot(hass):
    """Register a single, scoped callback; never reload any other integration."""
    if hass.is_running or hass.data.get(_BOOT_HOOK):
        return

    @callback
    def started(_):
        hass.async_create_task(async_start_unloaded_native_entries(hass))

    hass.data[_BOOT_HOOK] = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, started)


async def async_setup_native(hass, entry):
    source = er.async_get(hass).async_get(entry.data["humidifier_entity"])
    if source is None or source.platform != "localtuya" or not source.device_id or not source.config_entry_id:
        raise ConfigEntryNotReady("Venta source is not registered")
    if not matches(entry.data, source):
        raise ConfigEntryNotReady("Venta source no longer matches the confirmed binding")
    await hass.config_entries.async_forward_entry_setups(entry, NATIVE_PLATFORMS)
    return True

def register_native_diagnostics(hass, response_type):
    """Expose a redacted cached-state diagnostic after native setup."""
    service = "log_diagnostics"
    if hass.services.has_service(DOMAIN, service):
        # Preserve the legacy handler if it already owns this service.
        return

    async def report(_call):
        entries = [
            entry for entry in hass.config_entries.async_entries(DOMAIN)
            if entry.data.get("native_only") is True
            and entry.disabled_by is None
            and entry.state is ConfigEntryState.LOADED
        ]
        native = (
            await async_get_config_entry_diagnostics(hass, entries[0])
            if len(entries) == 1 else {}
        )
        # MCPshka's allowlist only accepts the established service schema v1.
        # Keep the separate HA-download report unchanged; never forward its raw data.
        registered = native.get("source_binding") == "registered"
        state = native.get("source_state")
        if state not in ("on", "off", "missing", "unavailable"):
            state = "unknown"
        localtuya = _localtuya_status(hass.config_entries.async_entries("localtuya"))
        recommendation = "none"
        if not registered:
            recommendation = "review_venta_configuration"
        elif localtuya != "loaded":
            recommendation = "check_localtuya_load_state"
        elif state in ("unknown", "missing", "unavailable"):
            recommendation = "check_localtuya_connection_logs"
        return {
            "schema": 1,
            "integration_version": _manifest_version(Path(__file__).with_name("manifest.json")),
            "configuration": "complete" if registered else "incomplete",
            "localtuya": localtuya,
            "humidifier": state,
            "recommendation": recommendation,
            "protocol_error": "not_available_from_entity_state",
        }

    hass.services.async_register(DOMAIN, service, report, supports_response=response_type)


def device_info(entry):
    return DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name="Venta AW730",
                      manufacturer="Venta", model="AW730")
