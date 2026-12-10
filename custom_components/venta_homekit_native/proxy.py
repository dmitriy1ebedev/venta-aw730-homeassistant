"""Registry-backed entities using the existing LocalTuya transport."""
import asyncio

from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED, async_get
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.exceptions import HomeAssistantError
from .native_runtime import device_info
from .source_pin import matches

_READBACK_TIMEOUT = 6.0
_READBACK_INTERVAL = 0.1

def source_root(hass, entry):
    source = async_get(hass).async_get(entry.data["humidifier_entity"])
    return source if matches(entry.data, source) else None


def is_bound_root(root):
    return bool(root is not None and root.platform == "localtuya"
                and root.disabled_by is None and root.device_id and root.config_entry_id)


def sources(hass, entry, domain):
    registry = async_get(hass)
    root = source_root(hass, entry)
    if not is_bound_root(root):
        return []
    return [item for item in registry.entities.values()
            if item.device_id == root.device_id and item.platform == "localtuya"
            and item.config_entry_id == root.config_entry_id
            and item.entity_id.startswith(domain + ".") and item.disabled_by is None]

class Proxy:
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry, source, root):
        self.source = source.entity_id
        self._root_id = entry.data["humidifier_entity"]
        self._root_unique_id = root.unique_id
        self._source_unique_id = source.unique_id
        self._binding = (source.device_id, source.config_entry_id)
        self._attr_unique_id = entry.entry_id + "_" + source.unique_id
        self._attr_name = source.original_name or source.name or self.source.split(".", 1)[1]
        self._attr_device_info = device_info(entry)

    def _binding_is_current(self):
        """Do not trust a cached entity ID after an unload, rename, or rebind."""
        registry = async_get(self.hass)
        root = registry.async_get(self._root_id)
        source = registry.async_get(self.source)
        return bool(
            all(self._binding) and root is not None and source is not None
            and all(item.platform == "localtuya" and item.disabled_by is None
                    and (item.device_id, item.config_entry_id) == self._binding
                    for item in (root, source))
            and root.unique_id == self._root_unique_id
            and source.unique_id == self._source_unique_id
        )

    @property
    def source_state(self):
        if not self._binding_is_current():
            return None
        root = self.hass.states.get(self._root_id)
        if root is None or root.state not in ("on", "off"):
            return None
        return root if self.source == self._root_id else self.hass.states.get(self.source)

    @property
    def available(self):
        state = self.source_state
        return state is not None and state.state not in ("unknown", "unavailable")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_track_state_change_event(
            self.hass, list(dict.fromkeys((self._root_id, self.source))), self._changed))
        self.async_on_remove(self.hass.bus.async_listen(
            EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed))

    async def _registry_changed(self, event):
        watched = {self.source, self._root_id}
        if watched.intersection((event.data.get("entity_id"), event.data.get("old_entity_id"))):
            self.async_write_ha_state()

    async def _changed(self, event):
        self.async_write_ha_state()

    async def call(self, service, **data):
        if not self.available:
            raise HomeAssistantError("Venta transport unavailable")
        await self.hass.services.async_call(self.source.split(".", 1)[0], service,
            {**data, "entity_id": self.source}, blocking=True)

    async def wait_for_readback(self, matches, error_message, *, allowed_states=None):
        """Check cached HA updates without additional transport service calls."""
        try:
            async with asyncio.timeout(_READBACK_TIMEOUT):
                while True:
                    state = self.source_state
                    if (state is None or state.state in ("unknown", "unavailable")
                            or (allowed_states is not None and state.state not in allowed_states)):
                        raise HomeAssistantError("Venta transport unavailable")
                    if matches(state):
                        return
                    await asyncio.sleep(_READBACK_INTERVAL)
        except TimeoutError as exc:
            raise HomeAssistantError(error_message) from exc
