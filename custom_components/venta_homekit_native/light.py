"""AW730 LED power and eight verified levels over existing LocalTuya."""
import asyncio

from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event

from .model_profiles import AW730
from .native_runtime import DOMAIN, device_info
from .proxy import source_root, sources

LEVELS = tuple(label for _, label in AW730.entity("brightness").options)
_READBACK_TIMEOUT = 6.0
_READBACK_INTERVAL = 0.1


def find_bindings(hass, entry):
    # The validated LocalTuya root and exact AW730 DPs are stable across boots;
    # mutable HomeKit/YAML setup data may not yet be populated at entry setup.
    root = source_root(hass, entry)
    uid = getattr(root, "unique_id", None)
    if (getattr(root, "platform", None) != "localtuya"
            or getattr(root, "disabled_by", None) is not None
            or not isinstance(uid, str) or not uid.startswith("local_")
            or not uid.endswith("_" + AW730.entity("power").dp)
            or len(uid.rsplit("_", 1)[0]) <= len("local_")):
        return None
    prefix = uid.rsplit("_", 1)[0] + "_"
    roles = {}
    for role in ("led", "brightness", "fan"):
        mapping = AW730.entity(role)
        rows = [row for row in sources(hass, entry, mapping.platform)
                if getattr(row, "unique_id", None) == prefix + mapping.dp]
        if len(rows) != 1:
            return None
        roles[role] = rows[0].entity_id
    legacy = hass.data.get(DOMAIN, {}).get("legacy_yaml")
    if legacy is not None and (not isinstance(legacy, dict)
            or legacy.get("humidifier_entity") != entry.data["humidifier_entity"]
            or any(legacy.get(role + "_entity") != roles[role]
                   for role in ("led", "brightness", "fan"))):
        return None
    return roles["led"], roles["brightness"]

async def async_setup_entry(hass, entry, async_add_entities):
    if (entry.data.get("native_only") is not True
            and getattr(entry, "options", {}).get("native_device_ui") is True):
        from .opt_in_light import async_setup_entry as setup_opt_in
        return await setup_opt_in(hass, entry, async_add_entities)
    bindings = find_bindings(hass, entry)
    if bindings:
        async_add_entities([VentaLight(entry, *bindings)])


class VentaLight(LightEntity):
    _attr_has_entity_name = True
    _attr_name = "LED"
    _attr_should_poll = False
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(self, entry, power, level):
        self._entry = entry
        self.power = power
        self.level = level
        self._attr_unique_id = entry.entry_id + "_led_light"
        self._attr_device_info = device_info(entry)

    @property
    def available(self):
        if find_bindings(self.hass, self._entry) != (self.power, self.level):
            return False
        root = self.hass.states.get(self._entry.data["humidifier_entity"])
        power = self.hass.states.get(self.power)
        level = self.hass.states.get(self.level)
        options = level.attributes.get("options") if level is not None else None
        return (root is not None and root.state in ("on", "off")
                and power is not None and power.state in ("on", "off")
                and isinstance(options, (list, tuple)) and len(options) == len(LEVELS)
                and all(option in options for option in LEVELS) and level.state in LEVELS)

    @property
    def is_on(self):
        return self.hass.states.get(self.power).state == "on" if self.available else None

    @property
    def brightness(self):
        if not self.available:
            return None
        index = 1 + LEVELS.index(self.hass.states.get(self.level).state)
        return round(index * 255 / len(LEVELS))

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_track_state_change_event(
            self.hass, [self._entry.data["humidifier_entity"], self.power, self.level],
            self._changed))

    async def _changed(self, event):
        self.async_write_ha_state()

    def _check_transport(self):
        # Revalidate on every command, including after registry changes.
        if not self.available:
            raise HomeAssistantError("Venta LED transport unavailable or not bound")

    async def _send(self, domain, service, entity_id, **data):
        self._check_transport()
        await self.hass.services.async_call(domain, service,
            {"entity_id": entity_id, **data}, blocking=True)

    async def _wait_for_readback(self, matches, operation):
        """Observe HA state only; never retry the command on the LAN."""
        try:
            async with asyncio.timeout(_READBACK_TIMEOUT):
                while True:
                    self._check_transport()
                    if matches():
                        return
                    await asyncio.sleep(_READBACK_INTERVAL)
        except TimeoutError as exc:
            raise HomeAssistantError(f"Venta did not confirm LED {operation}") from exc

    async def async_turn_on(self, **kwargs):
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        if brightness is not None and (type(brightness) is not int or not 1 <= brightness <= 255):
            raise HomeAssistantError("Invalid Venta brightness")
        self._check_transport()
        if not self.is_on:
            await self._send("switch", "turn_on", self.power)
            await self._wait_for_readback(lambda: self.is_on is True, "power")
        if brightness is not None:
            index = max(1, round(brightness * len(LEVELS) / 255))
            option = LEVELS[index - 1]
            await self._send("select", "select_option", self.level, option=option)
            await self._wait_for_readback(
                lambda: self.is_on is True and self.hass.states.get(self.level).state == option,
                "brightness",
            )

    async def async_turn_off(self, **kwargs):
        await self._send("switch", "turn_off", self.power)
        await self._wait_for_readback(lambda: self.is_on is False, "power")
