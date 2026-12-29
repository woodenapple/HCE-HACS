"""Live, persistent number parameters."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory

from .configuration import NUMBERS, option_value
from .entity import ChannelEntity


async def async_setup_entry(hass, entry, async_add_entities):
    door_keys = ("door_timeout", "door_manual_timeout")
    keys = (*door_keys, "manual_on_pct") if entry.runtime_data.runtime.bindings.door else (
        key for key in NUMBERS if key not in door_keys)
    async_add_entities([ChannelNumber(entry.runtime_data, key) for key in keys])


class ChannelNumber(ChannelEntity, NumberEntity):
    _hce_platform = "number"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX

    def __init__(self, manager, key):
        super().__init__(manager, key)
        spec = NUMBERS[key]
        self._attr_native_min_value = spec.minimum
        self._attr_native_max_value = spec.maximum
        self._attr_native_step = spec.step
        self._attr_native_unit_of_measurement = spec.unit

    @property
    def native_value(self):
        return option_value(self.runtime.config, self.key)

    async def async_set_native_value(self, value):
        await self.manager.async_set_option(self.key, value)
