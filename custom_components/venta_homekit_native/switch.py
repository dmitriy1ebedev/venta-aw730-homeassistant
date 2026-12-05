"""Native Venta switch platform."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import HomeAssistantError
from .proxy import Proxy, source_root, sources

async def async_setup_entry(hass, entry, async_add_entities):
    root = source_root(hass, entry)
    async_add_entities([VentaEntity(entry, item, root) for item in sources(hass, entry, "switch")])

class VentaEntity(Proxy, SwitchEntity):
    @property
    def is_on(self):
        return self.available and self.source_state.state == "on"

    async def async_turn_on(self, **kwargs):
        await self.call("turn_on")

    async def async_turn_off(self, **kwargs):
        await self.call("turn_off")
