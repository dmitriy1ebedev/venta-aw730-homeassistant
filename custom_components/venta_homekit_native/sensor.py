"""Read-only native sensors from validated LocalTuya device registry."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from .native_runtime import device_info

async def async_setup_entry(hass, entry, async_add_entities):
    if (entry.data.get("native_only") is not True
            and getattr(entry, "options", {}).get("native_device_ui") is True):
        from .opt_in_sensor import async_setup_entry as setup_opt_in
        return await setup_opt_in(hass, entry, async_add_entities)
    registry = er.async_get(hass)
    source = registry.async_get(entry.data["humidifier_entity"])
    if source is None:
        return
    async_add_entities([VentaSensor(entry, item) for item in registry.entities.values()
        if item.device_id == source.device_id and item.platform == "localtuya"
        and item.config_entry_id == source.config_entry_id
        and item.entity_id.startswith("sensor.") and item.disabled_by is None])

class VentaSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry, source):
        self.source = source.entity_id
        self._attr_unique_id = entry.entry_id + "_sensor_" + source.unique_id
        self._attr_name = source.original_name or source.name or source.entity_id.split(".", 1)[1]
        self._attr_device_info = device_info(entry)

    @property
    def available(self):
        state = self.hass.states.get(self.source)
        return state is not None and state.state not in ("unknown", "unavailable")

    @property
    def native_value(self):
        return self.hass.states.get(self.source).state if self.available else None

    @property
    def native_unit_of_measurement(self):
        state = self.hass.states.get(self.source)
        return state.attributes.get("unit_of_measurement") if state else None

    async def async_added_to_hass(self):
        self.async_on_remove(async_track_state_change_event(
            self.hass, [self.source], self._changed))

    async def _changed(self, event):
        self.async_write_ha_state()
