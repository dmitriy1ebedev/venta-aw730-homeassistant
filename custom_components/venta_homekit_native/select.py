"""Native Venta select platform."""
from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError
from .proxy import Proxy, source_root, sources

async def async_setup_entry(hass, entry, async_add_entities):
    root = source_root(hass, entry)
    async_add_entities([VentaEntity(entry, item, root) for item in sources(hass, entry, "select")])

class VentaEntity(Proxy, SelectEntity):
    @property
    def options(self):
        return self.source_state.attributes.get("options", []) if self.available else []

    @property
    def current_option(self):
        return self.source_state.state if self.available else None

    async def async_select_option(self, option):
        if option not in self.options:
            raise HomeAssistantError("Unsupported Venta option")
        await self.call("select_option", option=option)
