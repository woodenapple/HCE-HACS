"""Virtual light: commands change intent, state always reflects the real actuator."""

from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity

from .entity import ChannelEntity
from .model import Command, CommandKind


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ChannelLight(entry.runtime_data)])


class ChannelLight(ChannelEntity, LightEntity):
    _hce_platform = "light"
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_name = None

    def __init__(self, manager):
        super().__init__(manager, "light")
        self._attr_translation_key = None
        if self.runtime.bindings.relay:
            self._attr_supported_color_modes = {ColorMode.ONOFF}
            self._attr_color_mode = ColorMode.ONOFF

    @property
    def available(self):
        return self.runtime.actual_pct is not None

    @property
    def is_on(self):
        pct = self.runtime.actual_pct
        return pct is not None and pct > 0

    @property
    def brightness(self):
        if self.runtime.bindings.relay:
            return None
        pct = self.runtime.actual_pct
        return None if pct is None else round(pct * 255 / 100)

    async def async_turn_on(self, **kwargs):
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        pct = None if brightness is None else max(1, round(brightness * 100 / 255))
        await self.runtime.async_command(Command(CommandKind.MANUAL_SET, pct))

    async def async_turn_off(self, **kwargs):
        await self.runtime.async_command(Command(CommandKind.MANUAL_SET, 0))
