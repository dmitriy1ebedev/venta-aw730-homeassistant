"""Native Venta number platform."""
from homeassistant.components.number import NumberEntity
from homeassistant.exceptions import HomeAssistantError
from .proxy import Proxy, source_root, sources

async def async_setup_entry(hass, entry, async_add_entities):
    if (entry.data.get("native_only") is not True
            and getattr(entry, "options", {}).get("native_device_ui") is True):
        from .opt_in_number import async_setup_entry as setup_opt_in
        return await setup_opt_in(hass, entry, async_add_entities)
    root = source_root(hass, entry)
    async_add_entities([VentaEntity(entry, item, root) for item in sources(hass, entry, "number")])

class VentaEntity(Proxy, NumberEntity):
    @property
    def native_value(self):
        try:
            return float(self.source_state.state) if self.available else None
        except (ValueError, TypeError):
            return None

    @property
    def native_min_value(self):
        return self.source_state.attributes["min"] if self.available else 0

    @property
    def native_max_value(self):
        return self.source_state.attributes["max"] if self.available else 0

    @property
    def native_step(self):
        return self.source_state.attributes.get("step", 1) if self.available else 1

    async def async_set_native_value(self, value):
        if not self.available or not self.native_min_value <= value <= self.native_max_value:
            raise HomeAssistantError("Venta number outside supported range")
        await self.call("set_value", value=value)
