"""Controller conditions and output health."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory

from .entity import ChannelEntity


VALUES = {
    "automation_lock": lambda r: r.decision.memory.automation_lock,
    "occupied": lambda r: r.decision.memory.occupied,
    "dark": lambda r: r.decision.memory.dark,
    "presence_request": lambda r: r.decision.memory.presence_request,
    "blocked": lambda r: r.decision.memory.blocked,
    "force": lambda r: r.decision.memory.force_until is not None,
    "error": lambda r: bool(r.error),
    "actor_available": lambda r: r.actual_pct is not None,
}


async def async_setup_entry(hass, entry, async_add_entities):
    keys = ("force", "error", "actor_available") if entry.runtime_data.runtime.bindings.door else VALUES
    async_add_entities([ChannelBinary(entry.runtime_data, key) for key in keys])


class ChannelBinary(ChannelEntity, BinarySensorEntity):
    _hce_platform = "binary_sensor"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, manager, key):
        super().__init__(manager, key)
        if key == "occupied":
            self._attr_device_class = BinarySensorDeviceClass.OCCUPANCY
        if key == "error":
            self._attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self):
        return VALUES[self.key](self.runtime)
