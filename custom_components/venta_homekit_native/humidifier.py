"""Native Venta humidifier backed by the existing HA transport."""
import asyncio

from homeassistant.components.humidifier import HumidifierEntity, HumidifierEntityFeature
from homeassistant.exceptions import HomeAssistantError
from .proxy import Proxy, is_bound_root, source_root

_HUMIDITY_TIMEOUT = 6.0
_HUMIDITY_POLL_INTERVAL = 0.1

async def async_setup_entry(hass, entry, async_add_entities):
    if (entry.data.get("native_only") is not True
            and getattr(entry, "options", {}).get("native_device_ui") is True):
        from .opt_in_humidifier import async_setup_entry as setup_opt_in
        return await setup_opt_in(hass, entry, async_add_entities)
    root = source_root(hass, entry)
    if is_bound_root(root):
        async_add_entities([VentaHumidifier(entry, root)])

class VentaHumidifier(Proxy, HumidifierEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_min_humidity = 30
    _attr_max_humidity = 70

    def __init__(self, entry, root):
        super().__init__(entry, root, root)
        self._attr_unique_id = entry.entry_id + "_humidifier"
        self._attr_name = None

    @property
    def available(self):
        return self.source_state is not None and self.source_state.state in ("on", "off")

    @property
    def is_on(self):
        return self.available and self.source_state.state == "on"

    @property
    def target_humidity(self):
        return self.source_state.attributes.get("humidity") if self.available else None

    @property
    def current_humidity(self):
        return self.source_state.attributes.get("current_humidity") if self.available else None

    @property
    def available_modes(self):
        return self.source_state.attributes.get("available_modes", []) if self.available else []

    @property
    def mode(self):
        return self.source_state.attributes.get("mode") if self.available else None

    @property
    def supported_features(self):
        return HumidifierEntityFeature.MODES if self.available_modes else 0

    # Service routing and binding checks come from Proxy.
    async def async_turn_on(self, **kwargs):
        await self.call("turn_on")

    async def async_turn_off(self, **kwargs):
        await self.call("turn_off")

    async def async_set_humidity(self, humidity):
        if not 30 <= humidity <= 70:
            raise HomeAssistantError("Humidity outside Venta range")
        await self.call("set_humidity", humidity=humidity)
        # A completed LocalTuya service call does not confirm that AW730
        # applied the setpoint. Read cached HA state, without sending retries
        # or turning on a unit that was deliberately left off.
        try:
            async with asyncio.timeout(_HUMIDITY_TIMEOUT):
                while True:
                    state = self.source_state
                    if state is None or state.state not in ("on", "off"):
                        raise HomeAssistantError("Venta transport unavailable")
                    if state.attributes.get("humidity") == humidity:
                        return
                    await asyncio.sleep(_HUMIDITY_POLL_INTERVAL)
        except TimeoutError as exc:
            raise HomeAssistantError(
                "Venta did not confirm the requested target humidity"
            ) from exc

    async def async_set_mode(self, mode):
        if mode not in self.available_modes:
            raise HomeAssistantError("Unsupported Venta mode")
        await self.call("set_mode", mode=mode)
