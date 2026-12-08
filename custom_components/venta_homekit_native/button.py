"""Native Venta button platform."""
from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError
from .proxy import Proxy, source_root, sources

async def async_setup_entry(hass, entry, async_add_entities):
    root = source_root(hass, entry)
    async_add_entities([VentaEntity(entry, item, root) for item in sources(hass, entry, "button")])

class VentaEntity(Proxy, ButtonEntity):
    _attr_entity_registry_enabled_default = False
    async def async_press(self):
        await self.call("press")
