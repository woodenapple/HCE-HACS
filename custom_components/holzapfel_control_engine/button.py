"""Explicit automatic requests, separate from the manual virtual light."""

from homeassistant.components.button import ButtonEntity

from .entity import ChannelEntity
from .model import Command, CommandKind


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ChannelButton(entry.runtime_data, key) for key in ("auto_on", "auto_off")])


class ChannelButton(ChannelEntity, ButtonEntity):
    _hce_platform = "button"
    async def async_press(self):
        kind = CommandKind.AUTO_ON if self.key == "auto_on" else CommandKind.AUTO_OFF
        await self.runtime.async_command(Command(kind))
