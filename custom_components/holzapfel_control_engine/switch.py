"""Separate output ownership from the controller enable and input controls."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from .configuration import BOOLEAN_KEYS, option_value
from .entity import ChannelEntity


async def async_setup_entry(hass, entry, async_add_entities):
    keys = ("enable", "disable_periphery") if entry.runtime_data.runtime.bindings.door else BOOLEAN_KEYS
    async_add_entities([ChannelSwitch(entry.runtime_data, key) for key in ("takeover", *keys)])


class ChannelSwitch(ChannelEntity, SwitchEntity):
    _hce_platform = "switch"
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self):
        return self.runtime.takeover if self.key == "takeover" else option_value(self.runtime.config, self.key)

    async def _set(self, enabled):
        if self.key == "takeover":
            try:
                await self.manager.async_set_takeover(enabled)
            except (RuntimeError, ValueError) as exc:
                raise HomeAssistantError(str(exc)) from exc
        else:
            await self.manager.async_set_option(self.key, enabled)

    async def async_turn_on(self, **kwargs):
        await self._set(True)

    async def async_turn_off(self, **kwargs):
        await self._set(False)
